"""Live HTTP smoke test against a fresh local server, at least one second between routes."""

import argparse
import statistics
import time
from decimal import ROUND_HALF_UP
from decimal import Decimal as D

import requests

ROUTES = [
    ("Oklahoma City, OK", "Chicago, IL"),
    ("Oklahoma City, OK", "Tulsa, OK"),
    ("Dallas, TX", "Denver, CO"),
    ("Oklahoma City, OK", "New York, NY"),
    ("Los Angeles, CA", "New York, NY"),
    ("Los Angeles, CA", "San Diego, CA"),
]


def check(result):
    remaining = cost = D(0)
    stops = ([result["starting_fuel"]] if result["starting_fuel"] else []) + result[
        "fuel_stops"
    ]
    assert isinstance(result["sample_data"], bool) and stops[0]["mile"] == 0
    for i, stop in enumerate(stops):
        end = stops[i + 1]["mile"] if i + 1 < len(stops) else result["distance_miles"]
        leg = D(str(end)) - D(str(stop["mile"]))
        gallons = D(str(stop["gallons"]))
        cost += gallons * D(stop["price"])
        remaining += gallons * 10
        assert 0 < leg <= remaining <= 500
        assert remaining == D(str(stop["range_after_miles"]))
        remaining -= leg
        assert leg == D(str(stop["next_leg_miles"]))
        assert remaining == D(str(stop["arrival_range_miles"]))
    assert remaining == 0
    assert cost.quantize(D(".01"), rounding=ROUND_HALF_UP) == D(
        result["total_cost_usd"]
    )


def measure(base):
    failures = []
    for start, finish in ROUTES:
        print(start, "->", finish, flush=True)
        times = []
        for i in range(6):
            before = time.perf_counter()
            response = requests.post(
                base + "/api/v1/route/",
                json=dict(start=start, finish=finish),
                timeout=35,
            )
            elapsed = (time.perf_counter() - before) * 1000
            if not response.ok:
                print(response.status_code, response.text[:200])
                failures.append(f"{start} to {finish} (HTTP {response.status_code})")
                break
            trip = response.json()
            check(trip)
            if not i:
                print(
                    "initial ms",
                    round(elapsed, 1),
                    "dataset",
                    "demo" if trip["sample_data"] else "assessment",
                    "routing hit",
                    trip["routing_cache_hit"],
                    "miles",
                    trip["distance_miles"],
                    "USD",
                    trip["total_cost_usd"],
                    "starting fuel",
                    trip["starting_fuel"],
                    "premium",
                    trip["premium_usd"],
                    "gal",
                    [s["gallons"] for s in trip["fuel_stops"]],
                )
                assert requests.get(trip["map_url"], timeout=10).ok
            else:
                assert trip["plan_cache_hit"]
                times.append(elapsed)
        if len(times) == 5:
            print("warm median ms", round(statistics.median(times), 1), flush=True)
        time.sleep(1.1)
    if failures:
        raise SystemExit("Failed routes: " + ", ".join(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    measure(parser.parse_args().base)
