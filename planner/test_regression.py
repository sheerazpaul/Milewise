import random
from decimal import Decimal as D
from pathlib import Path
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase

from .catalog import build
from .exits import locate
from .fuel import optimize
from .routing import project


class StrategyTests(SimpleTestCase):
    def test_tradeoff(self):
        offers = [(D(0), {"price": "3"}), (D(390), {"price": "2.50"})]
        practical = optimize(D(400), offers)
        cheapest = optimize(D(400), offers, "cheapest")
        self.assertEqual(practical["premium_usd"], "0.50")
        self.assertEqual(practical["minimum_cost_usd"], cheapest["total_cost_usd"])
        self.assertEqual(len(practical["fuel_stops"]), 1)
        self.assertEqual(len(cheapest["fuel_stops"]), 2)

    def test_preserve_large_savings(self):
        offers = [(D(0), {"price": "6"}), (D(390), {"price": "2"})]
        self.assertEqual(len(optimize(D(400), offers)["fuel_stops"]), 2)

    def test_small_purchase_required_for_range(self):
        offers = [(D(0), {"price": "3"}), (D(490), {"price": "5"})]
        self.assertEqual(optimize(D(510), offers)["fuel_stops"][-1]["gallons"], 1)

    def test_random_against_discrete_dynamic_program(self):
        # Independent reference: 50-mile units, up to ten in the tank.
        rng = random.Random(1701)
        for _ in range(150):
            prices = [rng.randint(200, 450) for _ in range(rng.randint(1, 36))]
            states = {0: 0}
            for price in prices:
                states = {
                    after - 1: min(
                        cost + (after - before) * 5 * price
                        for before, cost in states.items()
                        if before <= after
                    )
                    for after in range(1, 11)
                }
            distance = D(50 * len(prices))
            offers = [
                (D(50 * i), {"price": str(D(p) / 100)}) for i, p in enumerate(prices)
            ]
            for mode in ["cheapest", "practical"]:
                trip = optimize(distance, offers, mode)
                self.assertEqual(D(trip["minimum_cost_usd"]) * 100, states[0])
                self.assertTrue(
                    0 <= D(trip["premium_usd"]) <= (2 if mode == "practical" else 0)
                )
                remaining = D(0)
                stops = trip["fuel_stops"]
                for i, stop in enumerate(stops):
                    end = stops[i + 1]["mile"] if i + 1 < len(stops) else distance
                    remaining += 10 * D(str(stop["gallons"]))
                    self.assertLessEqual(remaining, 500)
                    remaining -= D(str(end)) - D(str(stop["mile"]))
                    self.assertGreaterEqual(remaining, 0)
                self.assertEqual(remaining, 0)


class LocationTests(SimpleTestCase):
    def test_exit_ambiguity_and_distance(self):
        points = {("OK", "44", "283"): {(-95, 36)}}
        address = "I-44, EXIT 283 & US-69"
        self.assertEqual(locate(points, address, "OK", [-95.1, 36]), [-95, 36])
        self.assertIsNone(locate(points, address, "OK", [-99, 36]))
        points["OK", "44", "283"].add((-95.05, 36))
        self.assertIsNone(locate(points, address, "OK", [-95.1, 36]))

    def test_invalid_overrides(self):
        for point in [[36, -95], [True, 33], [-95], ["-96", 35]]:
            with self.assertRaises(ValueError):
                build(Path("unused"), {}, {"1": point})

    def test_projection_excludes_distant_and_deduplicates(self):
        grid = {
            (-196, 70): [
                {"point": [-97.7, 35], "id": "1"},
                {"point": [-97.7, 35.2], "id": "2"},
            ]
        }
        line = [[-98, 35], [-97.7, 35], [-97, 35]]
        found = list(project(line, D(100), grid))
        self.assertEqual(len(found), 1)
        self.assertAlmostEqual(float(found[0][0]), 30)
        self.assertEqual(found[0][1]["id"], "1")


class ContractTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        patcher = patch(
            "planner.routing.catalog",
            return_value=(
                {"cities": {"A,OK": [-98, 35], "B,OK": [-97, 35]}, "sample": False},
                {(-196, 70): [{"id": "1", "price": "3", "point": [-98, 35]}]},
            ),
        )
        self.catalog = patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, **extra):
        return self.client.post(
            "/api/v1/route/",
            {"start": "A, OK", "finish": "B, OK", **extra},
            content_type="application/json",
        )

    def test_errors(self):
        url = "/api/v1/route/"
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(
            self.client.post(url, "x", content_type="text/plain").status_code, 415
        )
        for raw, code in [("{", 400), ("[]", 400), ("x" * 4097, 413)]:
            self.assertEqual(
                self.client.post(url, raw, content_type="application/json").status_code,
                code,
            )
        for payload in [
            {"finish": "A, OK"},
            {"mode": []},
            {"start": 3},
            {"start": "A!, OK"},
            {"typo": 1},
            {"start": "a" * 121},
        ]:
            self.assertEqual(self.post(**payload).status_code, 400)

    @patch("planner.routing.requests.get")
    def test_invalid_provider(self, get):
        for result in [
            {},
            {"routes": []},
            {"routes": [{"distance": "NaN", "geometry": {"coordinates": [[], []]}}]},
            {
                "routes": [
                    {
                        "distance": 123,
                        "geometry": {"coordinates": [[-98, 35], ["x", 90]]},
                    }
                ]
            },
        ]:
            get.return_value.json.return_value = result
            self.assertEqual(self.post().status_code, 503)
        get.return_value.status_code = 400
        get.return_value.json.return_value = {"code": "NoRoute"}
        self.assertEqual(self.post().status_code, 400)

    @patch("planner.routing.requests.get")
    def test_fraction_above_range(self, get):
        get.return_value.json.return_value = {
            "routes": [
                {
                    "distance": 804672.1,
                    "geometry": {"coordinates": [[-98, 35], [-97, 35]]},
                }
            ]
        }
        self.assertEqual(self.post().status_code, 422)

    @patch("planner.routing.requests.get")
    def test_cache_layers(self, get):
        get.return_value.json.return_value = {
            "routes": [
                {
                    "distance": 160934.4,
                    "geometry": {"coordinates": [[-98, 35], [-97, 35]]},
                }
            ]
        }
        first = self.post().json()
        self.assertFalse(first["routing_cache_hit"])
        self.assertTrue(self.post(start="a, ok").json()["plan_cache_hit"])
        other = self.post(mode="cheapest").json()
        self.assertFalse(other["plan_cache_hit"])
        self.assertTrue(other["routing_cache_hit"])
        get.assert_called_once()
        cache.clear()
        self.assertEqual(self.client.get(first["map_url"]).status_code, 404)

    def test_docs(self):
        self.assertContains(self.client.get("/docs/"), "SwaggerUIBundle")
        schema = self.client.get("/openapi.json").json()
        self.assertIn("422", schema["paths"]["/api/v1/route/"]["post"]["responses"])

    def no_local_station(self, state_price=True):
        data, grid = self.catalog.return_value
        grid.clear()
        data["medians"] = {"US": D("3.25")}
        if state_price:
            data["medians"]["OK"] = D("4.50")

    @patch("planner.routing.route")
    def test_starting_fuel_to_first_real_station(self, route):
        self.no_local_station()
        route.return_value = (([[-98, 35], [-97, 35]], 600 * 1609.344), False)
        with patch(
            "planner.routing.project",
            return_value=[(D(200), {"price": "3", "id": "7"})],
        ):
            trip = self.post().json()
        initial = trip["starting_fuel"]
        self.assertEqual(initial["price_source"], "OK CSV median estimate")
        self.assertEqual(initial["gallons"], 20)
        self.assertEqual(initial["cost_usd"], "90.00")
        self.assertEqual(initial["next_leg_miles"], 200)
        self.assertEqual(trip["fuel_stops"][0]["mile"], 200)
        self.assertEqual(trip["total_cost_usd"], "210.00")

    @patch("planner.routing.route")
    def test_no_stops_and_national_median(self, route):
        self.no_local_station(False)
        route.return_value = (([[-98, 35], [-97, 35]], 804672), False)
        trip = self.post().json()
        self.assertEqual(trip["fuel_stops"], [])
        self.assertEqual(
            trip["starting_fuel"]["price_source"], "US CSV median estimate"
        )
        self.assertEqual(trip["starting_fuel"]["range_after_miles"], 500)
        self.assertEqual(trip["total_cost_usd"], "162.50")

    @patch("planner.routing.route")
    def test_unreachable_first_station(self, route):
        self.no_local_station()
        route.return_value = (([[-98, 35], [-97, 35]], 965606.4), False)
        with patch(
            "planner.routing.project", return_value=[(D("500.000001"), {"price": "3"})]
        ):
            self.assertEqual(self.post().status_code, 422)

    @patch("planner.routing.requests.get")
    def test_departure_price_cache_and_carry(self, get):
        self.no_local_station()
        get.return_value.json.return_value = {
            "routes": [
                {
                    "distance": 965606.4,
                    "geometry": {"coordinates": [[-98, 35], [-97, 35]]},
                }
            ]
        }
        with patch(
            "planner.routing.project",
            return_value=[(D(250), {"price": "3", "id": "7"})],
        ):
            low = self.post(departure_price_usd="2.00").json()
            high = self.post(departure_price_usd=4).json()
            self.assertTrue(self.post(departure_price_usd=4).json()["plan_cache_hit"])
        self.assertEqual(low["starting_fuel"]["arrival_range_miles"], 250)
        self.assertEqual(low["fuel_stops"][0]["gallons"], 10)
        self.assertEqual(low["total_cost_usd"], "130.00")
        self.assertEqual(high["total_cost_usd"], "205.00")
        self.assertNotEqual(low["map_url"], high["map_url"])
        get.assert_called_once()

    def test_bad_departure_prices(self):
        for value in [0, -1, True, "NaN", {}, 1000, "3.123456789"]:
            self.assertEqual(self.post(departure_price_usd=value).status_code, 400)

    @patch("planner.routing.route")
    def test_small_numeric_departure_price(self, route):
        route.return_value = (([[-98, 35], [-97, 35]], 160934.4), False)
        response = self.post(departure_price_usd=0.00000001)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["starting_fuel"]["price"], "0.00000001")


