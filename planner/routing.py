import json
import re
from collections import defaultdict
from decimal import ROUND_CEILING, InvalidOperation
from decimal import Decimal as D
from functools import lru_cache
from math import cos, floor, hypot, isfinite, radians
from pathlib import Path
from statistics import median

import requests
from django.conf import settings
from django.core.cache import cache

from .catalog import key
from .fuel import optimize


class NoConnection(ValueError):
    pass


class RoutingError(Exception):
    pass


@lru_cache(maxsize=1)
def catalog():
    try:
        data = json.loads(
            (Path(settings.BASE) / "data/catalog.json").read_text(encoding="utf8")
        )
        return _index_catalog(data)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        InvalidOperation,
        OverflowError,
    ) as exc:
        raise RoutingError(
            "Rebuild the fuel catalog with python -m planner.catalog"
        ) from exc


def _index_catalog(data):
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("cities"), dict)
        or not data.get("stations")
        or "sample" not in data
    ):
        raise RoutingError("Invalid fuel catalog. Run python -m planner.catalog")
    grid = defaultdict(list)
    prices = defaultdict(list)
    for station in data.pop("stations"):
        x, y = station["point"]
        price = D(station["price"])
        if (
            not price.is_finite()
            or price <= 0
            or not station["id"]
            or not -180 <= x <= 180
            or not -85 <= y <= 85
        ):
            raise ValueError("Invalid station")
        grid[floor(x * 2), floor(y * 2)].append(station)
        prices[station["city"].rsplit(", ", 1)[-1]].append(price)
    data["medians"] = {state: median(values) for state, values in prices.items()}
    data["medians"]["US"] = median(p for values in prices.values() for p in values)
    return data, grid


def route(a, b):
    coords = ";".join(f"{x:.6f},{y:.6f}" for x, y in (a, b))
    token = "osrm:" + coords
    saved = cache.get(token)
    if saved:
        return saved, True
    try:
        res = requests.get(
            f"{settings.OSRM}/route/v1/driving/{coords}",
            params={"overview": "full", "geometries": "geojson", "steps": "false"},
            headers={"User-Agent": "SpotterFuelPlanner/1.0"},
            timeout=(4, 18),
        )
        if res.status_code == 400 and res.json().get("code") in (
            "NoRoute",
            "NoSegment",
        ):
            raise NoConnection("No connected driving route")
        res.raise_for_status()
        obj = res.json()["routes"][0]
        line = obj["geometry"]["coordinates"]
        length = float(obj["distance"])
        if (
            not isinstance(line, list)
            or len(line) < 2
            or not isfinite(length)
            or not 1 <= length <= 50_000_000
            or any(
                not isinstance(pt, list)
                or len(pt) != 2
                or not all(type(v) in (float, int) for v in pt)
                or not -180 <= pt[0] <= 180
                or not -85 <= pt[1] <= 85
                for pt in line
            )
            or all(pt == line[0] for pt in line)
        ):
            raise RoutingError("Empty driving route")
    except NoConnection:
        raise
    except (
        requests.RequestException,
        ValueError,
        AttributeError,
        KeyError,
        TypeError,
        IndexError,
        OverflowError,
    ) as exc:
        raise RoutingError(
            "Routing provider unavailable or returned invalid data"
        ) from exc
    cache.set(token, (line, length), 3600)
    return (line, length), False


