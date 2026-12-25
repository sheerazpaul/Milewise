"""Exact minimum purchase cost on a fixed 1D route with divisible fuel."""

from decimal import ROUND_HALF_UP
from decimal import Decimal as D

RANGE = D(500)
MPG = D(10)


class Gap(Exception):
    pass


def money(value):
    return str(value.quantize(D(".01"), rounding=ROUND_HALF_UP))


def optimize(distance, candidates, mode="practical"):
    if mode not in ("practical", "cheapest"):
        raise ValueError("mode must be practical or cheapest")
    # All distances are Decimal miles. Start empty at a priced departure stop.
    best = {}
    for mile, station in candidates:
        if 0 <= mile < distance and (
            mile not in best or D(station["price"]) < D(best[mile]["price"])
        ):
            best[mile] = station
    if D(0) not in best:
        raise Gap("No departure price within 15 miles")
    minimum, stops = _solve(distance, best)
    total = minimum

    # Try dropping a purchase and redistributing gallons among the others.
    # A neighboring purchase can absorb a tiny top-up even when the top-up
    # station itself is essential to bridge a 500-mile gap.
    def small(purchases):
        return sum(s["gallons"] < 5 for s in purchases[1:])

    while mode == "practical":
        options = []
        for stop in stops[1:]:
            trial = {s["mile"]: best[s["mile"]] for s in stops if s != stop}
            try:
                cost, purchases = _solve(distance, trial)
            except Gap:
                continue
            if cost <= minimum + D("2") and (
                cost <= total or small(purchases) < small(stops)
            ):
                options.append((cost, purchases))
        if not options:
            break
        total, stops = min(options, key=lambda pair: (small(pair[1]), pair[0]))

    fuel = D(0)
    for i, stop in enumerate(stops):
        end = stops[i + 1]["mile"] if i + 1 < len(stops) else distance
        leg = end - stop["mile"]
        fuel += stop["gallons"] * MPG
        if not 0 < leg <= fuel <= RANGE:
            raise Gap("Purchase plan cannot cover the next segment")
        stop.update(
            mile=float(stop["mile"]),
            gallons=float(stop["gallons"]),
            next_leg_miles=float(leg),
            range_after_miles=float(fuel),
            arrival_range_miles=float(fuel - leg),
        )
        fuel -= leg
    if fuel:
        raise Gap("Unexpected final fuel balance")
    return {
        "distance_miles": float(distance),
        "gallons": float(distance / MPG),
        "total_cost_usd": money(total),
        "fuel_stops": stops,
        "mode": mode,
        "minimum_cost_usd": money(minimum),
        "premium_usd": money(D(money(total)) - D(money(minimum))),
    }


def _solve(distance, best):
    miles = sorted(best) + [distance]
    prices = [D(best[x]["price"]) for x in miles[:-1]] + [D(0)]
    # Monotonic stack finds the first strictly cheaper future station.
    stack = [len(miles) - 1]
    next_low = {}
    for i in reversed(range(len(miles) - 1)):
        while prices[stack[-1]] >= prices[i]:
            stack.pop()
        next_low[i] = stack[-1]
        stack.append(i)

    remaining = total = D(0)
    stops = []
    for i, mile in enumerate(miles[:-1]):
        gap = miles[i + 1] - mile
        if gap > RANGE:
            raise Gap(f"Fuel gap exceeds 500 miles after mile {mile:.1f}")
        target = min(RANGE, miles[next_low[i]] - mile)
        buy = max(D(0), target - remaining)
        remaining += buy
        if buy:
            gallons = buy / MPG
            cost = gallons * prices[i]
            total += cost
            stops.append(
                {
                    **best[mile],
                    "mile": mile,
                    "gallons": gallons,
                    "cost_usd": money(cost),
                }
            )
        remaining -= gap
    return total, stops