class CatalogFailures(SimpleTestCase):
    def test_unusable_catalog_reports_service_error(self):
        from .routing import catalog

        catalog.cache_clear()
        self.addCleanup(catalog.cache_clear)
        with patch(
            "planner.routing.Path.read_text",
            return_value='{"cities": {}, "stations": [{}], "sample": false}',
        ):
            response = self.client.post(
                "/api/v1/route/",
                {"start": "Dallas, TX", "finish": "Denver, CO"},
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 503)
        self.assertIn("catalog", response.json()["error"])


class SetupTests(SimpleTestCase):
    @patch("builtins.print")
    def test_demo_and_full_catalog_selection(self, _print):
        import json
        import tempfile

        from .catalog import SAMPLE, prepare

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "data"
            with (
                patch("planner.catalog.cities", return_value={"TULSA,OK": [-96, 36]}),
                patch("planner.catalog.exits.index", return_value={}) as index,
            ):
                prepare(folder)
                catalog_file = folder / "catalog.json"
                demo = json.loads(catalog_file.read_text())
                self.assertTrue(demo["sample"])
                self.assertTrue(demo["stations"][0]["id"].startswith("DEMO-"))
                self.assertTrue(SAMPLE.is_file())
                index.assert_not_called()
                full = folder / "fuel-prices-for-be-assessment.csv"
                full.write_text(
                    "OPIS Truckstop ID,Truckstop Name,Address,City,State,Retail Price\n1,Station,Main,Tulsa,OK,3.25\n"
                )
                prepare(folder)
                actual = json.loads(catalog_file.read_text())
                self.assertFalse(actual["sample"])
                self.assertEqual([s["id"] for s in actual["stations"]], ["1"])
                full.write_text("bad headers\n")
                with self.assertRaises(ValueError):
                    prepare(folder)
                self.assertEqual(json.loads(catalog_file.read_text()), actual)