def project(line, distance, grid):
    # Match on short chords but accumulate mileage along every bend.
    # Retain full geometry for the map and scale progress to provider mileage.
    nearest = {}
    start = line[0]
    covered = arc = 0.0
    for i, end in enumerate(line[1:], 1):
        px, py = line[i - 1]
        arc += hypot(
            (end[0] - px) * 69.17 * cos(radians((py + end[1]) / 2)), (end[1] - py) * 69
        )
        x, y = start
        sx = 69.17 * cos(radians((y + end[1]) / 2))
        dx, dy = (end[0] - x) * sx, (end[1] - y) * 69.0
        length = hypot(dx, dy)
        if not length or (arc < 0.3 and i < len(line) - 1):
            continue

        def cells(a, b, pad):
            return range(floor(2 * (min(a, b) - pad)), floor(2 * (max(a, b) + pad)) + 1)

        pad = 5 if covered else 15
        for gx in cells(x, end[0], pad / sx):
            for gy in cells(y, end[1], pad / 69):
                for station in grid.get((gx, gy), ()):
                    lon, lat = station["point"]
                    u, v = (lon - x) * sx, (lat - y) * 69
                    t = min(1, max(0, (u * dx + v * dy) / length**2))
                    offset = hypot(u - t * dx, v - t * dy)
                    departure = covered == 0 and hypot(u, v) <= 15
                    if departure:
                        offset, t = hypot(u, v), 0
                    if not departure and offset > 5:
                        continue
                    old = nearest.get(station["id"])
                    if old and (old[1] == 0 or old[0] <= offset):
                        continue
                    nearest[station["id"]] = offset, covered + t * arc, station
        covered += arc
        arc = 0.0
        start = end
    if not covered:
        raise RoutingError("Degenerate geometry")
    for offset, progress, station in nearest.values():
        mile = (distance * D(str(progress / covered))).quantize(D(".000001"))
        yield mile, {**station, "offset_miles": round(offset, 2)}


def plan(start, finish, mode="practical", departure_price_usd=None):
    if mode not in ("practical", "cheapest"):
        raise ValueError("Use practical or cheapest mode")
    if departure_price_usd is not None:
        price = str(departure_price_usd)
        if (
            isinstance(departure_price_usd, D)
            and -8 <= departure_price_usd.as_tuple().exponent <= 2
        ):
            price = format(departure_price_usd, "f")
        if not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,8})?", price) or D(price) <= 0:
            raise ValueError(
                "Enter a positive departure price below $1,000 with up to 8 decimals"
            )
        departure_price_usd = price
    keys = key(start), key(finish)
    data, grid = catalog()
    a, b = (data["cities"].get(k) for k in keys)
    if not a or not b or a == b:
        raise ValueError("Use two different known US cities in City, ST format")
    state = keys[0].split(",")[-1]
    token = f"plan:{mode}:{state}:{departure_price_usd}:{a[0]},{a[1]}:{b[0]},{b[1]}"
    saved = cache.get(token)
    if saved:
        return dict(saved, routing_cache_hit=True, plan_cache_hit=True)
    (line, meters), hit = route(a, b)
    distance = (D(str(meters)) / D("1609.344")).quantize(
        D(".000001"), rounding=ROUND_CEILING
    )
    offers = list(project(line, distance, grid))
    departure = "Empty tank. Local departure price within 15 mi."
    starting_fuel = None
    if departure_price_usd is not None or not any(m == 0 for m, _ in offers):
        # Include pre-trip fuel in the same optimization and leg replay as purchases.
        # Keep it separate from actual OPIS stations in the response.
        if departure_price_usd is not None:
            source = "user supplied"
            price = departure_price_usd
        else:
            region = state if state in data["medians"] else "US"
            source = f"{region} CSV median estimate"
            price = str(data["medians"][region])
        offers = [(m, s) for m, s in offers if m > 0]
        offers.append((D(0), {"price": price, "price_source": source}))
        departure = f"Starting fuel included at ${price}/gal ({source})."
    result = optimize(distance, offers, mode)
    if "price_source" in result["fuel_stops"][0]:
        starting_fuel = result["fuel_stops"].pop(0)
    response = dict(
        **result,
        starting_fuel=starting_fuel,
        geometry={"type": "LineString", "coordinates": line},
        plan_cache_hit=False,
        routing_cache_hit=hit,
        sample_data=data["sample"],
        assumptions=(
            "Demo with fictional stations and prices. " if data["sample"] else ""
        )
        + f"{departure} Other stops within 5 mi. "
        "Exit or city estimates unless overridden. Excludes detours. USD, 10 mpg, 500 mi range.",
    )

    cache.set(token, response, 1800)
    return response
