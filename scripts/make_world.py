#!/usr/bin/env python3
"""
Writes frontend/world.json: every country with its time zones, and the coastlines for the map of the branches.

    python scripts/make_world.py ne_110m_land.geojson

Countries and time zones come from the tzdata package (public domain). The coastlines are "Land, 1:110m" of Natural Earth, also public
domain: https://www.naturalearthdata.com/downloads/110m-physical-vectors/. Run it again when tzdata has new zones, once or twice a year.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import tzdata

OUT = Path(__file__).resolve().parent.parent / "frontend" / "world.json"
ZONES = Path(tzdata.__file__).parent / "zoneinfo"
Point = Tuple[float, float]
NAMES = {  # as people say them; the table calls Britain "Britain (UK)"
    "GB": "United Kingdom", "KR": "South Korea", "KP": "North Korea", "MM": "Myanmar", "CI": "Ivory Coast", "CD": "Congo (Kinshasa)", "CG": "Congo (Brazzaville)", "SZ": "Eswatini", "VA": "Vatican City", "FK": "Falkland Islands",
}


def degrees(text: str) -> float:
    """'+5130' or '-0000731' (degrees, minutes, sometimes seconds) as a number."""
    sign, digits = (-1 if text[0] == "-" else 1), text[1:]
    whole = len(digits) - (4 if len(digits) > 5 else 2)
    parts = [digits[:whole], digits[whole:whole + 2], digits[whole + 2:] or "0"]
    return sign * (int(parts[0]) + int(parts[1]) / 60 + int(parts[2]) / 3600)


def rows(name: str) -> List[List[str]]:
    return [line.split("\t") for line in (ZONES / name).read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]


def countries() -> Dict[str, Dict[str, object]]:
    found: Dict[str, Dict[str, object]] = {code: {"name": NAMES.get(code, name), "zones": {}} for code, name in rows("iso3166.tab")}
    for code, place, zone, *_ in rows("zone.tab"):
        lat, lon = re.findall(r"[+-]\d+", place)
        found[code]["zones"][zone] = [round(degrees(lat), 2), round(degrees(lon), 2)]  # type: ignore[index]
    return {code: c for code, c in sorted(found.items(), key=lambda item: str(item[1]["name"])) if c["zones"]}


def simpler(line: List[Point], off: float) -> List[Point]:
    """Douglas and Peucker: leave out points that are no further than `off` degrees from the line without them."""
    if len(line) < 3:
        return line
    (x1, y1), (x2, y2) = line[0], line[-1]
    length = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
    far, at = max((abs((x2 - x1) * (y1 - y) - (x1 - x) * (y2 - y1)) / length if length else ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5, n) for n, (x, y) in enumerate(line[1:-1], 1))
    return simpler(line[:at + 1], off)[:-1] + simpler(line[at:], off) if far > off else [line[0], line[-1]]


def land(path: str) -> str:
    """One path for SVG: x is the longitude, y the latitude turned around, in tenths of a degree."""
    found = []
    for feature in json.loads(Path(path).read_text(encoding="utf-8"))["features"]:
        ring = [(x, y) for x, y in feature["geometry"]["coordinates"][0]]
        if max(y for _, y in ring) < -60:
            continue  # the ice of Antarctica would take a quarter of the map
        points = [(round(x * 10), round(-y * 10)) for x, y in simpler(ring[:-1], 0.35)]
        if len(points) > 2:
            found.append(f"M{points[0][0]} {points[0][1]}" + "".join(f"l{b[0] - a[0]} {b[1] - a[1]}" for a, b in zip(points, points[1:], strict=False)) + "z")
    return "".join(found)


if __name__ == "__main__":
    OUT.write_text(json.dumps({"countries": countries(), "land": land(sys.argv[1])}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(OUT, OUT.stat().st_size, "bytes")
