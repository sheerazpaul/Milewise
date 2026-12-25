"""Read Travel Mapping US interstate waypoints offline."""

import csv
import re
from collections import defaultdict
from math import cos, hypot, radians
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

DIRECTORY = Path("data/exits")
ROAD = re.compile(r"\bI[- ]?(\d{1,3})\b", re.I)
EXIT = re.compile(r"\bEXIT\s*#?(\d+[A-Z]?)\b", re.I)


def roads(folder):
    with (folder / "usai.csv").open(encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream, delimiter=";"):
            match = ROAD.fullmatch(row["route"])
            if match:
                yield row["region"], match[1], row["root"] + ".wpt"


def index(folder=DIRECTORY):
    result = defaultdict(set)
    if not (folder / "usai.csv").exists():
        return result
    for state, road, filename in roads(folder):
        path = folder / filename
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf8").splitlines():
            if not line.strip():
                continue
            label, *_, url = line.split()
            if re.fullmatch(r"\d+[A-Z]?", label):
                query = parse_qs(urlsplit(url).query)
                result[state, road, label].add(
                    (float(query["lon"][0]), float(query["lat"][0]))
                )
    return result


def locate(points, address, state, center):
    if not points or not center:
        return None
    exits = EXIT.findall(address.upper())
    if len(exits) != 1:
        return None
    x, y = center
    matches = set()
    for road in ROAD.findall(address):
        for lon, lat in points.get((state, road, exits[0]), ()):
            if hypot((lon - x) * 69 * cos(radians(y)), (lat - y) * 69) <= 15:
                matches.add((lon, lat))
    return list(matches.pop()) if len(matches) == 1 else None
