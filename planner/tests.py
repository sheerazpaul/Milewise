import tempfile
from decimal import Decimal as D
from pathlib import Path
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase

from .catalog import build
from .fuel import Gap, optimize


def trip(distance, *offers):
    return optimize(D(distance), [(D(m), {"price": str(p)}) for m, p in offers])


class Purchases(SimpleTestCase):
    def test_partial(self):
        result = trip(600, (0, 4), (200, 3))
        self.assertEqual(result["total_cost_usd"], "200.00")
        self.assertEqual([s["gallons"] for s in result["fuel_stops"]], [20, 40])

    def test_carry(self):
        result = trip(700, (0, 2), (250, 5), (450, 4))
        self.assertEqual(result["total_cost_usd"], "180.00")
        self.assertEqual([s["mile"] for s in result["fuel_stops"]], [0, 450])

    def test_exact_range(self):
        self.assertEqual(trip(500, (0, 3))["gallons"], 50)

    def test_gap(self):
        with self.assertRaises(Gap):
            trip("500.001", (0, 3))

    def test_no_origin(self):
        with self.assertRaises(Gap):
            trip(500, (30, 3))

    def test_tie_and_rounding(self):
        self.assertEqual(trip(1, (0, 4), (0, "3.05"))["total_cost_usd"], "0.31")

    def test_import(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "prices.csv"
            path.write_text(
                "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price\n"
                '7,A,"I-44, EXIT 283",Big Cabin ,OK,307,3.2\n'
                "7,A,I-44,Big Cabin,OK,307,3.1\n"
                "8,B,I-44,Unknown,OK,307,2.1\n"
            )
            result = build(path, {"BIGCABIN,OK": [-95, 36]})
            self.assertEqual(result["stations"][0]["price"], "3.1")
            self.assertEqual((result["duplicates"], result["skipped"]), (1, 1))


class Api(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        index = patch(
            "planner.routing.catalog",
            return_value=(
                {"cities": {"A,OK": [-98, 35], "B,OK": [-97, 35]}, "sample": False},
                {(-196, 70): [{"point": [-98, 35], "id": "1", "price": "3"}]},
            ),
        )
        index.start()
        self.addCleanup(index.stop)

    def post(self, start="A, OK"):
        return self.client.post(
            "/api/v1/route/",
            {"start": start, "finish": "B, OK"},
            content_type="application/json",
        )

    @patch("planner.routing.requests.get")
    def test_cache_and_map(self, get):
        get.return_value.json.return_value = {
            "routes": [
                {
                    "distance": 160934.4,
                    "geometry": {"coordinates": [[-98, 35], [-97, 35]]},
                }
            ]
        }
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total_cost_usd"], "30.00")
        self.assertContains(self.client.get(response.json()["map_url"]), "Milewise")
        self.assertTrue(self.post().json()["routing_cache_hit"])
        get.assert_called_once()

    def test_unknown(self):
        self.assertEqual(self.post("London, UK").status_code, 400)

    @patch("planner.routing.requests.get")
    def test_outage(self, get):
        import requests

        get.side_effect = requests.Timeout
        self.assertEqual(self.post().status_code, 503)
