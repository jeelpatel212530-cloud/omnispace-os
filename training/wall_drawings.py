"""
Floor plans that never existed, drawn in the many ways of real ones, with the answer for each pixel: outside, room, wall, door, window, stairs
or the open border between two rooms, and what stands there.
backend/wall_model.py learns from them (training/train_walls.py). Nothing here comes from anybody's drawing: the layouts are thrown with dice.

    python -m training.wall_drawings 12 sheet.png       a look at twelve of them
"""

from __future__ import annotations

import math
import random
import sys
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

import cv2
import numpy as np

OUTSIDE, ROOM, WALL, DOOR, WINDOW, STAIRS, BORDER = range(7)  # BORDER: one room ends and the next begins, and nothing is drawn there
KINDS = 7
NOTHING, BATH, KITCHEN, BED, SEATS, TABLE, DESKS, CUPBOARD = range(8)  # what stands in a room tells what it is for
THINGS = 8
Ink = int
CELL = 0.1  # metres: all layouts stand on this grid
NAMES = """BEDROOM;BED ROOM;MASTER BEDROOM;LIVING ROOM;DRAWING;HALL;KITCHEN;DINING;TOILET;WC;BATH;BATHROOM;STORE;STUDY;OFFICE;LOBBY;PASSAGE;FOYER;ENTRANCE;PUJA;UTILITY;WASH;BALCONY;TERRACE;PORCH;VERANDAH;
GARAGE;CAR PORCH;CLASSROOM;LAB;LABORATORY;LIBRARY;STAFF ROOM;SEMINAR HALL;RECEPTION;WAITING;PANTRY;DRESS;CLOSET;SAUNA;MH;OH;K;KH;ET;VH;PH;KHH;S;TK;VAR;H;AULA;PARV.;Zimmer;Küche;Bad;Flur;Wohnen;Schlafen;
Chambre;Cuisine;Salon;SDB;Bedroom 1;Bedroom 2;Living;Kitchen;Bath;Hall;Room;Office 12;R 101;A-204;203;115""".replace("\n", "").split(";")
FONTS = (cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_PLAIN, cv2.FONT_HERSHEY_DUPLEX, cv2.FONT_HERSHEY_COMPLEX, cv2.FONT_HERSHEY_TRIPLEX, cv2.FONT_HERSHEY_COMPLEX_SMALL, cv2.FONT_HERSHEY_SCRIPT_SIMPLEX)


class Edge(NamedTuple):
    """A straight piece of wall between two rooms, or between a room and the outside (0). On the grid: along x at height `at`, or upright."""
    level: bool
    at: int
    start: int
    end: int
    one: int  # above, or left
    two: int  # below, or right


class Hole(NamedTuple):
    level: bool
    at: float  # pixels
    start: float
    end: float
    kind: int
    edge: Edge


# ---- layouts -------------------------------------------------------------------------------------------------------------------
def _split(luck: random.Random, box: Tuple[int, int, int, int], small: float, large: float) -> List[Tuple[int, int, int, int]]:
    x, y, w, d = box
    wanted = math.exp(luck.uniform(math.log(small), math.log(large)))
    least = luck.choice((9, 11, 14, 18))
    if w * d * CELL * CELL < wanted or max(w, d) < 2 * least:
        return [box]
    level = w > d if luck.random() < 0.88 else w < d
    long = w if level else d
    if long < 2 * least:
        return [box]
    cut = round(min(long - least, max(least, long * luck.uniform(0.25, 0.75))))
    halves = ((x, y, cut, d), (x + cut, y, w - cut, d)) if level else ((x, y, w, cut), (x, y + cut, w, d - cut))
    return [b for half in halves for b in _split(luck, half, small, large)]


