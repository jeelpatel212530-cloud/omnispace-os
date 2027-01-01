"""
Drawings of floor plans for tests: from a plan whose rooms are known, in the ways that architects, printers and phones make them.
So what was read can be compared with what is there.
"""

from __future__ import annotations

import itertools
import math
import random
from typing import Any, Dict, List, Tuple

import cv2
import numpy as np

from backend import pictures
from backend.plan_geometry import KINDS, SHAFTS, generate
from backend.plan_words import check_spec, complete, read_words
from tests.pen import Grey, Pen, blurred, far, mixed, noise, paper, paste


def plan(text: str) -> Dict[str, Any]:
    spec, _ = read_words(text)
    return generate(complete(check_spec(spec))[0])


def _slanting(width: int, height: int, step: int, ink: int) -> Grey:
    sheet = paper(width, height)
    pen = Pen(sheet)
    for x in range(-height, width, step):
        pen.line((x, 0, x + height, height), fill=ink)
    return sheet


def size_of_words(text: str, wide: float, scale: float) -> float:
    """In pixels, so that they fit into a room that is `wide` pixels wide."""
    return min(0.6 * scale, wide / max(len(line) for line in text.split("\n")) * 1.6)


def draw(layout: Dict[str, Any], floor: int = 1, walls: str = "solid", scale: float = 24, labels: bool = True, furniture: bool = True, sizes: bool = False, desks: bool = False, hatched: bool = False, windows: bool = False, margin: int = 90, seed: int = 1, font: str = "sans", within: bool = False) -> Grey:
    """
    One floor as a picture. `walls`: "solid" (thick black), "double" (two thin lines) or "thin" (one line). `scale`: pixels for a metre.
    `desks`: long benches drawn as rows of touching boxes. `hatched`: slanting lines inside of double walls.
    `windows`: most of each outer wall is glass, drawn as three fine lines across the opening. `font`: the file of another one than the usual.
    `within`: a name is never higher than its small room, so that its white ground wipes out no wall.
    """
    luck = random.Random(seed)
    parts = [p for p in layout["parts"] if p["floor"] == floor]
    width, depth = max(p["x"] + p["w"] for p in parts), max(p["y"] + p["d"] for p in parts)
    picture = paper(round(width * scale) + 2 * margin, round(depth * scale) + 2 * margin)
    d = Pen(picture, font)
    half = {"solid": 0.12, "double": 0.12, "thin": 0.03}[walls] * scale

    def at(x: float, y: float) -> Tuple[float, float]:
        return x * scale + margin, y * scale + margin

    def bar(x1: float, y1: float, x2: float, y2: float, grow: float, ink: int) -> None:
        (a, b), (c, e) = at(min(x1, x2), min(y1, y2)), at(max(x1, x2), max(y1, y2))
        d.rectangle((a - grow, b - grow, c + grow, e + grow), fill=ink)

    edges = [(p["x"], p["y"], p["x"] + p["w"], p["y"]) for p in parts] + [(p["x"], p["y"] + p["d"], p["x"] + p["w"], p["y"] + p["d"]) for p in parts]
    edges += [(p["x"], p["y"], p["x"], p["y"] + p["d"]) for p in parts] + [(p["x"] + p["w"], p["y"], p["x"] + p["w"], p["y"] + p["d"]) for p in parts]
    for e in edges:
        bar(*e, half, 0)
    if walls == "double":
        for e in edges:
            bar(*e, half - max(1.5, scale * 0.05), 255)
        if hatched:
            height, across_all = picture.shape
            inner = paper(across_all, height, 0)
            pen = Pen(inner)
            for x1, y1, x2, y2 in edges:
                (a, b), (c, e) = at(min(x1, x2), min(y1, y2)), at(max(x1, x2), max(y1, y2))
                grow = half - max(1.5, scale * 0.05)
                pen.rectangle((a - grow, b - grow, c + grow, e + grow), fill=255)
            slanting = _slanting(across_all, height, 5, 70)
            picture[inner > 0] = slanting[inner > 0]
    for p in parts if windows else []:
        reach = max(half, 0.1 * scale)
        for side, outer, long in (("N", p["y"] < 0.01, p["w"]), ("S", p["y"] + p["d"] > depth - 0.01, p["w"]), ("W", p["x"] < 0.01, p["d"]), ("E", p["x"] + p["w"] > width - 0.01, p["d"])):
            if not outer or p["kind"] not in KINDS or long < 2.2 or any(door["side"] == side for door in p["doors"]):
                continue
            a, b = (p["x"], p["x"] + p["w"]) if side in "NS" else (p["y"], p["y"] + p["d"])
            a, b = a + 0.18 * long, b - 0.18 * long
            across = {"N": p["y"], "S": p["y"] + p["d"], "W": p["x"], "E": p["x"] + p["w"]}[side]
            ends = ((a, across), (b, across)) if side in "NS" else ((across, a), (across, b))
            bar(*ends[0], *ends[1], reach, 0)  # the frame, then the glass
            (x1, y1), (x2, y2) = at(*ends[0]), at(*ends[1])
            one = (x1 + 2 - reach * (side in "WE"), y1 + 2 - reach * (side in "NS"), x2 - 2 + reach * (side in "WE"), y2 - 2 + reach * (side in "NS"))
            d.rectangle(one, fill=255)
            d.rectangle((x1 - reach * (side in "WE"), y1 - reach * (side in "NS"), x2 + reach * (side in "WE"), y2 + reach * (side in "NS")), outline=0, width=1)
            d.line((x1, y1, x2, y2), fill=0, width=1)
    for p in parts:  # doors: the wall is open, with the leaf and the quarter circle of its way
        for door in p["doors"]:
            w = door["w"]
            along = min(max(door["at"], w / 2 + 0.3), (p["w"] if door["side"] in "NS" else p["d"]) - w / 2 - 0.3)  # nobody puts a door right into the corner
            if door["side"] in "NS":
                y = p["y"] + (p["d"] if door["side"] == "S" else 0)
                bar(p["x"] + along - w / 2, y, p["x"] + along + w / 2, y, half + 1, 255)
                x0, (cx, cy) = p["x"] + along - w / 2, at(p["x"] + along - w / 2, y)
                inward = -1 if door["side"] == "S" else 1
                d.line((*at(x0, y), *at(x0, y + inward * w)), fill=0, width=2)
                r = w * scale
                d.arc((cx - r, cy - r, cx + r, cy + r), *((0, 90) if inward > 0 else (270, 360)), fill=60)
            else:
                x = p["x"] + (p["w"] if door["side"] == "E" else 0)
                bar(x, p["y"] + along - w / 2, x, p["y"] + along + w / 2, half + 1, 255)
    for p in parts:
        (x1, y1), (x2, y2) = at(p["x"], p["y"]), at(p["x"] + p["w"], p["y"] + p["d"])
        if p["kind"] == "stairs":
            for n in range(1, 10):
                y = y1 + (y2 - y1) * n / 12 + (y2 - y1) / 12
                d.line((x1 + half, y, x2 - half, y), fill=0, width=1)
        elif p["kind"] == "lift":
            d.line((x1, y1, x2, y2), fill=0, width=1)
            d.line((x1, y2, x2, y1), fill=0, width=1)
        elif furniture and p["kind"] in KINDS and p["w"] > 4 and p["d"] > 4:
            if desks:  # three benches from front to back, each divided into places
                for col in range(3):
                    a, b = at(p["x"] + p["w"] * (0.2 + 0.24 * col), p["y"] + 1.3)
                    places = int((p["d"] - 2.6) / 0.8)
                    for place in range(places):
                        d.rectangle((a, b + place * 0.8 * scale, a + 1.1 * scale, b + (place + 1) * 0.8 * scale), outline=0)
            else:
                for row in range(int((p["d"] - 2.5) // 1.8)):
                    for col in range(int((p["w"] - 1.5) // 1.6)):
                        a, b = at(p["x"] + 0.9 + col * 1.6, p["y"] + 1.6 + row * 1.8)
                        d.rectangle((a, b, a + 1.0 * scale, b + 0.5 * scale), outline=90)
        if labels and (p["kind"] in KINDS or p["kind"] in SHAFTS):
            text = f"{p['code']}\n{p['name']}" if p.get("code") else p["name"]
            if sizes:
                text += f"\n{p['w']:.1f} x {p['d']:.1f} m"
            size = size_of_words(text, x2 - x1, scale)
            d.text(((x1 + x2) / 2, (y1 + y2) / 2), text, min(size, 0.85 * size_of_words(text, x2 - x1 - 2 * half, scale), 0.6 * (y2 - y1) / (text.count("\n") + 1)) if within else size, paper=True)
    (x1, y1), (x2, y2) = at(0, 0), at(width, depth)  # a line with the length, outside
    d.line((x1, y1 - 45, x2, y1 - 45), fill=0, width=1)
    for x in (x1, x2):
        d.line((x, y1 - 52, x, y1 - 20), fill=0, width=1)
    d.text(((x1 + x2) / 2, y1 - 58), f"{width:.2f} m", 16)
    d.text((x1, y2 + 45), f"FLOOR PLAN  LEVEL {floor}   SCALE 1:100   SHEET {luck.randint(1, 20)}", 18, middle=False)
    return picture


def crooked(seed: int = 1) -> Dict[str, Any]:
    """
    A floor without a corridor through the middle, as houses and old schools have it: a rectangle that is divided again and again at no even measure, so that rooms of all sizes
    lie beside each other and open into each other. Some of the rooms at the edge are missing, so the outline has corners.
    """
    luck = random.Random(f"crooked {seed}")
    width, depth = luck.uniform(14, 30), luck.uniform(11, 22)

    def divided(x: float, y: float, w: float, d: float) -> List[Tuple[float, float, float, float]]:
        long = max(w, d)
        if long < 5.2 or w * d < luck.uniform(14, 45) and long < 2.6 * min(w, d):
            return [(x, y, w, d)]
        cut = round(max(2.1, min(long - 2.1, long * luck.uniform(0.28, 0.72))), 2)
        return [*divided(x, y, cut, d), *divided(x + cut, y, w - cut, d)] if w > d else [*divided(x, y, w, cut), *divided(x, y + cut, w, d - cut)]

    boxes = divided(0, 0, round(width, 2), round(depth, 2))
    corners = [b for b in boxes if (b[0] == 0 or b[0] + b[2] > width - 0.02) and (b[1] == 0 or b[1] + b[3] > depth - 0.02)]
    for box in luck.sample(corners, min(len(corners), luck.randint(0, 2))) if len(boxes) > 5 else []:
        boxes.remove(box)
    left, top = min(b[0] for b in boxes), min(b[1] for b in boxes)
    names = [("classroom", "Class Room"), ("office", "Office"), ("storage_room", "Store"), ("library", "Library"), ("washroom", "Toilet"), ("canteen", "Kitchen"), ("staff_room", "Staff Room")]
    parts: List[Dict[str, Any]] = []
    for n, (x, y, w, d) in enumerate(boxes, 1):
        kind, name = luck.choice(names if w * d > 9 else names[2:3] + names[4:5])
        parts.append({"floor": 1, "x": x - left, "y": y - top, "w": w, "d": d, "kind": kind, "name": name, "code": str(100 + n) if seed % 3 else "", "doors": []})
    joined = {0}
    while len(joined) < len(parts):  # a door from each room to one that can be reached already
        ways = []
        for a in sorted(joined):
            for b in set(range(len(parts))) - joined:
                p, q = parts[a], parts[b]
                for side, touch, lo, hi, begin in (("E", abs(p["x"] + p["w"] - q["x"]), max(p["y"], q["y"]), min(p["y"] + p["d"], q["y"] + q["d"]), p["y"]), ("W", abs(q["x"] + q["w"] - p["x"]), max(p["y"], q["y"]), min(p["y"] + p["d"], q["y"] + q["d"]), p["y"]),
                                                   ("S", abs(p["y"] + p["d"] - q["y"]), max(p["x"], q["x"]), min(p["x"] + p["w"], q["x"] + q["w"]), p["x"]), ("N", abs(q["y"] + q["d"] - p["y"]), max(p["x"], q["x"]), min(p["x"] + p["w"], q["x"] + q["w"]), p["x"])):
                    if touch < 0.02 and hi - lo > 1.7:
                        ways.append((a, b, side, (lo + hi) / 2 - begin))
        if not ways:
            break
        a, b, side, at = luck.choice(ways)
        parts[a]["doors"].append({"side": side, "at": at, "w": luck.choice((0.8, 0.9, 1.0))})
        joined.add(b)
    return {"parts": [parts[n] for n in sorted(joined)]}


def coloured(picture: Grey, layout: Dict[str, Any], floor: int = 1, scale: float = 24, margin: int = 90, seed: int = 1) -> Grey:
    """The same drawing as an architect colours it for a brochure: every kind of room in a colour of its own, tiles in some, the walls in a dark colour, often a lawn around."""
    luck = random.Random(f"colours {seed}")
    parts = [p for p in layout["parts"] if p["floor"] == floor]
    of_kind = {kind: luck.randint(168, 246) for kind in sorted({p["kind"] for p in parts})}
    ink, lawn = luck.choice((0, 0, 50, 85, 110)), luck.choice((255, 255, 225, 190))
    colours = np.full(picture.shape, lawn, np.uint8)
    for p in parts:
        x1, y1, x2, y2 = (round(v * scale) + margin for v in (p["x"], p["y"], p["x"] + p["w"], p["y"] + p["d"]))
        colours[y1:y2, x1:x2] = of_kind[p["kind"]]
        if p["kind"] in ("washroom", "canteen", "corridor") and seed % 2:  # tiles
            step = max(6, round(luck.choice((0.3, 0.45, 0.6)) * scale))
            colours[y1:y2:step, x1:x2] = colours[y1:y2, x1:x2:step] = max(120, of_kind[p["kind"]] - 35)
    return np.minimum(np.maximum(picture, ink), colours)


def surveyed(layout: Dict[str, Any], floor: int = 1, scale: float = 26, labels: bool = True, seed: int = 1) -> Grey:
    """
    As a surveyor measures an old building: thick outer walls with slanting lines and windows in niches, thin walls inside as two fine lines,
    basins and showers, porches with steps, chains of measures on two sides, a title with two scales below.
    """
    luck, parts = random.Random(seed), truth(layout, floor)
    width, depth = max(p["x"] + p["w"] for p in parts), max(p["y"] + p["d"] for p in parts)
    margin, thick, fine = 190, 0.45 * scale, 0.1 * scale
    picture = paper(round(width * scale) + 2 * margin, round(depth * scale) + 2 * margin + 60)
    d = Pen(picture)

    def at(x: float, y: float) -> Tuple[float, float]:
        return x * scale + margin, y * scale + margin

    def outer(x: float, y: float) -> bool:
        return not any(p["x"] - 0.01 <= x <= p["x"] + p["w"] + 0.01 and p["y"] - 0.01 <= y <= p["y"] + p["d"] + 0.01 for p in parts)

    walls: List[Tuple[float, float, float, float, int, int]] = []  # and to which side it faces outside, 0 and 0 for one inside
    for p in parts:
        for x1, y1, x2, y2, ox, oy in ((p["x"], p["y"], p["x"] + p["w"], p["y"], 0, -1), (p["x"], p["y"] + p["d"], p["x"] + p["w"], p["y"] + p["d"], 0, 1),
                                       (p["x"], p["y"], p["x"], p["y"] + p["d"], -1, 0), (p["x"] + p["w"], p["y"], p["x"] + p["w"], p["y"] + p["d"], 1, 0)):
            out = outer((x1 + x2) / 2 + 0.3 * ox, (y1 + y2) / 2 + 0.3 * oy)
            walls.append((x1, y1, x2, y2, ox if out else 0, oy if out else 0))
    for ink, less in ((0, 0.0), (255, 1.5)):
        for x1, y1, x2, y2, ox, oy in walls:
            if not (ox or oy):
                (a, b), (c, e) = at(x1, y1), at(x2, y2)
                d.rectangle((a - fine + less, b - fine + less, c + fine - less, e + fine - less), fill=ink)
    hatch = _slanting(picture.shape[1], picture.shape[0], 6, 60)
    for less in (0.0, 2.0):
        for x1, y1, x2, y2, ox, oy in walls:
            if ox or oy:
                (a, b), (c, e) = at(x1, y1), at(x2, y2)
                box = (round(min(a, a + ox * thick) + less - fine), round(min(b, b + oy * thick) + less - fine),
                       round(max(c, c + ox * thick) - less + fine), round(max(e, e + oy * thick) - less + fine))
                if less:
                    picture[box[1]:box[3], box[0]:box[2]] = hatch[box[1]:box[3], box[0]:box[2]]
                else:
                    d.rectangle(box, fill=0)
    for p in parts:
        for door in p["doors"]:
            w, level = door["w"], door["side"] in "NS"
            along = min(max(door["at"], w / 2 + 0.3), (p["w"] if level else p["d"]) - w / 2 - 0.3)
            x = p["x"] + (along - w / 2 if level else p["w"] * (door["side"] == "E"))
            y = p["y"] + (p["d"] * (door["side"] == "S") if level else along - w / 2)
            (a, b), grow = at(x, y), thick + fine + 1
            d.rectangle((a, b - grow, a + w * scale, b + grow) if level else (a - grow, b, a + grow, b + w * scale), fill=255)
            for n in (0, 1):  # the ends of the wall
                q = n * w * scale
                d.line((a + q, b - fine, a + q, b + fine) if level else (a - fine, b + q, a + fine, b + q), fill=0, width=2)
            inward, r = {"S": -1, "N": 1, "E": -1, "W": 1}[door["side"]], w * scale
            d.line((a, b, a, b + inward * r) if level else (a, b, a + inward * r, b), fill=0, width=2)
            start = {("N"): 0, ("S"): 270, ("W"): 0, ("E"): 90}[door["side"]]
            d.arc((a - r, b - r, a + r, b + r), start, start + 90, fill=90)
    for p in parts:
        (x1, y1), (x2, y2) = at(p["x"], p["y"]), at(p["x"] + p["w"], p["y"] + p["d"])
        if p["kind"] in KINDS and p["w"] > 2:  # windows: a niche inside, the frame, the sill
            for oy, y in ((-1, y1), (1, y2)):
                for n in range(max(1, int(p["w"] // 3.4))):
                    x = x1 + (x2 - x1) * (n + 0.5) / max(1, int(p["w"] // 3.4))
                    if outer((x - margin) / scale, (y - margin) / scale + 0.3 * oy) and not any(q["side"] == ("N" if oy < 0 else "S") for q in p["doors"]):
                        half, low, high = 0.55 * scale, min(y - oy * fine, y + oy * (thick + fine)), max(y - oy * fine, y + oy * (thick + fine))
                        d.rectangle((x - half, low, x + half, high), fill=255, outline=0)
                        for k in (0.35, 0.5, 0.65):
                            d.line((x - half, low + k * (high - low), x + half, low + k * (high - low)), fill=0)
                        d.rectangle((x - half - 4, high - 3 if oy > 0 else low - 1, x + half + 4, high + 1 if oy > 0 else low + 3), fill=255, outline=0)
        if p["kind"] == "stairs":
            for n in range(1, 12):
                y = y1 + (y2 - y1) * n / 13
                d.line((x1 + fine, y, (x1 + x2) / 2, y), fill=0)
                if n > 3:
                    d.line(((x1 + x2) / 2, y, x2 - fine, y), fill=0)
            d.line(((x1 + x2) / 2, y1 + 0.6 * scale, (x1 + x2) / 2, y2 - 0.6 * scale), fill=0, width=2)
        elif p["kind"] == "washroom" or p["kind"] == "hostel_room":
            for n in range(int(p["w"] // 1.1)):
                a, b = x1 + fine + 3 + n * 1.05 * scale, y1 + fine + 2
                d.rectangle((a, b, a + 0.55 * scale, b + 0.45 * scale), outline=0)
                d.arc((a + 3, b + 2, a + 0.55 * scale - 3, b + 0.45 * scale - 2))
        elif p["kind"] in KINDS and p["w"] > 4:  # a cupboard along the wall, and a hearth
            a, b = x1 + fine + 2, y2 - fine - 0.6 * scale
            for n in range(3):
                d.rectangle((a + n * 0.9 * scale, b, a + (n + 1) * 0.9 * scale, b + 0.55 * scale), outline=0)
        if labels and (p["kind"] in KINDS or p["kind"] in SHAFTS):
            text = f"{p['code']}\n{p['name']}".strip().upper()
            d.text(((x1 + x2) / 2, (y1 + y2) / 2), text, min(0.42 * scale, (x2 - x1) / max(len(t) for t in text.split("\n")) * 1.5))
    right, low = at(width, depth)
    x = margin + (right - margin) * luck.uniform(0.25, 0.7)  # a porch with steps
    y, w = low + thick + fine, 2.2 * scale
    d.rectangle((x, y, x + w, y + 2.6 * scale), outline=0, width=2)
    d.rectangle((x + 4, y + 4, x + w - 4, y + 2.6 * scale - 4), outline=0)
    for n in range(5):
        d.line((x + 0.4 * scale, y + 1.2 * scale + n * 0.27 * scale, x + w - 0.4 * scale, y + 1.2 * scale + n * 0.27 * scale), fill=0)
    marks = sorted({margin - thick, right + thick, *(at(p["x"], 0)[0] for p in parts if p["y"] < 0.1 and luck.random() < 0.4)})
    for y in (margin - thick - 62, margin - thick - 36, low + thick + 100):  # chains of measures
        d.line((marks[0] - 12, y, marks[-1] + 12, y), fill=70)
        for n, x in enumerate(marks if y != margin - thick - 62 else (marks[0], marks[-1])):
            d.line((x, y - 7, x, y + (30 if y < margin else 7)), fill=70)
            d.line((x - 4, y + 4, x + 4, y - 4), fill=0, width=2)
            if n:
                d.text((x - 60, y - 9), f"{luck.randint(3, 40)}'-{luck.randint(0, 11)} 1/2\"", 11)
    d.line((margin - thick - 40, margin - thick, margin - thick - 40, low + thick), fill=70)
    for y in (margin - thick, (margin + low) / 2, low + thick):
        d.line((margin - thick - 52, y, margin - thick - 8, y), fill=70)
    d.text((margin + (right - margin) / 2, low + thick + 125), "FIRST FLOOR PLAN", 20)
    d.line((margin + (right - margin) / 2 - 100, low + thick + 140, margin + (right - margin) / 2 + 100, low + thick + 140), fill=0, width=3)
    for x in (margin + 40, right - 260):
        for n in range(5):
            d.rectangle((x + n * 40, low + thick + 152 + 4 * (n % 2), x + (n + 1) * 40, low + thick + 156 + 4 * (n % 2)), fill=0)
        d.rectangle((x, low + thick + 152, x + 200, low + thick + 160), outline=0)
    return picture


def on_a_sheet(picture: Grey, names: Tuple[str, ...] = ("PROJECT", "NEW ACADEMIC BLOCK", "DRAWN BY", "DATE", "SCALE 1:100", "SHEET 4 OF 9")) -> Grey:
    """As it comes from an office: a double frame around everything, with the title in boxes of its own at the right."""
    (h, w), side, edge = picture.shape, 210, 60
    width, height = w + side + 3 * edge, h + 2 * edge
    sheet = paper(width, height)
    paste(sheet, picture, edge + 20, edge)
    d = Pen(sheet)
    d.rectangle((14, 14, width - 15, height - 15), outline=0, width=2)
    d.rectangle((22, 22, width - 23, height - 23), outline=0, width=4)
    left, step = width - side - 23, (height - 46) / len(names)
    d.line((left, 22, left, height - 23), fill=0, width=3)
    for n, words in enumerate(names):
        y = 22 + n * step
        d.line((left, y, width - 23, y), fill=0, width=2)
        d.text((left + 12, y + 14), words, 17, middle=False)
    return sheet


def two_floors_on_one_sheet(layout: Dict[str, Any], apart: float = 1.4) -> Grey:
    """The upper floor above the ground floor in one frame, closer together than a corridor is wide, with a broken line between them."""
    def alone(floor: int) -> Grey:
        right, bottom = (max(p[at] + p[size] for p in layout["parts"] if p["floor"] == floor) for at, size in (("x", "w"), ("y", "d")))
        return draw(layout, floor, windows=True)[78:round(24 * bottom) + 102, 78:round(24 * right) + 102]  # without its title and its measures

    upper, ground = alone(2), alone(1)
    between = round(apart * 22)
    width, height, middle = max(upper.shape[1], ground.shape[1]) + 80, len(upper) + len(ground) + between + 60, 30 + len(upper)
    sheet = paper(width, height)
    paste(sheet, upper, 40, 30)
    paste(sheet, ground, 40, middle + between)
    d, y = Pen(sheet), middle + between // 2
    for x in range(6, width - 6, 16):
        d.line((x, y, x + 9, y), fill=0, width=3)
    d.rectangle((3, 3, width - 4, height - 4), outline=0, width=5)
    return sheet


def scanned(picture: Grey, degrees: float = 1.2, seed: int = 2) -> Grey:
    """Paper that lay a little crooked, grey and with dust."""
    luck = random.Random(seed)
    out = blurred(pictures.rotated(picture, degrees, larger=True, fill=250), 0.8)
    (h, w) = out.shape
    out = mixed(out, noise(w, h, 40, seed), 0.12)
    d = Pen(out)
    for _ in range(80):
        x, y = luck.randrange(w), luck.randrange(h)
        d.arc((x, y, x + 2, y + 2), fill=80, width=-1)
    return out


def photographed(picture: Grey, seed: int = 3, poor: bool = False) -> Grey:
    """The paper on a table, seen from the side, with a shadow. `poor`: more of everything, small and blurred."""
    luck = random.Random(seed)
    h, w = picture.shape
    lean = 0.10 if poor else 0.05
    corners = [(luck.uniform(0.01, lean) * w, luck.uniform(0.01, lean) * h), (luck.uniform(0.01, lean) * w, (1 - luck.uniform(0.01, lean)) * h),
               ((1 - luck.uniform(0.01, lean)) * w, (1 - luck.uniform(0.01, lean)) * h), ((1 - luck.uniform(0.01, lean)) * w, luck.uniform(0.01, lean) * h)]
    out = far(picture, corners, 84)
    across, down = np.linspace(0, 1, w), np.linspace(0, 1, h)[:, None]
    light = luck.choice((down, across, 1 - down))  # the shadow falls from one side
    out = (out * (light + (1 - light) * (0.45 if poor else 0.65))).astype(np.uint8)
    out = mixed(blurred(out, 1.6 if poor else 0.9), noise(w, h, 60, seed), 0.14 if poor else 0.07)
    return pictures.resized(out, int(w * 0.62), int(h * 0.62)) if poor else out


def truth(layout: Dict[str, Any], floor: int = 1) -> List[Dict[str, Any]]:
    return [p for p in layout["parts"] if p["floor"] == floor]


def overlap(a: Dict[str, float], b: Dict[str, float]) -> float:
    """Shared area divided by the area of both together."""
    w = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    d = min(a["y"] + a["d"], b["y"] + b["d"]) - max(a["y"], b["y"])
    both = max(0.0, w) * max(0.0, d)
    return both / (a["w"] * a["d"] + b["w"] * b["d"] - both) if both else 0.0


def _pairs(there: List[Dict[str, Any]], found: List[Dict[str, Any]], enough: float) -> List[Tuple[int, int]]:
    pairs, left = [], list(range(len(found)))
    for n, room in enumerate(there):
        best = max(left, key=lambda i: overlap(room, found[i]), default=None)
        if best is not None and overlap(room, found[best]) >= enough:
            pairs.append((n, best))
            left.remove(best)
    return pairs


def compared(there: List[Dict[str, Any]], found: List[Dict[str, Any]], enough: float = 0.6) -> Dict[str, Any]:
    """
    How many rooms were found where they are. A picture has no metres, so both are laid over each other first: by their outline, or, where something
    beside the building was taken for a room too, so that two of the rooms lie on each other. Whatever lets the most rooms agree counts.
    """
    def fitted(rects: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        x0, y0 = min(r["x"] for r in rects), min(r["y"] for r in rects)
        w, d = max(r["x"] + r["w"] for r in rects) - x0, max(r["y"] + r["d"] for r in rects) - y0
        return [{**r, "x": (r["x"] - x0) / w, "y": (r["y"] - y0) / d, "w": r["w"] / w, "d": r["d"] / d} for r in rects]

    if not found:
        return {"there": len(there), "found": 0, "right": 0, "pairs": []}
    best = _pairs(fitted(there), fitted(found), enough)
    if len(best) < 0.9 * len(there):
        def middle(r: Dict[str, Any]) -> Tuple[float, float]:
            return r["x"] + r["w"] / 2, r["y"] + r["d"] / 2

        large = sorted(there, key=lambda r: -r["w"] * r["d"])[:6]
        theirs = sorted(found, key=lambda r: -r["w"] * r["d"])[:16]
        for one, two in itertools.combinations(large, 2):
            (ax, ay), (bx, by) = middle(one), middle(two)
            for a, b in itertools.permutations(theirs, 2):
                (cx, cy), (ex, ey) = middle(a), middle(b)
                scale = math.hypot(ex - cx, ey - cy) / (math.hypot(bx - ax, by - ay) or 1)
                if not scale or abs((ex - cx) / scale - (bx - ax)) + abs((ey - cy) / scale - (by - ay)) > 0.06 * math.hypot(bx - ax, by - ay) or not 0.7 < a["w"] / scale / one["w"] < 1.4:
                    continue
                laid = [{**r, "x": (r["x"] - cx) / scale + ax, "y": (r["y"] - cy) / scale + ay, "w": r["w"] / scale, "d": r["d"] / scale} for r in found]
                best = max(best, _pairs(there, laid, enough), key=len)
    return {"there": len(there), "found": len(found), "right": len(best), "pairs": best}


def far_apart(a: float, b: float) -> float:
    return abs(math.log(a / b)) if a > 0 and b > 0 else math.inf


def two_page_pdf() -> bytes:
    """A real PDF of a drawing program: lines and words of two floors, at 1:100 on their true size."""
    pages = []
    for title, code in (("GROUND FLOOR PLAN  SCALE 1:100", 0), ("FIRST FLOOR PLAN  SCALE 1:100", 100)):
        point = 72 / 0.0254 / 100  # for a metre at 1:100
        lines, words = ["6 w"], ["BT /F1 14 Tf 60 40 Td (%s) Tj ET" % title]
        def wall(x1: float, y1: float, x2: float, y2: float) -> None:
            lines.append(f"{60 + x1 * point:.1f} {80 + y1 * point:.1f} m {60 + x2 * point:.1f} {80 + y2 * point:.1f} l S")
        for y in (0, 8, 10.5, 18.5):
            for x in range(0, 24, 8):
                if y in (0, 18.5):
                    wall(x, y, x + 8, y)
                else:  # with a door
                    wall(x, y, x + 1, y)
                    wall(x + 2, y, x + 8, y)
        for x in (0, 8, 16, 24):
            wall(x, 0, x, 8)
            wall(x, 10.5, x, 18.5)
        wall(0, 8, 0, 10.5)
        wall(24, 8, 24, 10.5)
        for n in range(6):
            x, y = 60 + (n % 3 * 8 + 2) * point, 80 + (4 if n < 3 else 14.5) * point
            words.append(f"BT /F1 10 Tf {x:.1f} {y:.1f} Td ({'Physics Lab' if n == 5 else 'Class room'} {code + n + 1:03d}) Tj ET")
        words.append(f"BT /F1 10 Tf {60 + 10 * point:.1f} {80 + 9 * point:.1f} Td (Corridor) Tj ET")
        # Many short lines, as a drawing has them, so that it is not taken for a scan.
        lines += ["0.5 w"] + [f"{60 + k * 14} 30 m {60 + k * 14} 34 l S" for k in range(45)]
        pages.append("\n".join(lines + words))
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [4 0 R 6 0 R] /Count 2 >>", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for n, content in enumerate(pages):
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 800 640] /Contents {5 + 2 * n} 0 R /Resources << /Font << /F1 3 0 R >> >> >>")
        objects.append(f"<< /Length {len(content)} >>\nstream\n{content}\nendstream")
    out, places = b"%PDF-1.4\n", []
    for n, one in enumerate(objects, 1):
        places.append(len(out))
        out += f"{n} 0 obj\n{one}\nendobj\n".encode()
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{p:010d} 00000 n \n".encode() for p in places)
    return out + f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF".encode()


def bare(rooms: int = 2, wall: int = 6, inner: int = 0, outer: int = 0, measures: int = 0) -> Grey:
    """
    A few rooms in a row and nothing else, 900 x 600. `inner`, `outer`: how wide the doors between them and to the outside are, in pixels. `measures`: so far
    outside of the walls there is a thin line with the length of the building.
    """
    sheet = np.full((600, 900), 255, np.uint8)
    left, top, right, low = 75, 75, 825, 525
    sides = [round(left + k * (right - left) / rooms) for k in range(rooms + 1)]

    def line(a: Tuple[int, int], b: Tuple[int, int], thick: int = wall) -> None:
        cv2.line(sheet, a, b, 0, thick)

    cv2.rectangle(sheet, (left, top), (right, low), 0, wall)
    for x in sides[1:-1]:
        line((x, top), (x, 300 - inner // 2)), line((x, 300 + inner // 2), (x, low))
    for a, b in zip(sides, sides[1:], strict=False) if outer else ():
        cv2.rectangle(sheet, ((a + b - outer) // 2, low - wall), ((a + b + outer) // 2, low + wall), 255, -1)
    if measures:
        for a, b in (((left, top - measures), (right, top - measures)), ((left, top - measures), (left, top)), ((right, top - measures), (right, top))):
            line(a, b, 1)
    return sheet


def one_page_pdf(lines: str = "", picture: Any = None) -> bytes:
    """A page of 900 x 600 with these lines, or with nothing but a picture, as a scanner makes it."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 900 600] /Contents 4 0 R /Resources << " + (b"/XObject << /I 5 0 R >> " if picture is not None else b"") + b">> >>"]
    content = b"q 900 0 0 600 0 0 cm /I Do Q" if picture is not None else lines.encode()
    objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content))
    if picture is not None:
        data = bytes(cv2.imencode(".jpg", picture)[1])
        objects.append(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n%s\nendstream" % (*picture.shape[::-1], len(data), data))
    out, places = b"%PDF-1.4\n", []
    for n, one in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, one)
    table = b"".join(b"%010d 00000 n \n" % p for p in places)
    return out + b"xref\n0 %d\n0000000000 65535 f \n%strailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(places) + 1, table, len(places) + 1, len(out))


def bare_dxf() -> bytes:
    """The same two rooms from a drawing program: one line around both, and one between them. 10 x 6 metres."""
    import io

    import ezdxf
    document = ezdxf.new()
    document.header["$INSUNITS"] = 6
    space = document.modelspace()
    space.add_lwpolyline([(0, 0), (10, 0), (10, 6), (0, 6)], close=True)
    space.add_line((5, 0), (5, 6))
    out = io.StringIO()
    document.write(out)
    return out.getvalue().encode()
