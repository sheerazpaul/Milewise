"""Offline city lookup and fuel catalog construction."""

import csv
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import median

from . import exits

STATES = set(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split()
)


def key(value):
    if not isinstance(value, str) or len(value) > 120 or value.count(",") != 1:
        raise ValueError("Enter a US city and state code, e.g. Chicago, IL")
    city, state = value.upper().split(",")
    if (
        state.strip() not in STATES
        or not re.fullmatch(r"[A-Z0-9 .'&()/-]+", city)
        or not city.strip()
    ):
        raise ValueError("Use a US city and two-letter state")
    city = re.sub(r"[^A-Z0-9]", "", re.sub(r"\bSAINT\b", "ST", city))
    return city + "," + state.strip()


def cities():
    import zipcodes

    points = defaultdict(list)
    for row in zipcodes.filter_by(active=True):
        state = row["state"]
        if state not in STATES or not row["lat"] or not row["long"]:
            continue
        xy = float(row["long"]), float(row["lat"])
        for name in [row["city"], *(row.get("acceptable_cities") or [])]:
            if not name or "," in name:
                continue
            points[key(name + "," + state)].append(xy)
    return {k: list(map(median, zip(*v, strict=True))) for k, v in points.items()}


def build(path, lookup, overrides=None, points=None):
    unique = {}
    skipped = duplicates = 0
    overrides = {} if overrides is None else overrides
    if not isinstance(overrides, dict):
        raise ValueError("Expected an OPIS coordinate object")
    for uid, pair in overrides.items():
        if not (
            isinstance(pair, list)
            and len(pair) == 2
            and all(type(v) in (int, float) for v in pair)
            and (-180 <= pair[0] <= -65 or 172 <= pair[0] <= 180)
            and 18 <= pair[1] <= 72
        ):
            raise ValueError(f"Invalid longitude/latitude for OPIS {uid}")
    with path.open(encoding="utf-8-sig", errors="replace", newline="") as f:
        reader = csv.DictReader(f)
        required = {
            "OPIS Truckstop ID",
            "Truckstop Name",
            "Address",
            "City",
            "State",
            "Retail Price",
        }
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("Unexpected Spotter CSV headers")
        for row in reader:
            try:
                uid, name, address, city, state, price = [
                    row[k].strip()
                    for k in (
                        "OPIS Truckstop ID",
                        "Truckstop Name",
                        "Address",
                        "City",
                        "State",
                        "Retail Price",
                    )
                ]
                price = Decimal(price)
                place = city + ", " + state
                center = lookup.get(key(place))
                junction = exits.locate(points, address, state, center)
                point = overrides.get(uid) or junction or center
                if (
                    not uid
                    or not price.is_finite()
                    or price <= 0
                    or not point
                    or state not in STATES
                ):
                    raise ValueError
            except (AttributeError, ValueError, InvalidOperation):
                skipped += 1
                continue
            if uid in unique:
                duplicates += 1
                if Decimal(unique[uid]["price"]) <= price:
                    continue
            unique[uid] = dict(
                id=uid,
                name=name,
                address=address,
                city=place,
                point=point,
                price=str(price),
                precision="override"
                if uid in overrides
                else ("exit estimate" if junction else "city estimate"),
            )
    if not unique:
        raise ValueError("No usable US stations")
    return dict(
        cities=lookup,
        stations=list(unique.values()),
        skipped=skipped,
        duplicates=duplicates,
        sample=path.name == "sample.csv",
    )


SAMPLE = Path(__file__).with_name("sample.csv")


def prepare(folder=Path("data"), source=None):
    folder.mkdir(parents=True, exist_ok=True)
    full = folder / "fuel-prices-for-be-assessment.csv"
    if source is None:
        source = full if full.is_file() else SAMPLE
    extra = folder / "coordinates.json"
    demo = source.name == "sample.csv"
    print(
        "Demo mode: fictional stations and prices" if demo else f"Loading {source}",
        flush=True,
    )
    data = build(
        source,
        cities(),
        json.loads(extra.read_text()) if not demo and extra.exists() else {},
        {} if demo else exits.index(folder / "exits"),
    )

    print(Counter(item["precision"] for item in data["stations"]))
    tmp = folder / "catalog.tmp"
    tmp.write_text(json.dumps(data), encoding="utf8")
    tmp.replace(folder / "catalog.json")
    print(
        source,
        len(data["stations"]),
        "stations,",
        data["duplicates"],
        "duplicate rows,",
        data["skipped"],
        "unmatched or invalid",
    )


if __name__ == "__main__":
    import sys

    prepare(source=Path(sys.argv[1]) if len(sys.argv) > 1 else None)