def layout(luck: random.Random) -> Tuple[np.ndarray, List[bool]]:
    """(which room is where on the grid, 0 outside; for each room whether it is a balcony or the like)"""
    large = luck.random() < 0.3
    w, d = (round(luck.uniform(14, 45) / CELL), round(luck.uniform(10, 26) / CELL)) if large else (round(luck.uniform(5, 17) / CELL), round(luck.uniform(5, 15) / CELL))
    small, most = (6, 70) if large else (1.6, 26)
    boxes: List[Tuple[int, int, int, int]] = []
    if luck.random() < (0.75 if large else 0.3):  # rooms along a corridor
        wide = round(luck.uniform(1.0, 2.6 if large else 1.5) / CELL)
        at = round(d * luck.uniform(0.3, 0.6))
        boxes += [(0, at, w, wide)]
        for part in ((0, 0, w, at), (0, at + wide, w, d - at - wide)):
            if luck.random() < 0.5 and part[3] > 25:  # a row of rooms of nearly the same size
                each = round(luck.uniform(2.4, 8) / CELL)
                count = max(1, w // each)
                edges = [round(w * k / count) for k in range(count + 1)]
                for a, b in zip(edges, edges[1:]):
                    boxes += [(a, part[1], b - a, part[3])] if luck.random() < 0.85 or b - a < 24 else _split(luck, (a, part[1], b - a, part[3]), 2, 12)
            else:
                boxes += _split(luck, part, small, most)
    else:
        boxes = _split(luck, (0, 0, w, d), small, most)
    pad = 60
    grid = np.zeros((d + 2 * pad, w + 2 * pad), np.int32)
    for n, (x, y, bw, bd) in enumerate(boxes, 1):
        grid[pad + y:pad + y + bd, pad + x:pad + x + bw] = n
    if len(boxes) > 4:
        for _ in range(luck.choice((0, 0, 1, 1, 2, 3))):  # not every house is a rectangle
            edge = [n for n, (x, y, bw, bd) in enumerate(boxes, 1) if (x == 0 or y == 0 or x + bw == w or y + bd == d) and bw * bd < 0.25 * w * d]
            if edge and len(np.unique(grid)) > 4:
                grid[grid == luck.choice(edge)] = 0
        for _ in range(luck.choice((0, 0, 1, 2, 3))):  # rooms with a corner
            pairs = [e for e in edges_of(grid) if e.one and e.two and e.end - e.start > 9 and ((grid == e.two).sum() * CELL * CELL < 5 or luck.random() < 0.3)]
            if pairs and len(np.unique(grid)) > 4:
                e = luck.choice(pairs)
                grid[grid == e.two] = e.one
    parts = cv2.connectedComponents((grid > 0).astype(np.uint8), connectivity=4)[1]  # what came apart goes
    grid[parts != np.bincount(parts[parts > 0]).argmax()] = 0
    outdoor: List[int] = []
    for _ in range(luck.choice((0, 0, 1, 1, 2, 3))):  # balconies, terraces, porches
        outer = [e for e in edges_of(grid) if (not e.one or not e.two) and (e.one + e.two) not in outdoor and e.end - e.start > 14]
        if not outer:
            break
        e = luck.choice(outer)
        long = e.end - e.start
        a = e.start + (0 if luck.random() < 0.6 else luck.randint(0, long // 3))
        b = e.end - (0 if luck.random() < 0.6 else luck.randint(0, long // 3))
        deep = luck.randint(10, 32) if luck.random() < 0.75 else luck.randint(30, 55)  # or a place for the car
        ys, xs = (slice(e.at - deep, e.at) if not e.one else slice(e.at, e.at + deep), slice(a, b)) if e.level else (slice(a, b), slice(e.at - deep, e.at) if not e.one else slice(e.at, e.at + deep))
        if not grid[ys, xs].any():
            outdoor.append(int(grid.max()) + 1)
            grid[ys, xs] = outdoor[-1]
    new = np.zeros_like(grid)
    left = [n for n in np.unique(grid) if n]
    for k, n in enumerate(left, 1):
        new[grid == n] = k
    return new, [n in outdoor for n in left]


def edges_of(grid: np.ndarray) -> List[Edge]:
    found = []
    for level, g in ((True, grid), (False, grid.T)):
        for at in range(1, g.shape[0]):
            a, b = g[at - 1], g[at]
            if not (a != b).any():
                continue
            pair = a.astype(np.int64) * 4096 + b
            cuts = np.flatnonzero(np.diff(pair)) + 1
            for start, end in zip(np.r_[0, cuts], np.r_[cuts, len(pair)]):
                if a[start] != b[start]:
                    found.append(Edge(level, at, int(start), int(end), int(a[start]), int(b[start])))
    return found


# ---- the pen ---------------------------------------------------------------------------------------------------------------------
class Sheet:
    def __init__(self, high: int, wide: int, px: float, luck: random.Random) -> None:
        self.ink = np.full((high, wide), 255, np.uint8)
        self.steps = np.zeros((high, wide), np.uint8)  # where stairs are
        self.things = np.zeros((high, wide), np.uint8)
        self.px, self.luck = px, luck  # pixels for a metre
        self.thin = max(1, round(px * luck.uniform(0.012, 0.03)))
        self.shade = luck.choice((0, 0, 0, 30, 60, 90))

    def mark(self, thing: int, x: float, y: float, w: float, d: float) -> None:
        cv2.rectangle(self.things, (round(x), round(y)), (round(x + w), round(y + d)), thing, -1)

    def line(self, a: Tuple[float, float], b: Tuple[float, float], ink: Optional[int] = None, wide: Optional[int] = None) -> None:
        cv2.line(self.ink, (round(a[0]), round(a[1])), (round(b[0]), round(b[1])), self.shade if ink is None else ink, wide or self.thin, cv2.LINE_AA)

    def dashed(self, a: Tuple[float, float], b: Tuple[float, float], dash: float, gap: float, ink: Optional[int] = None, dots: bool = False, wide: Optional[int] = None) -> None:
        long = math.dist(a, b)
        t, n = 0.0, 0
        while t < long and long > 0:
            step = dash if not dots or n % 2 == 0 else max(1.0, dash * 0.12)
            u = min(long, t + step)
            self.line((a[0] + (b[0] - a[0]) * t / long, a[1] + (b[1] - a[1]) * t / long), (a[0] + (b[0] - a[0]) * u / long, a[1] + (b[1] - a[1]) * u / long), ink, wide)
            t, n = u + gap, n + 1

    def box(self, x: float, y: float, w: float, d: float, ink: Optional[int] = None, fill: Optional[int] = None, wide: Optional[int] = None) -> None:
        a, b = (round(x), round(y)), (round(x + w), round(y + d))
        if fill is not None:
            cv2.rectangle(self.ink, a, b, fill, -1)
        cv2.rectangle(self.ink, a, b, self.shade if ink is None else ink, wide or self.thin, cv2.LINE_AA)

    def oval(self, x: float, y: float, rx: float, ry: float, start: float = 0, end: float = 360, fill: Optional[int] = None, ink: Optional[int] = None) -> None:
        at, r = (round(x), round(y)), (max(1, round(rx)), max(1, round(ry)))
        if fill is not None:
            cv2.ellipse(self.ink, at, r, 0, start, end, fill, -1)
        cv2.ellipse(self.ink, at, r, 0, start, end, self.shade if ink is None else ink, self.thin, cv2.LINE_AA)

    def words(self, text: str, x: float, y: float, high: float, turn: int = 0, ink: Optional[int] = None, ground: bool = False, font: int = 0, bold: bool = False) -> None:
        """Around the middle x, y. `high`: pixels of a capital letter."""
        size = high / max(1, cv2.getTextSize("H", font, 1, 1)[0][1])
        wide = max(1, round(high * (0.2 if bold else 0.11)))
        (w, h), low = cv2.getTextSize(text.encode("ascii", "replace").decode(), font, size, wide)
        part = np.full((h + low + 4, w + 4), 255, np.uint8)
        cv2.putText(part, text.encode("ascii", "replace").decode(), (2, h + 2), font, size, self.shade if ink is None else ink, wide, cv2.LINE_AA)
        part = np.rot90(part, turn)
        h, w = part.shape
        x0, y0 = round(x - w / 2), round(y - h / 2)
        a, b, c, d = max(0, -x0), max(0, -y0), min(w, self.ink.shape[1] - x0), min(h, self.ink.shape[0] - y0)
        if a < c and b < d:
            own = self.ink[y0 + b:y0 + d, x0 + a:x0 + c]
            own[:] = part[b:d, a:c] if ground else np.minimum(own, part[b:d, a:c])


# ---- what stands in rooms --------------------------------------------------------------------------------------------------------------
def _bed(s: Sheet, x: float, y: float, w: float, d: float) -> None:
    luck, m = s.luck, s.px
    bw, bd = (luck.choice((0.9, 1.4, 1.6, 1.8)) * m, 2.0 * m)
    if min(w, d) < bw + 0.3 * m or max(w, d) < bd:
        return
    turned = luck.random() < 0.5
    if turned:
        bw, bd = bd, bw
    if bw > w or bd > d:
        return
    bx, by = luck.choice((x, x + w - bw, x + (w - bw) / 2)), luck.choice((y, y + d - bd))
    s.box(bx, by, bw, bd, fill=luck.choice((None, 255, 235)))
    s.mark(BED, bx, by, bw, bd)
    n = 1 if min(bw, bd) < 1.2 * m else 2
    for k in range(n):  # pillows
        if turned:
            s.box(bx + 0.08 * m, by + bd * (k + 0.12) / n, 0.4 * m, bd * 0.76 / n)
        else:
            s.box(bx + bw * (k + 0.12) / n, by + 0.08 * m, bw * 0.76 / n, 0.4 * m)
    if luck.random() < 0.6:
        s.line((bx + 0.6 * m, by), (bx + 0.6 * m, by + bd)) if turned else s.line((bx, by + 0.6 * m), (bx + bw, by + 0.6 * m))
    if luck.random() < 0.3:
        s.line((bx, by), (bx + bw, by + bd))


def _table(s: Sheet, x: float, y: float, w: float, d: float) -> None:
    luck, m = s.luck, s.px
    tw, td = luck.uniform(0.7, 2.0) * m, luck.uniform(0.7, 1.1) * m
    if tw + 1.2 * m > w or td + 1.2 * m > d:
        return
    cx, cy = luck.uniform(x + tw / 2 + 0.5 * m, x + w - tw / 2 - 0.5 * m), luck.uniform(y + td / 2 + 0.5 * m, y + d - td / 2 - 0.5 * m)
    s.mark(TABLE, cx - tw / 2 - 0.1 * m, cy - td / 2 - 0.4 * m, tw + 0.2 * m, td + 0.8 * m)
    if luck.random() < 0.3:
        s.oval(cx, cy, td / 2, td / 2)
    else:
        s.box(cx - tw / 2, cy - td / 2, tw, td)
    n = max(1, int(tw / (0.6 * m)))
    for k in range(n):
        for side in (-1, 1):
            s.box(cx - tw / 2 + tw * (k + 0.5) / n - 0.2 * m, cy + side * (td / 2 + 0.25 * m) - 0.2 * m, 0.4 * m, 0.4 * m, fill=luck.choice((None, 255)))


def _sofa(s: Sheet, x: float, y: float, w: float, d: float) -> None:
    luck, m = s.luck, s.px
    long = luck.uniform(1.4, 2.6) * m
    if long + 0.4 * m > w or 1.4 * m > d:
        return
    a, b = luck.uniform(x, x + w - long), luck.choice((y + 0.05 * m, y + d - 0.9 * m))
    s.box(a, b, long, 0.85 * m)
    s.mark(SEATS, a, b, long, 0.85 * m)
    s.box(a + 0.15 * m, b + 0.2 * m, long - 0.3 * m, 0.6 * m)
    for k in range(1, 3):
        s.line((a + long * k / 3, b + 0.2 * m), (a + long * k / 3, b + 0.8 * m))


def _cupboards(s: Sheet, x: float, y: float, w: float, d: float) -> None:
    """A row of boxes along a wall: as thin lines they look like small rooms."""
    luck, m = s.luck, s.px
    deep = luck.uniform(0.5, 0.65) * m
    upright = luck.random() < 0.5
    long = (d if upright else w)
    if min(w, d) < 1.3 * m or long < 0.8 * m:
        return
    count = luck.randint(1, max(1, int(long / (0.6 * m))))
    far = luck.random() < 0.5
    start = luck.choice((0.0, long - count * 0.6 * m))
    dashed = luck.random() < 0.25
    look = luck.choice(("", "", "x", "/", "N"))
    s.mark(CUPBOARD, *(((x + w - deep if far else x), y + start, deep, count * 0.6 * m) if upright else (x + start, (y + d - deep if far else y), count * 0.6 * m, deep)))
    for k in range(count):
        t = start + k * 0.6 * m
        bx, by, bw, bd = ((x + w - deep if far else x), y + t, deep, 0.6 * m) if upright else (x + t, (y + d - deep if far else y), 0.6 * m, deep)
        if dashed:
            for a, b in (((bx, by), (bx + bw, by)), ((bx + bw, by), (bx + bw, by + bd)), ((bx, by + bd), (bx + bw, by + bd)), ((bx, by), (bx, by + bd))):
                s.dashed(a, b, 0.1 * m, 0.07 * m)
        else:
            s.box(bx, by, bw, bd)
        if look:
            s.line((bx, by), (bx + bw, by + bd))
        if look == "x":
            s.line((bx + bw, by), (bx, by + bd))
        if look == "N":
            s.line((bx + bw * 0.3, by), (bx + bw * 0.3, by + bd))


def _kitchen(s: Sheet, x: float, y: float, w: float, d: float) -> None:
    luck, m = s.luck, s.px
    _cupboards(s, x, y, w, d)
    if w < 1.8 * m or d < 1.5 * m:
        return
    deep, by = 0.6 * m, luck.choice((y, y + d - 0.6 * m))
    s.box(x, by, w, deep)
    s.mark(KITCHEN, x, by, w, deep)
    hob = luck.uniform(x, x + w - 1.3 * m)
    for a in (0.15, 0.45):
        for b in (0.15, 0.45):
            s.oval(hob + a * m, by + b * m, 0.1 * m, 0.1 * m)
    s.box(hob + 0.7 * m, by + 0.1 * m, 0.5 * m, 0.4 * m)
    s.oval(hob + 0.95 * m, by + 0.3 * m, 0.05 * m, 0.05 * m)
    for k in range(1, int(w / (0.6 * m))):
        if luck.random() < 0.5:
            s.line((x + k * 0.6 * m, by), (x + k * 0.6 * m, by + deep))


def _bath(s: Sheet, x: float, y: float, w: float, d: float) -> None:
    luck, m = s.luck, s.px
    if min(w, d) < 0.8 * m:
        return
    a = luck.uniform(x + 0.05 * m, x + w - 0.5 * m)
    top = luck.random() < 0.5
    s.box(a, y if top else y + d - 0.2 * m, 0.4 * m, 0.2 * m)
    s.mark(BATH, a, y if top else y + d - 0.68 * m, 0.4 * m, 0.68 * m)
    s.oval(a + 0.2 * m, y + 0.42 * m if top else y + d - 0.42 * m, 0.18 * m, 0.25 * m)
    b = luck.uniform(y, y + d - 0.5 * m)
    left = luck.random() < 0.5
    s.box(x if left else x + w - 0.4 * m, b, 0.4 * m, 0.5 * m)
    s.mark(BATH, x if left else x + w - 0.4 * m, b, 0.4 * m, 0.5 * m)
    s.oval(x + 0.2 * m if left else x + w - 0.2 * m, b + 0.25 * m, 0.14 * m, 0.17 * m)
    if w > 1.5 * m and d > 1.5 * m:
        sx, sy = luck.choice((x, x + w - 0.9 * m)), luck.choice((y, y + d - 0.9 * m))
        how = luck.random()
        if how < 0.6:
            s.mark(BATH, sx, sy, 0.9 * m, 0.9 * m)
        if how < 0.4:
            s.box(sx, sy, 0.9 * m, 0.9 * m)
            s.line((sx, sy), (sx + 0.9 * m, sy + 0.9 * m))
            s.line((sx + 0.9 * m, sy), (sx, sy + 0.9 * m))
        elif how < 0.6:
            for p, q in (((sx, sy), (sx + 0.9 * m, sy)), ((sx, sy + 0.9 * m), (sx + 0.9 * m, sy + 0.9 * m)), ((sx, sy), (sx, sy + 0.9 * m)), ((sx + 0.9 * m, sy), (sx + 0.9 * m, sy + 0.9 * m))):
                s.dashed(p, q, 0.1 * m, 0.06 * m)
        elif min(w, d) > 1.6 * m:
            s.box(x, y, 1.6 * m, 0.7 * m)
            s.mark(BATH, x, y, 1.6 * m, 0.7 * m)
            s.oval(x + 0.8 * m, y + 0.35 * m, 0.7 * m, 0.27 * m)


def _stairs(s: Sheet, x: float, y: float, w: float, d: float) -> None:
    luck, m = s.luck, s.px
    step = luck.uniform(0.24, 0.3) * m
    upright = d > w
    long, wide = (d, w) if upright else (w, d)
    half = wide > 1.9 * m
    count = int(min(long * luck.uniform(0.6, 1), 5 * m) / step)
    if count < 4:
        return
    if min(w, d) > 2.6 * m:  # in a large room they stand at one wall
        wide = luck.uniform(0.9, 2.4) * m
        half = wide > 1.9 * m
        x, y = (x + luck.choice((0.0, w - wide)), y) if upright else (x, y + luck.choice((0.0, d - wide)))
    cv2.rectangle(s.steps, (round(x), round(y)), (round(x + (wide if upright else count * step)), round(y + (count * step if upright else wide))), 1, -1)
    if luck.random() < 0.6:
        s.line((x, y + count * step), (x + wide, y + count * step)) if upright else s.line((x + count * step, y), (x + count * step, y + wide))
        s.line((x + wide, y), (x + wide, y + count * step)) if upright else s.line((x, y + wide), (x + count * step, y + wide))

    def line(t: float, a: float, b: float) -> None:
        s.line((x + a, y + t), (x + b, y + t)) if upright else s.line((x + t, y + a), (x + t, y + b))

    for k in range(count + 1):
        line(k * step, 0, wide * (0.48 if half else 1))
        if half:
            line(k * step, wide * 0.52, wide)
    for a in (wide * 0.48, wide * 0.52) if half else ():
        s.line((x + a, y), (x + a, y + count * step)) if upright else s.line((x, y + a), (x + count * step, y + a))
    mid = wide * (0.25 if half else 0.5)
    a, b = ((x + mid, y + 0.1 * m), (x + mid, y + count * step)) if upright else ((x + 0.1 * m, y + mid), (x + count * step, y + mid))
    s.line(a, b)
    s.oval(a[0], a[1], 0.06 * m, 0.06 * m)
    if luck.random() < 0.5:  # the cut
        t = count * step * luck.uniform(0.4, 0.8)
        s.line((x, y + t), (x + wide, y + t - 0.4 * m)) if upright else s.line((x + t, y), (x + t - 0.4 * m, y + wide))


def _benches(s: Sheet, x: float, y: float, w: float, d: float) -> None:
    """The boards of a sauna, or a bath mat: close lines that are no stairs."""
    luck, m = s.luck, s.px
    deep = min(d, luck.uniform(0.5, 1.2) * m)
    for top in (y,) if luck.random() < 0.6 else (y, y + d - deep):
        for t in np.arange(0, deep + 1, luck.uniform(0.06, 0.13) * m):
            s.line((x, top + t), (x + w, top + t))
    if luck.random() < 0.6:
        s.box(x + w - 0.5 * m, y + d - 0.5 * m, 0.4 * m, 0.4 * m)
        s.line((x + w - 0.5 * m, y + d - 0.5 * m), (x + w - 0.1 * m, y + d - 0.1 * m))


def _desks(s: Sheet, x: float, y: float, w: float, d: float) -> None:
    luck, m = s.luck, s.px
    dw, dd, gap = luck.choice((0.6, 1.2, 1.8, 2.4)) * m, 0.45 * m, luck.uniform(0.35, 0.7) * m
    for a in np.arange(x + 0.5 * m, x + w - dw - 0.3 * m, dw + luck.choice((0.0, 0.5, 0.8)) * m):
        for b in np.arange(y + 0.9 * m, y + d - dd - 0.3 * m, dd + gap):
            s.box(a, b, dw, dd)
            s.mark(DESKS, a, b, dw, dd + (0.35 * m if gap > 0.5 * m else 0))
            if gap > 0.5 * m:
                s.box(a + dw * 0.3, b + dd + 0.05 * m, 0.35 * m, 0.3 * m)


def _hatch(s: Sheet, where: np.ndarray, how: str, step: float, ink: int, at: Tuple[int, int] = (0, 0)) -> None:
    """Lines or tiles over all pixels of `where`, a part of the sheet that begins at `at` (y, x)."""
    ys, xs = np.nonzero(where.any(1))[0], np.nonzero(where.any(0))[0]
    if not len(ys):
        return
    y0, y1, x0, x1 = ys[0], ys[-1] + 1, xs[0], xs[-1] + 1
    part = np.full((y1 - y0, x1 - x0), 255, np.uint8)
    h, w = part.shape
    step = max(3.0, step)
    if how in ("tiles", "planks", "planks upright"):
        for y in np.arange(step / 2, h, step) if how != "planks upright" else ():
            cv2.line(part, (0, round(y)), (w, round(y)), ink, 1)
        for x in np.arange(step / 2, w, step) if how != "planks" else ():
            cv2.line(part, (round(x), 0), (round(x), h), ink, 1)
    elif how == "zigzag":
        for y in np.arange(0, h + step, step):
            for x in np.arange(0, w + step, step):
                cv2.line(part, (round(x), round(y)), (round(x + step / 2), round(y + step)), ink, 1, cv2.LINE_AA)
                cv2.line(part, (round(x + step / 2), round(y + step)), (round(x + step), round(y)), ink, 1, cv2.LINE_AA)
    elif how == "circles":
        for row, y in enumerate(np.arange(step / 2, h + step, step)):
            for x in np.arange(step * (0.5 + row % 2 / 2), w + step, step * 1.3):
                cv2.circle(part, (round(x), round(y)), max(1, round(step * 0.3)), ink, 1, cv2.LINE_AA)
    elif how == "dots":
        spots = np.random.default_rng(s.luck.randrange(2**31))
        count = int(h * w / (step * step))
        part[spots.integers(0, h, count), spots.integers(0, w, count)] = ink
    else:
        for t in np.arange(-h, w + h, step * 1.4):
            if how in ("/", "x"):
                cv2.line(part, (round(t), h), (round(t + h), 0), ink, 1, cv2.LINE_AA)
            if how in ("\\", "x"):
                cv2.line(part, (round(t), 0), (round(t + h), h), ink, 1, cv2.LINE_AA)
    own = s.ink[at[0] + y0:at[0] + y1, at[1] + x0:at[1] + x1]
    here = where[y0:y1, x0:x1]
    own[here] = np.minimum(own, part)[here]


# ---- the drawing -----------------------------------------------------------------------------------------------------------------------------
def _holes(luck: random.Random, edges: List[Edge], outdoor: List[bool], px: float) -> List[Hole]:
    """Doors so that each room can be reached, and windows in the outer walls."""
    k = CELL * px
    found: List[Hole] = []
    used: Dict[Edge, List[Tuple[float, float]]] = {}

    def put(e: Edge, long: float, kind: int, where: Optional[float] = None) -> bool:
        """`long` in metres"""
        room = (e.end - e.start) * CELL - 0.3
        if room < min(long, 0.6):
            return False
        long = min(long, room)
        for _ in range(6):
            a = e.start * CELL + 0.15 + (luck.choice((0.05, luck.random(), luck.random(), 0.95)) if where is None else where) * (room - long)
            if all(a + long + 0.1 < c or a > b + 0.1 for c, b in used.get(e, [])):
                used.setdefault(e, []).append((a, a + long))
                found.append(Hole(e.level, e.at * k, a * px, (a + long) * px, kind, e))
                return True
        return False

    inner = [e for e in edges if e.one and e.two]
    luck.shuffle(inner)
    group = list(range(len(outdoor) + 1))

    def top(n: int) -> int:
        while group[n] != n:
            n = group[n]
        return n

    for e in inner:
        joins = top(e.one) != top(e.two)
        if (joins or luck.random() < 0.12) and put(e, luck.choice((0.7, 0.8, 0.9, 0.9, 1.0, 1.2, 1.5, luck.uniform(1, 3.5))), DOOR):
            group[top(e.one)] = top(e.two)
    outer = [e for e in edges if not (e.one and e.two) and not outdoor[e.one + e.two - 1]]
    for e in luck.sample(outer, min(len(outer), luck.choice((1, 1, 2, 3)))):
        put(e, luck.choice((0.9, 1.0, 1.2, 1.8)), DOOR)
    chance = luck.choice((0.35, 0.6, 0.85))
    for e in outer + [e for e in inner if outdoor[e.one - 1] != outdoor[e.two - 1]]:
        for _ in range(max(1, round((e.end - e.start) * CELL / 4.5))):
            if luck.random() < chance:
                put(e, luck.choice((0.6, 0.9, 1.2, 1.5, 1.8, 2.4, luck.uniform(1, 5))), WINDOW, 0.5 if luck.random() < 0.3 else None)
    return found


def drawing(seed: int, finish: bool = True) -> Tuple[np.ndarray, np.ndarray]:
    """(the picture, grey, 255 is paper; for each pixel OUTSIDE, ROOM, WALL, DOOR or WINDOW)"""
    luck = random.Random(f"wall drawings {seed}")
    grid, outdoor = layout(luck)
    side = luck.randint(1000, 1700)
    share = luck.uniform(0.5, 0.97)
    used = np.argwhere(grid > 0)
    (y0, x0), (y1, x1) = used.min(0), used.max(0) + 1
    grid = grid[max(0, y0 - 1):y1 + 1, max(0, x0 - 1):x1 + 1]
    px = share * side / (max(grid.shape) * CELL)
    k = CELL * px
    high, wide = round(grid.shape[0] * k), round(grid.shape[1] * k)
    margin = [round(luck.uniform(0.02, 1) * (1 - share) * side) + 6 for _ in range(4)]
    s = Sheet(high + margin[0] + margin[1], wide + margin[2] + margin[3], px, luck)
    place = np.zeros(s.ink.shape, np.int32)
    place[margin[0]:margin[0] + high, margin[2]:margin[2] + wide] = cv2.resize(grid.astype(np.int16), (wide, high), interpolation=cv2.INTER_NEAREST)
    ox, oy = margin[2], margin[0]
    spans = []
    for n in range(1, len(outdoor) + 1):
        rows, cols = np.nonzero((grid == n).any(1))[0], np.nonzero((grid == n).any(0))[0]
        spans.append((slice(max(0, int(rows[0] * k) + oy - 2), int((rows[-1] + 1) * k) + oy + 3), slice(max(0, int(cols[0] * k) + ox - 2), int((cols[-1] + 1) * k) + ox + 3)) if len(rows) else (slice(0, 1), slice(0, 1)))
    edges = edges_of(grid)
    holes = _holes(luck, edges, outdoor, px) if luck.random() > 0.06 else []  # a sketch often shows no doors

    # How thick, and in what way
    outer_wall = max(2.0, luck.choice((0.1, 0.2, 0.23, 0.3, 0.3, 0.4)) * px)
    inner_wall = max(2.0, min(outer_wall, luck.choice((0.08, 0.1, 0.12, 0.12, 0.15, 0.2)) * px))
    way = luck.choices(("solid", "grey", "hollow", "hatched", "mixed", "line"), (34, 14, 15, 17, 12, 8))[0]
    if way == "line":
        outer_wall = inner_wall = max(1.0, luck.choice((0.03, 0.04, 0.06)) * px)
    rail = luck.choice((1.0, 0.05 * px, 0.1 * px))

    def half(e: Edge) -> float:
        a, b = e.one and outdoor[e.one - 1], e.two and outdoor[e.two - 1]
        if (a and not e.two) or (b and not e.one) or (a and b):
            return max(0.5, rail / 2)
        return (inner_wall if e.one and e.two and not a and not b else outer_wall) / 2

    kinds = [_kind(luck, int((grid == n).sum()) * CELL * CELL, outdoor[n - 1]) for n in range(1, len(outdoor) + 1)]
    free = _borders(luck, edges, outdoor, kinds, [int((grid == n).sum()) * CELL * CELL for n in range(1, len(outdoor) + 1)]) if luck.random() < 0.65 else {}
    _rooms(s, place, spans, kinds, outdoor, max(outer_wall, inner_wall) / 2)

    thick, rails = np.zeros(s.ink.shape, np.uint8), np.zeros(s.ink.shape, np.uint8)
    inner_only = np.zeros(s.ink.shape, np.uint8)
    open_ends = _open_ends(luck, edges, spans, k) if luck.random() < 0.2 else []
    holes = [h for h in holes if h.edge not in open_ends and h.edge not in free]
    borders = np.zeros(s.ink.shape, np.uint8)
    for e in edges:
        if e in open_ends:
            continue
        h = half(e)
        a, b, c = e.start * k, e.end * k, e.at * k
        if e in free:  # at most a stump of wall at each end, and the line from one to the other is only thought
            (p, q), seen = free[e], max(h, 0.13 * px)
            p, q = a + p * px, b - q * px
            one, two = ((p + ox, c + oy), (q + ox, c + oy)) if e.level else ((c + ox, p + oy), (c + ox, q + oy))
            cv2.rectangle(borders, (round(one[0] - seen * (not e.level)), round(one[1] - seen * e.level)), (round(two[0] + seen * (not e.level)), round(two[1] + seen * e.level)), 1, -1)
            how = luck.random()
            if how < 0.22:  # the beam above, or where one floor ends
                s.dashed(one, two, luck.uniform(0.08, 0.3) * px, luck.uniform(0.05, 0.15) * px) if how < 0.17 else s.line(one, two, wide=1)
            for u, v in ((a, p), (q, b)):
                if v - u > 1:
                    box = (u - h, c - h, v, c + h) if e.level else (c - h, u - h, c + h, v)
                    spot = [round(v) for v in (box[0] + ox, box[1] + oy, box[2] + ox, box[3] + oy)]
                    for target in (thick, inner_only):
                        cv2.rectangle(target, (spot[0], spot[1]), (max(spot[0], spot[2] - 1), max(spot[1], spot[3] - 1)), 1, -1)
            continue
        box = (a - h, c - h, b + h, c + h) if e.level else (c - h, a - h, c + h, b + h)
        corner = [round(v) for v in (box[0] + ox, box[1] + oy, box[2] + ox, box[3] + oy)]
        target = rails if h <= rail / 2 + 0.01 and h < inner_wall / 2 else thick
        cv2.rectangle(target, (corner[0], corner[1]), (max(corner[0], corner[2] - 1), max(corner[1], corner[3] - 1)), 1, -1)
        if e.one and e.two:
            cv2.rectangle(inner_only, (corner[0], corner[1]), (max(corner[0], corner[2] - 1), max(corner[1], corner[3] - 1)), 1, -1)
    for e in luck.sample(edges, min(len(edges), luck.choice((0, 0, 0, 1, 2, 5)))):  # columns and chimneys
        a, c, r = luck.choice((e.start, e.end)) * k, e.at * k, luck.uniform(0.15, 0.35) * px
        x, y = (a + ox, c + oy) if e.level else (c + ox, a + oy)
        cv2.rectangle(thick, (round(x - r), round(y - r * luck.uniform(0.6, 1.6))), (round(x + r), round(y + r)), 1, -1)
    if luck.random() < 0.35:  # a piece of wall that ends in the room
        for e in luck.sample(edges, min(len(edges), luck.randint(1, 4))):
            a, c, long, r = luck.uniform(e.start, e.end) * k, e.at * k, luck.choice((-1, 1)) * luck.uniform(0.3, 1.6) * px, inner_wall / 2
            box = (a - r, min(c, c + long), a + r, max(c, c + long)) if e.level else (min(c, c + long), a - r, max(c, c + long), a + r)
            spot = (slice(max(0, round(box[1] + oy)), max(0, round(box[3] + oy))), slice(max(0, round(box[0] + ox)), max(0, round(box[2] + ox))))
            if thick[spot].size and (place[spot] > 0).all():
                thick[spot] = 1
    rails[thick > 0] = 0
    _walls(s, thick > 0, inner_only > 0, way)
    _rails(s, rails)
    if luck.random() < 0.4:  # a roof on posts
        post = luck.uniform(0.06, 0.13) * px
        for e in edges:
            if bool(e.one) != bool(e.two) and outdoor[e.one + e.two - 1]:
                for a in np.linspace(e.start, e.end, max(2, round((e.end - e.start) * CELL / 2.5) + 1)) * k:
                    x, y = (a + ox, e.at * k + oy) if e.level else (e.at * k + ox, a + oy)
                    s.box(x - post, y - post, 2 * post, 2 * post, fill=luck.choice((255, s.shade)))

    answer = np.where(place > 0, ROOM, OUTSIDE).astype(np.uint8)
    answer[(s.steps > 0) & (place > 0)] = STAIRS
    answer[(borders > 0) & (place > 0)] = BORDER
    answer[(thick > 0) | (rails > 0)] = WALL
    look = (luck.choice(("arc", "arc", "arc", "arc", "arc", "dashed arc", "wedge", "open wedge", "line", "gap")), luck.choice((2, 2, 3, 4, 0, 1)))
    for h in holes:
        t = max(1.0, half(h.edge))
        here = Hole(h.level, h.at + (oy if h.level else ox), h.start + (ox if h.level else oy), h.end + (ox if h.level else oy), h.kind, h.edge)
        x, y, w, d = (here.start, here.at - t, here.end - here.start, 2 * t) if h.level else (here.at - t, here.start, 2 * t, here.end - here.start)
        area = slice(round(y), max(round(y) + 1, round(y + d))), slice(round(x), max(round(x) + 1, round(x + w)))
        answer[area] = h.kind
        s.ink[area] = 255
        if h.kind == WINDOW:
            _window(s, here, t, look)
        elif not _door(s, here, t, look):
            answer[area] = BORDER

    _around(s, place, spans, edges, (ox, oy), k, kinds)
    answer[answer == ROOM] += 8 * s.things[answer == ROOM]  # kind of place + 8 x what stands there
    ink = s.ink
    if luck.random() < 0.3:  # only a part of a larger plan: the walls go on past the edge of the picture
        high, wide = ink.shape
        h, w = round(high * luck.uniform(0.5, 0.95)), round(wide * luck.uniform(0.5, 0.95))
        y, x = luck.randint(0, high - h), luck.randint(0, wide - w)
        ink, answer = ink[y:y + h, x:x + w], answer[y:y + h, x:x + w]
    if finish and luck.random() < 0.12:  # two floors on one sheet
        other, its = drawing(seed + 500_000_000, False)
        if luck.random() < 0.5:
            ink, answer, other, its = ink.T, answer.T, other.T, its.T
        by = ink.shape[1] / other.shape[1]
        size = (ink.shape[1], max(32, round(other.shape[0] * by)))
        ink, answer = np.vstack([ink, cv2.resize(other, size, interpolation=cv2.INTER_AREA)]), np.vstack([answer, cv2.resize(its, size, interpolation=cv2.INTER_NEAREST)])
    if finish and luck.random() < 0.35:
        ink, answer = _on_a_sheet(np.ascontiguousarray(ink), np.ascontiguousarray(answer), luck)
    return _worse(np.ascontiguousarray(ink), np.ascontiguousarray(answer), luck) if finish else (ink, answer)


def _borders(luck: random.Random, edges: List[Edge], outdoor: List[bool], kinds: List[str], sizes: List[float]) -> Dict[Edge, Tuple[float, float]]:
    """
    The kitchen that is open to the living room, the hall that goes over into it. They are rooms of their own for everybody who draws plans: what stands there tells it, and the
    corners of the walls tell where one ends. For each such border how much wall is left at its two ends, in metres. What stands in both rooms (`kinds`) is chosen anew.
    """
    found: Dict[Edge, Tuple[float, float]] = {}
    able = [e for e in edges if e.one and e.two and not outdoor[e.one - 1] and not outdoor[e.two - 1] and (e.end - e.start) * CELL > 1.1 and min(sizes[e.one - 1], sizes[e.two - 1]) > 3]
    settled: List[int] = []
    for _ in range(luck.choice((1, 1, 2, 2, 3, 4))):
        able = [e for e in able if e not in found]
        if not able:
            break
        near = [e for e in able if e.one in settled or e.two in settled]  # kitchen, table and sofa in one large space
        e = luck.choice(near) if near and luck.random() < 0.6 else max(luck.sample(able, min(3, len(able))), key=lambda e: e.end - e.start)
        long = (e.end - e.start) * CELL
        found[e] = tuple(0.0 if luck.random() < 0.55 else luck.uniform(0.1, 0.32) * long for _ in range(2))  # type: ignore[assignment]
        small, large = sorted((e.one, e.two), key=lambda n: sizes[n - 1])
        for n, choice in ((small, ("kitchen", "kitchen", "kitchen", "table", "", "cupboards", "stairs")), (large, ("sofa", "sofa", "sofa", "table", "", "kitchen"))):
            if n not in settled:
                kinds[n - 1] = luck.choice(choice)
                settled.append(n)
    return found


def _open_ends(luck: random.Random, edges: List[Edge], spans: List[Tuple[slice, slice]], k: float) -> List[Edge]:
    """Plans of schools often show a corridor without anything at its ends. It is a room all the same, as far as the walls beside it go."""
    found = []
    for e in edges:
        if bool(e.one) == bool(e.two):
            continue
        rows, cols = spans[(e.one or e.two) - 1]
        long, short = (rows.stop - rows.start, cols.stop - cols.start) if e.level else (cols.stop - cols.start, rows.stop - rows.start)
        if long > 3 * short and (e.end - e.start) * k > 0.7 * (short - 5) and luck.random() < 0.85:
            found.append(e)
    return found


def _on_a_sheet(ink: np.ndarray, answer: np.ndarray, luck: random.Random) -> Tuple[np.ndarray, np.ndarray]:
    """As it comes from an office: a frame as heavy as the walls, a column or a strip with boxes for the title, a list of the rooms, a legend. Nothing of that is a building."""
    high, wide = ink.shape
    unit = max(high, wide) / 100
    room = [round(luck.uniform(1, 9) * unit) for _ in range(4)]
    beside, below = (luck.choices((0.0, luck.uniform(9, 30)), (35, 65))[0] * unit for _ in range(2))
    if beside and below and luck.random() < 0.7:
        beside, below = (beside, 0.0) if luck.random() < 0.6 else (0.0, below)
    edge = round(luck.uniform(0.3, 4) * unit) + 3
    h, w = round(high + room[0] + room[1] + below) + 2 * edge, round(wide + room[2] + room[3] + beside) + 2 * edge
    sheet, its = np.full((h, w), 255, np.uint8), np.zeros((h, w), np.uint8)
    top, left = edge + room[0], edge + room[2]
    sheet[top:top + high, left:left + wide], its[top:top + high, left:left + wide] = ink, answer
    s = Sheet(h, w, unit, luck)
    s.ink = sheet
    heavy, light, font = luck.choice((1, 2, 2, 3, 4, 6, 9)), luck.choice((1, 1, 2, 2, 3, 5)), luck.choice(FONTS)
    letters = luck.uniform(0.9, 1.8) * unit
    if luck.random() < 0.85:
        s.box(edge, edge, w - 2 * edge, h - 2 * edge, wide=heavy)
        if luck.random() < 0.45:
            apart = luck.uniform(0.4, 1.4) * unit + heavy
            s.box(edge + apart, edge + apart, w - 2 * edge - 2 * apart, h - 2 * edge - 2 * apart, wide=light)

    def boxes(x: float, y: float, a: float, b: float) -> None:
        rows, columns = luck.choice((1, 2, 3, 4, 6, 9)), luck.choice((1, 1, 1, 2, 3))
        if a > 2 * b:
            rows, columns = luck.choice((1, 1, 2, 3)), luck.choice((2, 3, 5, 7))
        lines = [0.0, *sorted(luck.uniform(0.08, 0.95) for _ in range(rows - 1)), 1.0] if luck.random() < 0.5 else [n / rows for n in range(rows + 1)]
        if luck.random() < 0.85:
            s.box(x, y, a, b, wide=luck.choice((heavy, light)))
        for p, q in zip(lines, lines[1:]):
            s.line((x, y + p * b), (x + a, y + p * b), wide=light)
            for n in range(columns):
                s.line((x + n * a / columns, y + p * b), (x + n * a / columns, y + q * b), wide=light)
                for m in range(luck.choice((0, 1, 1, 2, 4))):
                    if (q - p) * b > (m + 2) * 1.5 * letters:
                        s.words(luck.choice(_ON_SHEETS), x + (n + luck.uniform(0.3, 0.6)) * a / columns, y + p * b + (m + 1) * 1.5 * letters, letters * luck.choice((0.7, 1, 1)), font=font, bold=luck.random() < 0.3)

    if beside:
        x = edge if luck.random() < 0.25 else w - edge - beside
        if x == edge:
            sheet[:, :] = np.roll(sheet, round(beside), 1)
            its[:, :] = np.roll(its, round(beside), 1)
        part = luck.choice((1.0, 1.0, luck.uniform(0.2, 0.8)))
        boxes(x, edge + (1 - part) * (h - 2 * edge), beside, part * (h - 2 * edge))
    if below:
        part = luck.choice((1.0, 1.0, luck.uniform(0.25, 0.8)))
        boxes(w - edge - part * (w - 2 * edge), h - edge - below, part * (w - 2 * edge), below)
    return sheet, its


_ON_SHEETS = ("PROJECT", "NEW ACADEMIC BLOCK", "DRAWN BY", "DATE", "SCALE 1:100", "SHEET 4 OF 9", "CLIENT", "REV A", "NOTES", "LEGEND", "D1 900 x 2100", "W2 1200", "CARPET AREA", "12.4 m2", "ROOM SCHEDULE", "GROUND FLOOR PLAN", "NORTH", "ARCHITECT", "CHECKED")


def _kind(luck: random.Random, size: float, outdoor: bool) -> str:
    if outdoor:
        return luck.choice(("", "", "table", "tiles", "tiles"))
    if size < 2:
        return luck.choice(("", "cupboards", "bath"))
    if size < 7:
        return luck.choice(("bath", "bath", "bath", "kitchen", "", "stairs", "cupboards", "benches"))
    if size > 30:
        return luck.choice(("desks", "desks", "table", "sofa", "", "sofa"))
    return luck.choice(("bed", "bed", "kitchen", "sofa", "table", "", "stairs", "desks"))


def _rooms(s: Sheet, place: np.ndarray, spans: List[Tuple[slice, slice]], kinds: List[str], outdoor: List[bool], wall: float) -> None:
    luck, m = s.luck, s.px
    furnished = luck.random() < 0.8
    filled = luck.random() < 0.25
    floors = luck.choice((0.0, 0.1, 0.5))
    for n, kind in enumerate(kinds, 1):
        part = spans[n - 1]
        where = place[part] == n
        ys, xs = np.nonzero(where.any(1))[0], np.nonzero(where.any(0))[0]
        if not len(ys):
            continue
        x, y, w, d = xs[0], ys[0], xs[-1] + 1 - xs[0], ys[-1] + 1 - ys[0]
        if filled and luck.random() < 0.8:
            s.ink[part][where] = luck.randint(175, 250)
        if luck.random() < floors or kind == "tiles":
            _hatch(s, where, luck.choice(("planks", "planks upright", "planks", "planks upright", "tiles") if outdoor[n - 1] else ("tiles", "tiles", "planks", "planks upright", "dots", "/")), luck.choice((0.12, 0.2, 0.3, 0.45, 0.6)) * m, luck.choice((s.shade, 120, 170, 200)), (part[0].start, part[1].start))
        if not furnished:
            continue
        if where.sum() < 0.9 * w * d:  # a room with a corner: its largest half is enough
            w, d = (w // 2, d) if where[y:y + d, x:x + w // 2].mean() > 0.95 else (w, d // 2) if where[y:y + d // 2, x:x + w].mean() > 0.95 else (0, 0)
        gap = wall + 1
        x, y, w, d = x + part[1].start + gap, y + part[0].start + gap, w - 2 * gap, d - 2 * gap
        if min(w, d) < 0.7 * m:
            continue
        make: Optional[Callable[..., None]] = {"bed": _bed, "table": _table, "sofa": _sofa, "kitchen": _kitchen, "bath": _bath, "stairs": _stairs, "desks": _desks, "cupboards": _cupboards, "benches": _benches}.get(kind)
        if make:
            make(s, x, y, w, d)
        if kind in ("bed", "sofa", "") and luck.random() < 0.5:
            _cupboards(s, x, y, w, d)
        if kind == "sofa" and luck.random() < 0.6:
            _table(s, x, y, w, d)


def _walls(s: Sheet, thick: np.ndarray, inner: np.ndarray, way: str) -> None:
    luck, m = s.luck, s.px
    line = luck.choice((1, 1, s.thin, max(1, round(0.03 * m))))

    def outlined(where: np.ndarray, ink: int) -> None:
        core = cv2.erode(where.astype(np.uint8), np.ones((2 * line + 1, 2 * line + 1), np.uint8)) > 0
        s.ink[where & ~core] = ink

    if way in ("solid", "line"):
        s.ink[thick] = luck.choice((0, 0, 0, 20, 50, 80, 110)) if way == "solid" else s.shade
    elif way == "grey":
        s.ink[thick] = luck.randint(120, 215)
        if luck.random() < 0.7:
            outlined(thick, s.shade)
    else:
        s.ink[thick] = 255
        how = luck.choice(("/", "/", "\\", "x", "zigzag", "zigzag", "circles", "circles", "dots", "tiles")) if way != "hollow" else ""
        solid = thick & ~inner if luck.random() < 0.5 else thick & inner
        if way == "mixed":
            s.ink[solid] = luck.choice((0, 0, 40, 130))
            if luck.random() < 0.5:
                how = ""
        if how:
            _hatch(s, thick & ~solid if way == "mixed" else thick, how, luck.choice((0.06, 0.09, 0.14)) * m, luck.choice((s.shade, s.shade, 120)))
        outlined(thick, s.shade)


def _rails(s: Sheet, rails: np.ndarray) -> None:
    if s.luck.random() < 0.5:
        s.ink[rails > 0] = s.shade
    else:
        core = cv2.erode(rails, np.ones((3, 3), np.uint8))
        s.ink[rails > 0] = 255
        s.ink[(rails > 0) & (core == 0)] = s.shade


def _door(s: Sheet, h: Hole, t: float, look: Tuple[str, int]) -> bool:
    """False where it is only a gap in the wall without a door in it."""
    luck, long = s.luck, h.end - h.start
    for a in (h.start, h.end):  # the ends of the wall
        s.line((a, h.at - t), (a, h.at + t)) if h.level else s.line((h.at - t, a), (h.at + t, a))
    how = look[0] if luck.random() < 0.85 else luck.choice(("gap", "arc", "wedge"))
    if long > 1.9 * s.px:
        how = luck.choice(("gap", "sliding", "gap")) if long > 2.2 * s.px else "arc"
    if how == "gap":
        if luck.random() < 0.3:
            for side in (-t, t):
                a, b = ((h.start, h.at + side), (h.end, h.at + side)) if h.level else ((h.at + side, h.start), (h.at + side, h.end))
                s.dashed(a, b, 0.1 * s.px, 0.08 * s.px)  # never two whole lines: that is what a hollow wall looks like
        return False
    if how == "sliding":
        for a, b, side in ((h.start, h.start + long * 0.55, -0.4 * t), (h.start + long * 0.45, h.end, 0.4 * t)):
            s.line((a, h.at + side), (b, h.at + side), wide=s.thin + 1) if h.level else s.line((h.at + side, a), (h.at + side, b), wide=s.thin + 1)
        return True
    if luck.random() < 0.2:  # the sill
        for side in (-t, t):
            s.line((h.start, h.at + side), (h.end, h.at + side)) if h.level else s.line((h.at + side, h.start), (h.at + side, h.end))
    side = luck.choice((-1, 1))
    leaves = [(h.start, 1, long / 2), (h.end, -1, long / 2)] if long > 1.15 * s.px else [(h.start, 1, long) if luck.random() < 0.5 else (h.end, -1, long)]
    for hinge, way, leaf in leaves:
        at = h.at + side * t
        thick = luck.choice((0.0, 0.0, 0.04)) * s.px
        if how == "open wedge":  # the leaf stands half open, and a line goes back to the wall
            turned = math.radians(luck.choice((30, 45, 60)))
            p = (hinge + way * leaf * math.cos(turned), at + side * leaf * math.sin(turned))
            for a, b in (((hinge, at), p), (p, (hinge + way * leaf, at))) if luck.random() < 0.7 else (((hinge, at), p),):
                s.line(a, b) if h.level else s.line(a[::-1], b[::-1])
            continue
        if h.level:
            s.box(hinge, min(at, at + side * leaf), way * thick, leaf) if thick > 2 else s.line((hinge, at), (hinge, at + side * leaf))
            start = {(1, 1): 0, (-1, 1): 90, (-1, -1): 180, (1, -1): 270}[way, side]
            middle = (hinge, at)
        else:
            s.box(min(at, at + side * leaf), hinge, leaf, way * thick) if thick > 2 else s.line((at, hinge), (at + side * leaf, hinge))
            start = {(1, 1): 0, (1, -1): 90, (-1, -1): 180, (-1, 1): 270}[way, side]
            middle = (at, hinge)
        if how == "arc":
            s.oval(middle[0], middle[1], leaf, leaf, start, start + 90)
        elif how == "dashed arc":
            for a in range(0, 90, 18):
                s.oval(middle[0], middle[1], leaf, leaf, start + a, start + a + 11)
        elif how == "wedge":
            p, q = ((middle[0], middle[1] + side * leaf), (middle[0] + way * leaf, middle[1])) if h.level else ((middle[0] + side * leaf, middle[1]), (middle[0], middle[1] + way * leaf))
            s.line(p, q)
    return True


def _window(s: Sheet, h: Hole, t: float, look: Tuple[str, int]) -> None:
    lines = look[1]
    for a in (h.start, h.end):
        s.line((a, h.at - t), (a, h.at + t)) if h.level else s.line((h.at - t, a), (h.at + t, a))
    ink = s.shade if s.luck.random() < 0.8 else 120
    sides = {0: (-1.0, 1.0), 1: (0.0,), 2: (-0.35, 0.35), 3: (-0.9, 0.0, 0.9), 4: (-0.95, -0.25, 0.25, 0.95)}[lines]
    if t < 1.5:
        sides = (0.0,)
    for side in sides:
        s.line((h.start, h.at + side * t), (h.end, h.at + side * t), ink) if h.level else s.line((h.at + side * t, h.start), (h.at + side * t, h.end), ink)
    if s.luck.random() < 0.3:
        for a in np.arange(h.start, h.end, 0.9 * s.px)[1:]:
            s.line((a, h.at - t), (a, h.at + t), ink) if h.level else s.line((h.at - t, a), (h.at + t, a), ink)


def _around(s: Sheet, place: np.ndarray, spans: List[Tuple[slice, slice]], edges: List[Edge], origin: Tuple[int, int], k: float, kinds: List[str]) -> None:
    """Names, measures, axes, frames, notes by hand: all that is no wall."""
    luck, m = s.luck, s.px
    (ox, oy), (high, wide) = origin, s.ink.shape
    font, letters = luck.choice(FONTS), max(5.0, luck.uniform(0.14, 0.34) * m)
    turn = luck.choice((0, 0, 0, 0, 1, 2, 3))
    if luck.random() < 0.88:
        ground, bold, size_too = luck.random() < 0.35, luck.random() < 0.3, luck.random() < 0.4
        for n in range(1, len(kinds) + 1):
            part = spans[n - 1]
            where = place[part] == n
            if not where.any() or luck.random() < 0.08:
                continue
            _, _, _, spot = cv2.minMaxLoc(cv2.distanceTransform(np.pad(where, 1).astype(np.uint8), cv2.DIST_L2, 3))
            x, y = spot[0] + part[1].start + luck.uniform(-0.3, 0.3) * m, spot[1] + part[0].start + luck.uniform(-0.3, 0.3) * m
            s.words(luck.choice(NAMES), x, y, letters, turn, ground=ground, font=font, bold=bold)
            if size_too:
                shift = 1.9 * letters
                text = luck.choice((f"{luck.uniform(2, 40):.1f} m2", f"{luck.randint(8, 25)}'-{luck.randint(0, 11)}\" x {luck.randint(8, 20)}'", f"{luck.uniform(2, 7):.2f} x {luck.uniform(2, 7):.2f}"))
                s.words(text, x + (0, shift, 0, -shift)[turn], y + (shift, 0, -shift, 0)[turn], letters * 0.75, turn, ground=ground, font=font)
    ys, xs = np.nonzero((place > 0).any(1))[0], np.nonzero((place > 0).any(0))[0]
    left, top, right, low = xs[0], ys[0], xs[-1], ys[-1]
    small = max(4.0, 0.7 * letters)

    def measure(level: bool, at: float, stops: List[float], ink: int) -> None:
        mark = luck.choice(("/", "|", "o"))
        for a, b in zip(stops, stops[1:]):
            s.line((a, at), (b, at), ink, 1) if level else s.line((at, a), (at, b), ink, 1)
            if b - a > 2.2 * small:
                text = str(round((b - a) / m * 100) * 10) if luck.random() < 0.8 else f"{(b - a) / m:.2f}"
                s.words(text, (a + b) / 2 if level else at - 0.9 * small, at - 0.9 * small if level else (a + b) / 2, small, 0 if level else 1, ink, font=font)
        for a in stops:
            x, y = (a, at) if level else (at, a)
            r = 0.45 * small
            if mark == "o":
                s.oval(x, y, 0.3 * r, 0.3 * r, fill=ink, ink=ink)
            else:
                s.line((x - r * (mark == "/"), y + r), (x + r * (mark == "/"), y - r), ink, 1) if level or mark == "/" else s.line((x - r, y), (x + r, y), ink, 1)

    dims = luck.choice((0, 0, 1, 2, 3))
    ink = luck.choice((s.shade, 90, 140))
    for side in luck.sample(range(4), luck.randint(1, 4)) if dims else ():
        level = side < 2
        stops = sorted({(ox if level else oy) + e.at * k for e in edges if e.level != level})
        stops = [a for n, a in enumerate(stops) if not n or a - stops[n - 1] > 2]
        for row in range(dims):
            away = (row + 1) * luck.uniform(1.8, 3) * small + 0.3 * m
            at = (top - away, low + away, left - away, right + away)[side]
            if 2 < at < (high if level else wide) - 2 and len(stops) > 1:
                measure(level, at, stops if row == 0 else [stops[0], *[a for a in stops[1:-1] if luck.random() < 0.35], stops[-1]] if row == 1 else [stops[0], stops[-1]], ink)
                if luck.random() < 0.5:
                    for a in stops:
                        edge = (top, low, left, right)[side]
                        s.line((a, at), (a, edge), ink, 1) if level else s.line((at, a), (edge, a), ink, 1)
    if luck.random() < 0.35:  # measures inside of rooms
        for n in range(1, len(kinds) + 1):
            rows, cols = (range(v.start + 2, v.stop - 2) for v in spans[n - 1])
            if len(rows) > 9 and len(cols) > 9 and luck.random() < 0.7:
                measure(True, luck.uniform(rows[0] + 0.2 * m, rows[-1] - 0.1 * m), [float(cols[0]), float(cols[-1])], ink)
                measure(False, luck.uniform(cols[0] + 0.2 * m, cols[-1] - 0.1 * m), [float(rows[0]), float(rows[-1])], ink)
    if luck.random() < 0.28:  # axes through the whole plan, with their letters: along the walls, or the same step everywhere, right through the rooms
        step, dots, dash = luck.choice((0.0, luck.uniform(1.8, 6))) * m, luck.random() < 0.6, luck.uniform(0.25, 0.7) * m
        for level in (True, False):
            first, last = (top, low) if level else (left, right)
            along = [a * k + (oy if level else ox) for a in sorted({e.at for e in edges if e.level == level})[::luck.choice((1, 2))]]
            for n, at in enumerate([first + step * i for i in range(int((last - first) / step) + 1)] if step else along):
                r = 0.9 * small
                p, q = ((2 * r, at), (wide - 3, at)) if level else ((at, 2 * r), (at, high - 3))
                s.dashed(p, q, dash, 0.12 * m, ink, dots=dots, wide=1)
                x, y = (r + 1, at) if level else (at, r + 1)
                s.oval(x, y, r, r, fill=255)
                s.words(str(n + 1) if level else chr(65 + n % 26), x, y, small, font=font)
    if luck.random() < 0.2:  # the edge of the roof or of the plot
        away = luck.uniform(0.3, 1.2) * m
        a, b, c, e = left - away, top - away, right + away, low + away
        for p, q in (((a, b), (c, b)), ((c, b), (c, e)), ((c, e), (a, e)), ((a, e), (a, b))):
            s.dashed(p, q, 0.25 * m, 0.12 * m, ink, luck.random() < 0.5, 1) if luck.random() < 0.8 else s.line(p, q, ink, 1)
    if luck.random() < 0.25:  # beams above, and the cross of an open space
        for _ in range(luck.randint(1, 4)):
            x, y = luck.uniform(left, right), luck.uniform(top, low)
            a, b = ((left, y), (right, y)) if luck.random() < 0.5 else ((x, top), (x, low))
            s.dashed(a, b, luck.uniform(0.1, 0.4) * m, luck.uniform(0.06, 0.2) * m, ink, luck.random() < 0.3, luck.choice((1, 2, 4)))
        n = luck.randint(1, len(kinds))
        rows, cols = (range(v.start + 2, v.stop - 2) for v in spans[n - 1])
        if len(rows) > 9 and len(cols) > 9:
            s.dashed((cols[0], rows[0]), (cols[-1], rows[-1]), 0.2 * m, 0.1 * m, ink, wide=1)
            s.dashed((cols[-1], rows[0]), (cols[0], rows[-1]), 0.2 * m, 0.1 * m, ink, wide=1)
    if luck.random() < 0.15:  # a title in the middle of the plan
        for text in luck.sample(("2H+K 45.5 m2", "TYPE B", "A11, A18, A25", "3 BHK", "59.0 m2", "FLAT 3"), 2):
            s.words(text, luck.uniform(left, right), luck.uniform(top, low), 2 * letters, turn, font=font, bold=luck.random() < 0.6)
    for _ in range(luck.choice((0, 0, 2, 8))):  # marks of doors and windows, heights, arrows
        x, y = luck.uniform(left, right), luck.uniform(top, low)
        how = luck.randrange(4)
        if how == 0:
            s.oval(x, y, 1.1 * small, 1.1 * small)
            s.words(luck.choice(("D1", "W2", "V1", "12", "A")), x, y, 0.7 * small, font=font)
        elif how == 1:
            s.line((x - small, y), (x + small, y))
            s.line((x, y - small), (x, y + small))
            s.oval(x, y, 0.5 * small, 0.5 * small)
        elif how == 2:
            s.words(luck.choice(("+0.00", "-150", "UP", "DN", "60x120", "AC", "SLOPE")), x, y, small, luck.choice((0, 1)), font=font)
        else:
            s.line((x, y), (x + luck.uniform(-2, 2) * m, y + luck.uniform(-2, 2) * m), ink, 1)
    for _ in range(luck.choice((0, 0, 0, 0, 1, 3))):  # somebody wrote on it
        points = np.cumsum(np.array([[luck.uniform(left, right), luck.uniform(top, low)]] + [[luck.gauss(0, 0.25) * m, luck.gauss(0, 0.25) * m] for _ in range(luck.randint(4, 25))]), 0)
        cv2.polylines(s.ink, [np.round(points).astype(np.int32)], False, luck.randint(40, 190), luck.choice((1, 2, 3, max(1, round(0.12 * m)))), cv2.LINE_AA)
    if luck.random() < 0.2:  # the sheet
        r = luck.randint(2, 9)
        s.box(r, r, wide - 2 * r, high - 2 * r)
        if luck.random() < 0.6:
            w, d = wide * luck.uniform(0.15, 0.4), high * luck.uniform(0.05, 0.12)
            if low + 0.3 * m < high - r - d:
                for n in range(3):
                    s.box(wide - r - w, high - r - d * (n + 1) / 3, w, d / 3)
                    s.words(luck.choice(("GROUND FLOOR PLAN", "SCALE 1:100", "DRAWN", "DATE", "SHEET 2")), wide - r - w / 2, high - r - d * (n + 0.5) / 3, 0.16 * d, font=font)
    if luck.random() < 0.3:
        s.words(luck.choice(("GROUND FLOOR PLAN", "1ST FLOOR", "3H+K 74 m2", "FLOOR PLAN", "TYPE A", "2 BHK")), luck.uniform(0.2, 0.8) * wide, high - 1.2 * letters, 1.3 * letters, font=font, bold=True)


def _worse(ink: np.ndarray, answer: np.ndarray, luck: random.Random) -> Tuple[np.ndarray, np.ndarray]:
    """As it comes out of a printer, a scanner, a telephone or a website."""
    dice = np.random.default_rng(luck.randrange(2**31))
    high, wide = ink.shape
    turn = luck.choice((0, 0, 0, 1, 2, 3))
    ink, answer = np.rot90(ink, turn).copy(), np.rot90(answer, turn).copy()
    if luck.random() < 0.3:
        ink, answer = ink[:, ::-1].copy(), answer[:, ::-1].copy()
    high, wide = ink.shape
    clean = ink, answer
    if luck.random() < 0.14:  # drawn by hand: no line is straight
        ink, answer = _by_hand(ink, answer, luck, dice)
    how = luck.choices(("clean", "website", "scan", "photo", "fax"), (22, 28, 25, 17, 8))[0]
    if how in ("scan", "photo") or luck.random() < 0.06:
        angle = luck.gauss(0, 0.8) if luck.random() < 0.9 else luck.uniform(-45, 45)
        a = cv2.getRotationMatrix2D((wide / 2, high / 2), angle, 0.72 if abs(angle) > 8 else 0.985)
        m = np.vstack([a, [0, 0, 1]])
        if how == "photo":
            corner = np.array([[0, 0], [wide, 0], [wide, high], [0, high]], np.float32)
            m = cv2.getPerspectiveTransform(corner, corner + dice.uniform(-0.025, 0.025, (4, 2)).astype(np.float32) * max(high, wide)) @ m
        ink = cv2.warpPerspective(ink, m, (wide, high), flags=cv2.INTER_LINEAR, borderValue=255)
        answer = cv2.warpPerspective(answer, m, (wide, high), flags=cv2.INTER_NEAREST, borderValue=OUTSIDE)
    if how in ("website", "photo") or luck.random() < 0.3:  # it was smaller once
        small = luck.uniform(0.4, 0.9)
        ink = cv2.resize(cv2.resize(ink, None, fx=small, fy=small, interpolation=luck.choice((cv2.INTER_AREA, cv2.INTER_LINEAR))), (wide, high), interpolation=luck.choice((cv2.INTER_LINEAR, cv2.INTER_CUBIC)))
    f = ink.astype(np.float32)
    if how in ("scan", "photo", "fax"):
        f = cv2.GaussianBlur(f, (0, 0), luck.uniform(0.4, 1.3))
        f += cv2.resize(dice.normal(0, 1, (high // 3 + 1, wide // 3 + 1)).astype(np.float32), (wide, high)) * luck.uniform(0, 7)
    if how == "photo" or how == "scan" and luck.random() < 0.4:
        light = cv2.resize(dice.uniform(0.62 if how == "photo" else 0.85, 1, (3, 3)).astype(np.float32), (wide, high), interpolation=cv2.INTER_CUBIC)
        f = (luck.uniform(0, 45) + f * luck.uniform(0.75, 1)) * np.clip(light, 0.4, 1)
    if how in ("scan", "fax") and luck.random() < 0.35:  # the lid of the scanner beside the paper
        for side in luck.sample(range(4), luck.randint(1, 2)):
            r, ink_ = round(luck.uniform(0.005, 0.05) * max(high, wide)), luck.choice((0, 30, 90))
            part = (slice(None), slice(0, r)) if side == 0 else (slice(None), slice(wide - r, None)) if side == 1 else (slice(0, r), slice(None)) if side == 2 else (slice(high - r, None), slice(None))
            f[part] = ink_
            answer[part] = OUTSIDE
    if luck.random() < 0.3:
        f = 255 - (255 - f) * luck.uniform(0.35, 1)  # pale ink
    f += dice.normal(0, 1, f.shape).astype(np.float32) * luck.choice((0, 1, 3, 7))
    if how == "fax":
        f = np.where(f > luck.uniform(150, 225), 255, 0)
        f[dice.random(f.shape) < luck.choice((0, 0.001, 0.004))] = 0
    ink = np.clip(f, 0, 255).astype(np.uint8)
    if how != "clean":
        ink = cv2.imdecode(cv2.imencode(".jpg", ink, [cv2.IMWRITE_JPEG_QUALITY, luck.randint(25, 92)])[1], cv2.IMREAD_GRAYSCALE)
    return (ink, answer) if _can_be_seen(ink, answer) else clean


def _by_hand(ink: np.ndarray, answer: np.ndarray, luck: random.Random, dice: np.random.Generator) -> Tuple[np.ndarray, np.ndarray]:
    """Each line trembles, and a long one wanders off a little."""
    high, wide = ink.shape
    move = np.zeros((2, high, wide), np.float32)
    for step, by in ((luck.uniform(9, 22), luck.uniform(0.4, 1.6)), (luck.uniform(60, 160), luck.uniform(0, 4))):
        for k in (0, 1):
            move[k] += cv2.resize(dice.normal(0, by, (int(high / step) + 3, int(wide / step) + 3)).astype(np.float32), (wide, high), interpolation=cv2.INTER_CUBIC)
    y, x = np.mgrid[:high, :wide].astype(np.float32)
    return (cv2.remap(ink, x + move[0], y + move[1], cv2.INTER_LINEAR, borderValue=255), cv2.remap(answer, x + move[0], y + move[1], cv2.INTER_NEAREST, borderValue=OUTSIDE))


def _can_be_seen(ink: np.ndarray, answer: np.ndarray) -> bool:
    """A pale drawing can be white all over after a fax. Nobody can learn walls from that."""
    wall, room = answer % 8 == WALL, answer % 8 == ROOM
    return bool(wall.sum() < 50 or room.sum() < 50 or np.median(ink[room]) - np.percentile(ink[wall], 20) > 12)


def smaller(answer: np.ndarray, size: Tuple[int, int]) -> np.ndarray:
    """Thin walls stay when the picture gets smaller: a place is wall when a good part of it is."""
    way = cv2.INTER_AREA if size[0] < answer.shape[1] else cv2.INTER_LINEAR
    parts = np.stack([cv2.resize((answer % 8 == k).astype(np.float32), size, interpolation=way) for k in range(KINDS)])
    parts[[WALL, DOOR, WINDOW, BORDER]] *= 1.9
    kinds = parts.argmax(0).astype(np.uint8)
    return kinds + 8 * cv2.resize(answer // 8, size, interpolation=cv2.INTER_NEAREST) * (kinds == ROOM)


def main() -> None:
    count, file = int(sys.argv[1]), sys.argv[2]
    first = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    shown: List[Any] = []
    colours = np.array([[255, 255, 255], [225, 245, 225], [40, 40, 40], [60, 60, 230], [230, 150, 40], [200, 90, 200], [0, 170, 255]], np.uint8)
    for seed in range(first, first + count):
        ink, answer = drawing(seed)
        pair = []
        stands = np.array([[225, 245, 225], [230, 200, 60], [60, 200, 250], [200, 160, 250], [120, 220, 120], [80, 160, 200], [250, 120, 120], [170, 170, 170]], np.uint8)[answer // 8]
        for im in (cv2.cvtColor(ink, cv2.COLOR_GRAY2BGR), np.where((answer >= 8)[..., None], stands, colours[answer % 8])):
            z = 440 / max(im.shape[:2])
            cell = np.full((450, 450, 3), 200, np.uint8)
            im = cv2.resize(im, None, fx=z, fy=z, interpolation=cv2.INTER_AREA)
            cell[:im.shape[0], :im.shape[1]] = im
            pair.append(cell)
        shown.append(np.vstack(pair))
    each = 6
    while len(shown) % each:
        shown.append(np.full_like(shown[0], 255))
    cv2.imwrite(file, np.vstack([np.hstack(shown[n:n + each]) for n in range(0, len(shown), each)]))


if __name__ == "__main__":
    main()
