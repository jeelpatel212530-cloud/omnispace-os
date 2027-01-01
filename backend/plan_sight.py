"""
Finding the rooms in a picture of a floor plan: walls are long straight lines, a room is what they close in once the doors are shut.
Only geometry, no language model: what the rooms are called is read by somebody else (backend/plan_reading.py).

Works on grey pictures as numpy arrays, white paper and dark lines. Runs in a separate program with limits (backend/plan_files.py).
"""

from __future__ import annotations

import itertools
import math
import time
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

import cv2
import numpy as np

from backend import wall_model
from backend.pictures import pieces as pieces_of
from backend.pictures import most_around, resized, rotated, seen_from_above, softer, thicker
from backend.solid_walls import only_walls
from backend.word_reading import Seen, words

Grey = np.ndarray  # height x width, 0 is black
Mask = np.ndarray
Box = Tuple[float, float, float, float]  # x, y, w, d in pixels
SIDE = 1600  # pixels of the longer side that are looked at
FINE = 2600  # and what is kept to read the names in, when the picture is that large
FINER = 1900  # and the same in the look that sees fine lines better
MANY_MORE = 1.6  # times as many rooms as the net sees, and the rules are no longer asked: on tidy drawings no attempt of theirs finds more than the net
DOUBT = 0.4  # from here on the net is not asked: it was undecided on 60 to 72 % of two sketches by hand, and on 1 to 22 % of 40 real plans
ENOUGH = 45.0  # seconds after which no further look is begun: backend/plan_files.py stops everything after 75
BIG = 3600  # and what is kept of a larger picture, to look at a part of it once more


class Found(NamedTuple):
    picture: Grey  # straightened, what the boxes belong to
    rooms: List[List[Box]]  # each room as one rectangle, or several when it has corners
    wall: float  # thickness in pixels
    door: float  # width in pixels, 0 when none was seen
    place: Tuple[float, float, float] = (0.0, 0.0, 1.0)  # a point x, y of the picture that was given is at (x - place[0]) * place[2] here
    fine: Optional[Grey] = None  # the same picture larger, if there is more to see in it than was looked at
    words: Optional[List[Seen]] = None  # what is written in it, in its pixels, when that had to be read already
    openings: Optional[List[Tuple[int, float, float, float, float, float]]] = None  # doors and windows: kind, from x, y to x, y, and how sure. None: nobody looked for them
    stairs: Optional[List[Box]] = None
    things: Optional[List[Dict[str, float]]] = None  # for each room what stands in it, and how much of the room it takes


# ---- small tools -----------------------------------------------------------------------------------------------------
def _mean_around(a: np.ndarray, r: int) -> np.ndarray:
    """The mean of the square of 2r+1 around each pixel."""
    p = np.pad(a.astype(np.float32), r + 1, mode="edge").cumsum(0, dtype=np.float64).cumsum(1, dtype=np.float64)
    n = 2 * r + 1
    return ((p[n:-1, n:-1] - p[:-n - 1, n:-1] - p[n:-1, :-n - 1] + p[:-n - 1, :-n - 1]) / (n * n)).astype(np.float32)


def _runs(mask: Mask) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(row, start, end) of every run of True along the rows; the end is not in it."""
    h, w = mask.shape
    edge = np.empty((h, w + 1), bool)
    edge[:, 0], edge[:, -1] = mask[:, 0], mask[:, -1]
    np.not_equal(mask[:, 1:], mask[:, :-1], out=edge[:, 1:-1])
    rows, cols = np.divmod(np.flatnonzero(edge), w + 1)  # a start, its end, the next start
    return rows[::2], cols[::2], cols[1::2]


def _painted(shape: Tuple[int, int], rows: np.ndarray, starts: np.ndarray, ends: np.ndarray) -> Mask:
    painted = np.zeros(shape, bool)
    long = np.maximum(0, np.minimum(ends, shape[1]) - starts)
    first = np.cumsum(long) - long  # where each run begins in the list of all pixels
    painted.ravel()[np.repeat(rows * shape[1] + starts - first, long) + np.arange(int(long.sum()))] = True
    return painted


def _long(mask: Mask, least: int) -> Mask:
    """Only runs along the rows that are at least so long."""
    rows, starts, ends = _runs(mask)
    keep = ends - starts >= least
    return _painted(mask.shape, rows[keep], starts[keep], ends[keep])


def _gaps(mask: Mask) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The runs of False between two runs of True in the same row."""
    rows, starts, ends = _runs(mask)
    same = rows[1:] == rows[:-1]
    return rows[1:][same], ends[:-1][same], starts[1:][same]


def _closed(mask: Mask, most: int) -> Mask:
    """Gaps along the rows up to this length are filled."""
    rows, starts, ends = _gaps(mask)
    keep = ends - starts <= most
    return mask | _painted(mask.shape, rows[keep], starts[keep], ends[keep])


# ---- the paper -------------------------------------------------------------------------------------------------------
def fitted(grey: Grey, side: int = SIDE) -> Grey:
    """As large as is looked at."""
    (h, w), scale = grey.shape, side / max(grey.shape)
    return resized(grey, max(1, round(w * scale)), max(1, round(h * scale))) if abs(scale - 1) > 0.02 else grey


def _by(grey: Grey, by: int) -> Grey:
    return resized(grey, max(1, grey.shape[1] // by), max(1, grey.shape[0] // by))


def flattened(picture: Grey) -> Grey:
    """A photo of a sheet on a darker table: only the sheet, seen from above. Everything else stays as it is."""
    by = max(1, round(max(picture.shape) / 400))
    grey = _mean_around(_by(picture, by).astype(np.float32), 1)
    light = np.log(np.maximum(grey, 4.0))  # a shadow makes everything darker by a factor, not by an amount
    step = np.zeros(grey.shape, np.float32)
    step[1:-1, 1:-1] = np.maximum(np.abs(light[1:-1, 2:] - light[1:-1, :-2]), np.abs(light[2:, 1:-1] - light[:-2, 1:-1]))
    smooth, _ = pieces_of(step < 0.16)
    edge = np.unique(np.concatenate([smooth[0], smooth[-1], smooth[:, 0], smooth[:, -1]]))
    table = np.isin(smooth, edge[edge > 0])
    inner, count = pieces_of(~table)
    if not count:
        return picture
    n = int(np.bincount(inner.ravel())[1:].argmax()) + 1
    ys, xs = np.nonzero(_filled(inner == n))
    corners = [(float(xs[k]), float(ys[k])) for k in ((xs + ys).argmin(), (xs - ys).argmin(), (xs + ys).argmax(), (xs - ys).argmax())]  # top left, bottom left, bottom right, top right
    area = 0.5 * abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(corners, corners[1:] + corners[:1], strict=True)))
    if not 0.3 * grey.size < area < 0.985 * grey.size or not 0.9 < len(xs) / area < 1.12:
        return picture
    # Around a sheet the table is darker everywhere. Around a drawing on its paper it is as light as inside.
    middle = (sum(x for x, _ in corners) / 4, sum(y for _, y in corners) / 4)
    darker = []
    for (x1, y1), (x2, y2) in zip(corners, corners[1:] + corners[:1], strict=True):
        for t in np.linspace(0.08, 0.92, 15):
            x, y = x1 + (x2 - x1) * t, y1 + (y2 - y1) * t
            far = max(1.0, float(np.hypot(x - middle[0], y - middle[1])))
            both = [grey[min(max(round(y + (y - middle[1]) / far * r), 0), grey.shape[0] - 1), min(max(round(x + (x - middle[0]) / far * r), 0), grey.shape[1] - 1)] for r in (-6, 5)]
            darker.append(both[1] < 0.82 * both[0])
    if np.mean(darker) < 0.75:
        return picture
    (ax, ay), (bx, by), (cx, cy), (ex, ey) = [(x * by + by / 2, y * by + by / 2) for x, y in corners]
    w = round((np.hypot(ex - ax, ey - ay) + np.hypot(cx - bx, cy - by)) / 2)
    h = round((np.hypot(bx - ax, by - ay) + np.hypot(cx - ex, cy - ey)) / 2)
    inset = 0.008 * max(w, h)  # the edge of the sheet itself is no wall
    target = [(-inset, -inset), (-inset, h + inset), (w + inset, h + inset), (w + inset, -inset)]
    return seen_from_above(picture, [(ax, ay), (bx, by), (cx, cy), (ex, ey)], target, w, h)


def _light(grey: Grey) -> np.ndarray:
    """How much light there is on each part of the photo, against its brightest part: 1 to 0.4."""
    light = _mean_around(grey, max(grey.shape) // 14)
    return np.clip(light / max(1.0, float(np.percentile(light, 90))), 0.4, 1.0)


def ink_of(grey: Grey, in_shadow: bool = False, way: str = "") -> Mask:
    """
    Darker than what is around it. `in_shadow`: also what stands out less where there is little light. `way`: "soft" evens out the grain first, and "most"
    goes by the colour that most of the pixels around have: a wall between a dark and a light room is darker than the one it stands in, not than both together.
    """
    a = (softer(grey, 1.6) if way == "soft" else grey).astype(np.float32)
    if way == "most":
        around = most_around(grey, max(12, max(a.shape) // 40)).astype(np.float32)
        return _darker(a, around, grey, in_shadow)
    return _darker(a, _mean_around(a, max(12, max(a.shape) // 40)), grey, in_shadow)


def _darker(a: np.ndarray, around: np.ndarray, grey: Grey, in_shadow: bool) -> Mask:
    spread = float(np.percentile(around - a, 99.5))
    solid = a < np.minimum(around, float(np.percentile(a, 60))) * 0.45  # inside of a thick wall there is only ink around
    ink = (around - a > max(9.0, 0.2 * spread)) | solid
    if in_shadow:  # the grain of the photo is as strong there as elsewhere, so it is evened out first
        light = _light(grey)
        ink |= (light < 0.8) & (_mean_around(around - a, 1) > np.maximum(6.0, 0.2 * spread * light ** 1.5))
    return ink


def _faint_lines(grey: Grey, side: int) -> Mask:
    """Also the pale lines of a plan that stands in a heavy black frame: beside the frame they are next to nothing, and on their own they are clear enough."""
    a = grey.astype(np.float32)
    less = _mean_around(a, max(12, side // 40)) - _mean_around(a, 1)
    level, up = _lines(less > max(4.0, 0.04 * float(np.percentile(less, 99.5))), max(14, side // 55))
    return level | up


def stand_out(grey: Grey) -> float:
    """How much further the light lines of a drawing stand out than the dark ones: above 0 on a blueprint, below 0 on paper."""
    a = grey.astype(np.float32)
    h, w = a.shape
    more = (_mean_around(a, 1) - _mean_around(a, max(6, max(h, w) // 100)))[h // 10:h - h // 10, w // 10:w - w // 10]  # what lies around the sheet is no line
    return float(np.percentile(more, 99) + np.percentile(more, 1))


def upright(picture: Grey) -> Grey:
    """Turned by the few degrees that make its lines level."""
    by = max(1, round(max(picture.shape) / 800))
    ink = (ink_of(_by(picture, by)) * 255).astype(np.uint8)

    def level(angle: float) -> float:
        a = rotated(ink, angle, fine=False).astype(np.float32)
        return float((np.diff(a.sum(0)) ** 2).sum() + (np.diff(a.sum(1)) ** 2).sum())

    best = max(np.arange(-7, 7.1, 1.0), key=level)
    for step in (0.5, 0.25, 0.1):
        best = max((best - step, best, best + step), key=level)
    if abs(best) < 0.08:
        return picture
    return rotated(picture, float(best), larger=True, fill=int(np.percentile(picture, 70)))


# ---- walls and doors -------------------------------------------------------------------------------------------------
def _rows_of_desks(ink: Mask, pieces: np.ndarray, spans: np.ndarray, side: int) -> np.ndarray:
    """Which pieces stand alone and are a narrow row of small closed boxes: desks that touch each other, shelves, lockers."""
    w, d = spans[:, 2] - spans[:, 0], spans[:, 3] - spans[:, 1]
    narrow = (np.minimum(w, d) < 0.05 * side) & (np.maximum(w, d) >= 0.03 * side) & (np.minimum(w, d) > 6)
    maybe, close = np.zeros(len(spans), bool), np.zeros(len(spans))
    rows = [int(n) for n in np.nonzero(narrow)[0] if n]
    for n in rows:
        x0, y0, x1, y1 = spans[n]
        piece = pieces[y0:y1, x0:x1] == n
        cells, many = pieces_of(np.pad(~(piece & ink[y0:y1, x0:x1]), 1, constant_values=True))
        sizes = np.bincount(cells.ravel(), minlength=many + 1)[1:]
        sizes[cells[0, 0] - 1] = 0
        cell = sizes[sizes > 12]
        maybe[n] = len(cell) >= 2 and cell.sum() > 0.35 * w[n] * d[n] and cell.max() < 0.0016 * side * side
    # Stairs between walls that are drawn as two lines have another line close by on their sides. Desks stand in the room, at most with others beside them.
    r = round(0.014 * side) + 2
    for n in np.nonzero(maybe)[0]:
        x0, y0, x1, y1 = spans[n]
        around = pieces[max(0, y0 - r):y1 + r, max(0, x0 - r):x1 + r]
        other = (around > 0) & ~maybe[around] & ink[max(0, y0 - r):y1 + r, max(0, x0 - r):x1 + r]
        close[n] = other.any(0 if w[n] > d[n] else 1).mean()
    return maybe & (close < 0.4)


def _lines(ink: Mask, least: int) -> Tuple[Mask, Mask]:
    """What is part of a long level line, and of a long upright one. A line may be a little uneven."""
    def level(m: Mask) -> Mask:
        wide = thicker(m, 1)
        rows, starts, ends = _runs(_closed(wide, 3))
        keep = ends - starts >= least
        rows, starts, ends = rows[keep], starts[keep], ends[keep]
        # Letters that touch each other make a long run too, and so does the pattern in a thick wall, but only a line has ink nearly everywhere for a while.
        sums = np.pad(m, ((0, 0), (1, 0))).cumsum(1, dtype=np.int32)
        solid = np.zeros(m.shape, bool)
        if m.shape[1] > least:
            at, begin = np.nonzero(sums[:, least:] - sums[:, :-least] >= 0.88 * least)
            solid = thicker(_painted(m.shape, at, begin, begin + least), 1)
        return _painted(m.shape, rows, starts, ends) & wide & solid

    return level(ink), level(ink.T).T


def long_lines(picture: Grey, ink: Mask) -> Mask:
    """Where a line of some length goes, level or upright: a wall, a railing, and a measure as well."""
    side = max(picture.shape)
    level, up = _lines(_without_things(ink, side)[0], max(14, side // 55))
    return level | up


def _without_things(ink: Mask, side: int) -> Tuple[Mask, Mask]:
    """The ink without what stands alone and is small: tables, beds, basins, letters. A piece of wall between two doors is a solid bar and stays. And which small pieces are walls all the same."""
    pieces, count = pieces_of(thicker(thicker(ink, 1).T, 1).T)
    spans = _spans(pieces, count)
    w, d = spans[:, 2] - spans[:, 0], spans[:, 3] - spans[:, 1]
    drop = np.maximum(w, d) < 0.075 * side
    drop[0] = False
    rows = _rows_of_desks(ink, pieces, spans, side)
    drop |= rows
    amount = np.bincount(pieces.ravel(), weights=ink.ravel(), minlength=count + 1)
    alike = np.array([n > 0 and drop[n] and min(w[n], d[n]) > 6 and ((np.abs(w - w[n]) <= 2) & (np.abs(d - d[n]) <= 2)).sum() >= 5 for n in range(count + 1)])
    boxes = rows | alike & (amount < 0.5 * w * d) & (amount > 1.2 * (w + d))  # a hollow box that comes up again and again, and no T or L between two doors
    for n in np.nonzero(drop & (np.minimum(w, d) <= 0.013 * side) & (np.maximum(w, d) >= side // 55))[0]:
        x0, y0, x1, y1 = spans[n]
        piece = ink[y0:y1, x0:x1] & (pieces[y0:y1, x0:x1] == n)
        # The outline of a desk has full lines too. A piece of wall is no box that comes up again and again.
        many = ((np.abs(w - w[n]) <= 2) & (np.abs(d - d[n]) <= 2)).sum() + ((np.abs(w - d[n]) <= 2) & (np.abs(d - w[n]) <= 2)).sum()
        drop[n] = piece.mean(1 if w[n] > d[n] else 0).max() < 0.92 or many >= 5 and min(w[n], d[n]) > 6 and piece[2:-2, 2:-2].mean() < 0.4
    # Where small rooms lie beside each other, the wall between two doors is a short T or L. It is as thick as the walls and goes on where one of them stops.
    kept, small = ink & ~drop[pieces], drop.copy()
    least = side // 100
    walls = [m for m in _lines(kept, max(14, side // 55))]
    if not (walls[0].any() or walls[1].any()):
        return kept, np.zeros_like(kept)
    wall = _thickness(ink, *walls)
    for _ in range(2):  # the second time beside those that came back
        more = False
        for n in np.nonzero(drop & ~boxes & (np.maximum(w, d) >= least))[0]:
            if n == 0:
                continue
            x0, y0, x1, y1 = spans[n]
            piece = ink[y0:y1, x0:x1] & (pieces[y0:y1, x0:x1] == n)
            if any(_goes_on(piece.T if turned else piece, walls[turned].T if turned else walls[turned], (y0, x0) if turned else (x0, y0), wall, least, side) for turned in (0, 1)):
                drop[n], more = False, True
        if not more:
            break
        kept = ink & ~drop[pieces]
        walls = [m for m in _lines(kept, max(14, side // 55))]
    return kept, (small & ~drop)[pieces]


def _goes_on(piece: Mask, walls: Mask, at: Tuple[int, int], wall: float, least: int, side: int) -> bool:
    """Whether a piece has a level bar in it that is about as thick as the walls and lies in one line with a wall that is not far."""
    solid, near = np.nonzero(_longest(piece) >= least)[0], round(0.09 * side)
    if not len(solid) or solid[-1] - solid[0] > 0.02 * side:  # a wall can be two lines, but no more
        return False
    for bar in np.split(solid, np.nonzero(np.diff(solid) > 1)[0] + 1):
        row = at[1] + int(bar[len(bar) // 2])
        beside = walls[max(0, row - 1):row + 2]
        if 0.6 * wall - 0.8 <= len(bar) <= 1.7 * wall + 2 and (beside[:, max(0, at[0] - near):at[0]].any() or beside[:, at[0] + piece.shape[1]:at[0] + piece.shape[1] + near].any()):
            return True
    return False


def _short_ones(kept: Mask, lines: Mask, wall: float, side: int) -> Mask:
    """The short level lines that go on where a long one stops: the corner of a wall between two doors, drawn as two lines."""
    few = _lines(kept, max(12, side // 100))[0] & ~lines
    pieces, count = pieces_of(few)
    spans = _spans(pieces, count)
    good = np.zeros(count + 1, bool)
    for n in range(1, count + 1):
        x0, y0, x1, y1 = spans[n]
        good[n] = x1 - x0 >= side // 100 and _goes_on(pieces[y0:y1, x0:x1] == n, lines, (x0, y0), wall, side // 100, side)
    return good[pieces]


def _longest(mask: Mask) -> np.ndarray:
    """The longest run in each row."""
    longest = np.zeros(mask.shape[0], int)
    rows, starts, ends = _runs(mask)
    np.maximum.at(longest, rows, ends - starts)
    return longest


def _pairs_filled(lines: Mask, most: float) -> Mask:
    """
    A wall drawn as two lines gets solid. Seen along the columns: the space between two lines is filled when it is narrow and there is
    much more room on both sides of the pair. Steps are as narrow, but there are many of them next to each other.
    """
    rows, starts, ends = _gaps(lines.T)
    size = (ends - starts).astype(float)
    before, after = np.full(len(size), np.inf), np.full(len(size), np.inf)
    same = rows[1:] == rows[:-1]
    before[1:][same], after[:-1][same] = size[:-1][same], size[1:][same]
    keep = (size <= most) & (np.minimum(before, after) > 2.2 * size)
    return lines | _painted(lines.T.shape, rows[keep], starts[keep], ends[keep]).T


def _walls_across(across: Mask, lines: Mask, side: int, wall: float) -> Mask:
    """
    `across` (from top to bottom) without the leaves of doors and the feet of their arcs. Those stand right at the end of a wall and would look as if it ran
    into another one. They are short, go nowhere, and are thinner than a wall or very short.
    """
    rows, starts, ends = _runs(lines)
    keep = ends - starts > 0.1 * side
    long = thicker(_painted(lines.shape, rows[keep], starts[keep], ends[keep]), 2)
    pieces, count = pieces_of(across & ~long)
    if not count:
        return across
    gone = np.zeros(count + 1, bool)
    sizes = np.bincount(pieces.ravel(), minlength=count + 1)
    for n, (x0, y0, x1, y1) in enumerate(_spans(pieces, count).tolist()):
        high = y1 - y0
        if n == 0 or high > 0.09 * side or high < 1:
            continue
        ends_in_a_wall = bool(long[max(0, y0 - 1), x0:x1].any()), bool(long[min(long.shape[0] - 1, y1), x0:x1].any())
        gone[n] = ends_in_a_wall[0] != ends_in_a_wall[1] and (high < 0.022 * side or sizes[n] / high < 0.7 * wall)
    if not gone.any():
        return across
    gone[0] = True
    walls = across & ~gone[pieces]
    return walls | (thicker(walls, round(1.5 * wall) + 6) & across & long)  # with what lies inside of the other wall


def _run_into(walls: Mask, lines: Mask, reach: int) -> Mask:
    """What of the rows is at most this far from such a wall, with nothing open in between: beyond a door the next wall does not run into it."""
    at, near = np.arange(lines.shape[1]), np.zeros_like(lines)
    for back in (1, -1):
        wall, gap = (np.maximum.accumulate(np.where(m[:, ::back], at, -1), axis=1) for m in (walls, ~(lines | walls)))
        near |= ((wall > gap) & (at - wall <= reach))[:, ::back]
    return near


def _where_walls_stop(lines: Mask, across: Mask, wall: float) -> Mask:
    """The lines without the places where they run into another wall. Such a wall does not stop there, or every wall between two rooms would go on through the corridor."""
    walls = _walls_across(across, lines, max(lines.shape), wall)
    stops = lines & ~_run_into(thicker(walls, 2), lines | across, max(4, round((0.45 if wall > 14 else 1.0) * wall)))
    return stops | (thicker(stops.T, max(2, round(0.5 * wall))).T & across & ~walls)  # the leaf of a door can cover the very end of the wall


def _open_ends(lines: Mask, across: Mask, stops: Mask) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Gaps along the rows where a wall simply stops, on one side at least: (row, start, end)."""
    rows, starts, ends = _gaps(lines | across)
    width = lines.shape[1] - 1
    stops = _closed(stops, 4) | stops  # on a poor photo the end of a wall is ragged
    ok = stops[rows, np.maximum(starts - 2, 0)] | stops[rows, np.minimum(ends + 1, width)]
    return rows[ok], starts[ok], ends[ok]


def _between_two_ends(lines: Mask, across: Mask, stops: Mask, most: float) -> Mask:
    """The gaps along the rows, not longer than this, with the end of a wall on both sides, in one line: nearly always doors."""
    rows, starts, ends = _gaps(lines | across)
    width = lines.shape[1] - 1
    stops = _closed(stops, 4) | stops
    ok = stops[rows, np.maximum(starts - 2, 0)] & stops[rows, np.minimum(ends + 1, width)] & (ends - starts <= most)
    return _painted(lines.shape, rows[ok], starts[ok], ends[ok])


def _shut(lines: Mask, across: Mask, stops: Mask, most: int, wall: float, door: float = 0) -> Mask:
    """The lines with these gaps filled, up to this length. A line much thinner than the walls is only closed where it goes on: it may be the line of a measure."""
    lines = _closed(lines, 3) if wall > 14 else lines
    rows, starts, ends = _open_ends(lines, across, stops)
    if door:  # the door of a small room reaches from corner to corner. A corridor is wider
        r, s, e = _gaps(lines | across)
        few = (e - s <= 1.3 * door) & (e - s >= 0.5 * door) & (lines[r, np.maximum(s - 1, 0)] & lines[r, np.minimum(e, lines.shape[1] - 1)])
        # What is left of a short wall beside its door is no longer than it is thick: it only sticks out of the walls across, towards the one on the other side.
        both, (high, wide), by, out = lines | across, lines.shape, max(3, round(1.35 * wall)), max(3, round(0.35 * wall))
        near = (e - s <= 1.3 * door) & (e - s >= 0.5 * door) & (r >= by) & (r < high - by) & (s > out) & (e < wide - out)
        r1, s1, e1 = r[near], s[near], e[near]

        def sticks_out(a: int, b: int) -> np.ndarray:
            return np.asarray(~(both[r1 - by, s1 - a] | both[r1 + by, s1 - a] | both[r1 - by, e1 + b - 1] | both[r1 + by, e1 + b - 1]))

        stub = sticks_out(out, 3) | sticks_out(3, out)
        rows, starts, ends = np.concatenate([rows, r[few], r1[stub]]), np.concatenate([starts, s[few], s1[stub]]), np.concatenate([ends, e[few], e1[stub]])
    least = (0.3 if wall > 14 else 0.45) * wall  # walls inside an old building are thinner than the outer ones
    keep = ends - starts <= most
    filled = _painted(lines.shape, rows[keep], starts[keep], ends[keep])
    if least > 2 and filled.any():
        pieces, count = pieces_of(filled)
        spans = _spans(pieces, count)
        fine = spans[:, 3] - spans[:, 1] >= least
        both = np.array([n > 0 and bool(lines[spans[n, 1], max(0, spans[n, 0] - 1)]) and bool(lines[spans[n, 1], min(lines.shape[1] - 1, spans[n, 2])]) for n in range(count + 1)])
        filled &= (fine | both)[pieces]
    return lines | filled


def _thickness(ink: Mask, level: Mask, upright_: Mask) -> float:
    """Of the walls: measured across the lines, weighted by their length."""
    found = []
    for m, a in ((level.T, ink.T), (upright_, ink)):
        rows, starts, ends = _runs(m & a)
        found.append(ends - starts)
    all_runs = np.concatenate(found) if found else np.zeros(0)
    all_runs = all_runs[(all_runs >= 1) & (all_runs < 60)]
    return float(np.percentile(all_runs, 75)) if len(all_runs) else 2.0


def _door_widths(level: Mask, upright_: Mask, side: int, wall: float, widest: float = 0.08) -> List[int]:
    """Doors of a plan are about equally wide, so their gaps in the walls are lengths that come up again and again. The most frequent first. `widest`: as a part of the sheet."""
    widths: List[np.ndarray] = []
    for lines, across in ((level, upright_), (upright_.T, level.T)):
        rows, starts, ends = _open_ends(lines, across, _where_walls_stop(lines, across, wall))
        widths.append(ends - starts)  # one gap counts once for each pixel of the thickness of its wall
    every = np.concatenate(widths)
    lowest, highest = max(6.0, 0.008 * side, 1.2 * wall), widest * side
    every = every[(every >= lowest) & (every <= highest)]
    if len(every) < 6:
        return []
    smooth = np.convolve(np.bincount(every.astype(int), minlength=int(highest) + 4).astype(float), np.ones(5), "same")
    found: List[int] = []
    while len(found) < 3 and smooth.max() >= max(6.0, 0.015 * len(every)):
        peak = int(smooth.argmax())
        found.append(peak)
        smooth[max(0, peak - 5):peak + 6] = 0
    return found


def _rectangles(region: Mask, thin: float) -> List[Box]:
    """A room as one rectangle, or as few as cover it when it goes round corners."""
    ys, xs = np.nonzero(region)
    x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    part = region[y0:y1, x0:x1]
    cols, rows = part.mean(0) > 0.5, part.mean(1) > 0.5
    if cols.any() and rows.any():
        a, b, c, d = cols.argmax(), len(cols) - cols[::-1].argmax(), rows.argmax(), len(rows) - rows[::-1].argmax()
        inside = part[c:d, a:b].sum()
        if inside > 0.88 * (b - a) * (d - c) and inside > 0.88 * part.sum():
            return [(float(x0 + a), float(y0 + c), float(b - a), float(d - c))]
    left, found, whole = part.copy(), [], part.sum()
    while len(found) < 8 and left.sum() > 0.06 * whole:
        a, c, w, h = _largest(left)
        if min(w, h) < thin:
            break
        found.append((float(x0 + a), float(y0 + c), float(w), float(h)))
        left[c:c + h, a:a + w] = False
    return found


def _largest(mask: Mask) -> Tuple[int, int, int, int]:
    """The largest rectangle of True: (x, y, w, h)."""
    if not mask.any():
        return 0, 0, 0, 0
    # Columns that are alike side by side count as one, and a row under which everything goes on cannot be the last one of the largest.
    first = np.concatenate([[0], np.flatnonzero((mask[:, 1:] != mask[:, :-1]).any(0)) + 1])
    few, places = mask[:, first], [*first.tolist(), mask.shape[1]]
    last = np.concatenate([(few[:-1] & ~few[1:]).any(1), [True]])
    heights = np.zeros(len(first) + 1, int)
    best = (0, 0, 0, 0, 0)
    for y, row in enumerate(few):
        heights[:-1] = np.where(row, heights[:-1] + 1, 0)
        if not last[y]:
            continue
        stack: List[Tuple[int, int]] = []
        for x, h in zip(places, heights.tolist(), strict=True):
            start = x
            while stack and stack[-1][1] >= h:
                start, tall = stack.pop()
                if tall * (x - start) > best[0]:
                    best = (tall * (x - start), start, y - tall + 1, x - start, tall)
            stack.append((start, h))
    return best[1], best[2], best[3], best[4]


def _filled(region: Mask) -> Mask:
    """Without holes: what stands in a room belongs to it."""
    outside, _ = pieces_of(np.pad(~region, 1, constant_values=True))
    return outside[1:-1, 1:-1] != outside[0, 0]


def _inside_out(free: np.ndarray) -> np.ndarray:
    """The numbers of the pieces that reach the edge of the picture."""
    every = np.unique(np.concatenate([free[0], free[-1], free[:, 0], free[:, -1]]))
    return every[every > 0]


def _doors(free: np.ndarray, spans: np.ndarray, level: Mask, up: Mask) -> List[Tuple[int, int, bool, Tuple[int, int, int, int]]]:
    """
    Each closed gap: the two spaces that it parts, whether it is all there is between them, and where it is.
    `level`: closed gaps of walls from left to right, `up`: of walls from top to bottom.
    """
    found = []
    h, w = free.shape
    for mask, turned in ((level, False), (up, True)):
        pieces, count = pieces_of(mask)
        boxes = _spans(pieces, count)
        for n in range(1, count + 1):
            x0, y0, x1, y1 = (int(v) for v in boxes[n])
            long = y1 - y0 if turned else x1 - x0
            sides = []
            for far in range(2, 9):  # the wall beside the gap can be a little thicker than the gap
                x, y = (x0 + x1) // 2, (y0 + y1) // 2
                a = free[y, max(0, x0 - far)] if turned else free[max(0, y0 - far), x]
                b = free[y, min(w - 1, x1 + far - 1)] if turned else free[min(h - 1, y1 + far - 1), x]
                sides.append((int(a), int(b)))
            one = next((a for a, _ in sides if a), 0)
            two = next((b for _, b in sides if b), 0)
            if one and two and one != two:
                k = 1 if turned else 0
                shared = min(spans[one, k + 2], spans[two, k + 2]) - max(spans[one, k], spans[two, k])
                found.append((one, two, long >= 0.85 * shared, (x0, y0, x1, y1)))
    return found


def _rooms(level: Mask, up: Mask, level_shut: Mask, up_shut: Mask, ink: Mask, wall: float, door: float, side: int) -> Tuple[List[List[Box]], float, float]:
    """The closed-in spaces, how much of what the walls surround they cover, and how wide the doors between them are (0: too few)."""
    thin = max(6.0, (1.1 if wall > 14 else 1.7) * wall, 0.011 * side)
    walls = level_shut | up_shut
    tiny = max(2, min(4, round(0.5 * wall)))  # between the end of a wall and a closed door a hair may be left open
    walls = _only_the_building(walls | _closed(walls, tiny) | _closed(walls.T, tiny).T, side)
    bridges = (walls & level_shut & ~(level | up), walls & up_shut & ~(level | up))
    free, count = pieces_of(~walls)
    outside, spans = _inside_out(free), _spans(free, count)
    # What only a closed gap parts is one space: a corridor that a wall across it seemed to cut.
    for one, two, whole, (x0, y0, x1, y1) in _doors(free, spans, *bridges):
        if whole and one not in outside and two not in outside:
            walls[y0:y1, x0:x1] &= ~(bridges[0] | bridges[1])[y0:y1, x0:x1]
    free, count = pieces_of(~walls)
    outside, spans = _inside_out(free), _spans(free, count)
    # Steps: thin slices that lie on each other. They and the lines between them are one room.
    narrow = max(thin, 0.62 * door)
    slices = np.array([n for n in range(1, count + 1) if n not in outside and 2 <= min(spans[n, 2] - spans[n, 0], spans[n, 3] - spans[n, 1]) < narrow
                       and max(spans[n, 2] - spans[n, 0], spans[n, 3] - spans[n, 1]) >= (0.8 * max(door, 2 * thin) if min(spans[n, 2] - spans[n, 0], spans[n, 3] - spans[n, 1]) > 0.008 * side else max(0.8 * door, 0.011 * side))], dtype=int)
    if len(slices) >= 3:
        together = np.isin(free, slices)
        grown = thicker(thicker(together, 4).T, 4).T
        stacks, many = pieces_of(grown)
        for n in range(1, many + 1):
            here = stacks == n
            members = np.unique(free[here & together])
            ys, xs = np.nonzero(here)
            if len(members) < 3:
                continue
            # The word "Stairs", an arrow or the way of a door breaks a few steps, so the slice there is wider. It lies between the same two walls.
            near, most = max(9.0, 0.4 * door), 2.2 * max(door, thin)
            taken = np.zeros(count + 1, bool)
            taken[0], taken[members], taken[outside] = True, True, True
            a, b, c, e = spans.T
            x0, y0, x1, y1 = xs.min(), ys.min(), xs.max(), ys.max()
            climbs_up = bool(np.median((c - a)[members]) >= np.median((e - b)[members]))  # steps lie above each other or beside each other, and so do their missing ones
            while True:
                in_line = (abs(a - x0) < near) & (abs(c - x1) < near) & ((abs(b - y1) < near) | (abs(e - y0) < near)) & (e - b < most)
                in_row = (abs(b - y0) < near) & (abs(e - y1) < near) & ((abs(a - x1) < near) | (abs(c - x0) < near)) & (c - a < most)
                corner = (a > x0 - near) & (c < x1 + near) & (b > y0 - near) & (e < y1 + near)  # the first steps on one side only
                more = np.nonzero(((in_line if climbs_up else in_row) | corner) & ~taken)[0]
                if not len(more):
                    break
                m = more[0]  # one after the other: what fits beside the steps changes with each
                taken[m] = True
                x0, y0, x1, y1 = min(x0, a[m]), min(y0, b[m]), max(x1, c[m] - 1), max(y1, e[m] - 1)
                here = here.copy()
                here[y0:y1 + 1, x0:x1 + 1] = True
            ys, xs = np.nonzero(here)
            if min(np.ptp(xs), np.ptp(ys)) >= max(thin, 0.7 * door):
                walls = walls & ~(here & ~_ring(here, 5))
        free, count = pieces_of(~walls)
        outside, spans = _inside_out(free), _spans(free, count)
    doors = _doors(free, spans, *bridges)
    sizes = np.bincount(free.ravel(), minlength=count + 1)
    ys, xs = np.nonzero(walls)
    if not len(xs):
        return [], 0.0, 0.0
    left, top, right, bottom = xs.min(), ys.min(), xs.max(), ys.max()
    found: List[Tuple[int, List[Box]]] = []
    enough = [n for n in np.nonzero(sizes >= (thin * 1.5) ** 2)[0] if n and n not in outside]
    # How deep a room of this plan is, half of the space lies in deeper ones.
    depth = np.minimum(spans[:, 2] - spans[:, 0], spans[:, 3] - spans[:, 1])
    by_depth = sorted(enough, key=lambda n: depth[n])
    usual_depth = depth[by_depth[int(np.searchsorted(np.cumsum(sizes[by_depth]), sizes[by_depth].sum() / 2))]] if by_depth else 0
    for n in enough:
        x0, y0, x1, y1 = spans[n]
        region = _filled(free[y0:y1, x0:x1] == n)
        # What goes around rooms and is much wider than a corridor is the paper between the plan and its frame.
        around = sum(int(sizes[m]) for m in enough if m != n and x0 <= spans[m, 0] and y0 <= spans[m, 1] and spans[m, 2] <= x1 and spans[m, 3] <= y1 and region[(spans[m, 1] + spans[m, 3]) // 2 - y0, (spans[m, 0] + spans[m, 2]) // 2 - x0])
        if around > 0.25 * sizes[n]:
            continue
        # Between the outer wall and the line with its length there is a long strip at the very edge too, but no door leads into it, and it is narrow beside the
        # rooms. A room as deep as the others is one, also when its door leads outside or was not drawn: in a plan of two rooms both go from edge to edge.
        entered = any(n in (one, two) and one not in outside and two not in outside for one, two, _, _ in doors)
        if not entered and depth[n] < 0.4 * usual_depth and max((x1 - x0) / (right - left + 1), (y1 - y0) / (bottom - top + 1)) > 0.55 and min(x0 - left, y0 - top, right - x1, bottom - y1) < 2 * wall + 6:
            continue
        # A window niche, a basin, a cupboard: small, and nobody can go in.
        to_the_open = any(n in (one, two) and not whole and max(c - a, e - b) > 0.6 * door for one, two, whole, (a, b, c, e) in doors)  # an open corridor, or outside
        if door and not entered and (sizes[n] < (2.5 if to_the_open else 5) * door * door or min(x1 - x0, y1 - y0) < 1.1 * door):
            continue
        boxes = [(x + x0, y + y0, w, h) for x, y, w, h in _rectangles(region, thin)]
        boxes = [b for b in boxes if min(b[2], b[3]) >= thin]
        if boxes:
            found.append((int(n), boxes))
    # A porch, or the space between a wall and the line of a measure: only a fine line parts it from the paper, but the building has thick walls.
    # What is left out belongs to the paper then, and the next one may show.
    for _ in range(4):
        faces = {n: _outer_wall(free, outside, spans[n], wall) for n, _ in found}
        solid = [t for share, t in faces.values() if share > 0.1]
        usual = float(np.percentile(solid, 80)) if len(solid) >= 3 else 0.0
        no_room = [n for n, (share, t) in faces.items() if share >= 0.2 and t < 0.4 * usual]
        if usual < 6 or not no_room or len(no_room) > 0.6 * len(found):
            break
        outside = np.concatenate([outside, no_room])
        found = [(n, room) for n, room in found if n not in no_room]
    covered = sum(b[2] * b[3] for _, room in found for b in room)
    rooms = {n for n, _ in found}
    widest: Dict[int, int] = {}  # of each room: its door, and not a hole that a pattern or a letter left in a wall
    for one, two, whole, (x0, y0, x1, y1) in doors:
        for n in {one, two} & rooms if not whole else ():
            widest[n] = max(widest.get(n, 0), x1 - x0, y1 - y0)
    wide = list(widest.values())
    return [room for _, room in found], covered / ((right - left + 1) * (bottom - top + 1)), float(np.median(wide)) if len(wide) >= 3 else 0.0


def _outer_wall(free: np.ndarray, outside: np.ndarray, box: np.ndarray, wall: float) -> Tuple[float, float]:
    """How much of the way around a room faces the paper outside, and how thick what lies between is there."""
    x0, y0, x1, y1 = (int(v) for v in box)
    far, seen, out = round(6 * wall) + 8, 0, []
    is_out = np.zeros(int(free.max()) + 1, bool)
    is_out[outside] = True
    for k in range(4):
        line = free if k < 2 else free.T
        a, b, near = ((x0, x1, y0) if k == 0 else (x0, x1, y1 - 1)) if k < 2 else ((y0, y1, x0) if k == 2 else (y0, y1, x1 - 1))
        for at in np.linspace(a + 0.1 * (b - a), b - 0.1 * (b - a), 16).astype(int):
            way = line[max(0, near - far):near + 1, at][::-1] if k % 2 == 0 else line[near:near + far + 1, at]
            seen += 1
            wall_from = np.nonzero(way == 0)[0]
            if len(wall_from):
                beyond = np.nonzero(way[wall_from[0]:])[0]
                if len(beyond) and is_out[way[wall_from[0] + beyond[0]]]:
                    out.append(int(beyond[0]))
    return (len(out) / seen, float(np.median(out))) if out else (0.0, 0.0)


def _spans(free: np.ndarray, count: int) -> np.ndarray:
    """For each number the box around it: x0, y0, x1, y1."""
    h, w = free.shape
    out = np.zeros((count + 1, 4), int)
    out[:, 0], out[:, 1] = w, h
    rows, starts, ends = _runs(free > 0)
    numbers = free[rows, starts]  # a run of free pixels in a row belongs to one piece only
    np.minimum.at(out[:, 0], numbers, starts)
    np.minimum.at(out[:, 1], numbers, rows)
    np.maximum.at(out[:, 2], numbers, ends)
    np.maximum.at(out[:, 3], numbers, rows + 1)
    return out


def _ring(mask: Mask, by: int) -> Mask:
    """The outermost pixels of a shape."""
    inner = ~thicker(thicker(~np.pad(mask, by), by).T, by).T
    return mask & ~inner[by:-by, by:-by]


class _Crumbs(Exception):
    """The rules find far more rooms than the net: they take furniture for walls, and going on would only cost time."""


def find(picture: Grey, is_flat: bool = False) -> List[Found]:
    """Each plan on the sheet. `is_flat`: made by a program, so there is no table, shadow or crooked paper."""
    big = fitted(picture, BIG) if max(picture.shape) > BIG else picture
    if not is_flat:
        big = upright(flattened(big))
    zoom = big.shape[1] / picture.shape[1]
    by_net = None if is_flat else by_the_net(big)
    whole = (0, 0, big.shape[1], big.shape[0])
    shadow = not is_flat and bool((_light(big[::4, ::4]) < 0.75).any())
    looks: Dict[str, List[Found]] = {}
    begun = time.monotonic()

    def look(way: str) -> List[Found]:
        if way not in looks:
            found = _look(big, whole, 0, way=way)
            looks[way] = _with_shadows(found, _look(big, whole, 0, True, way)) if shadow and way in ("", "soft") else found
        return looks[way]

    def rules_are_right(net: List[Found]) -> bool:
        try:
            looks["most"] = _look(big, whole, 0, way="most", most=MANY_MORE * sum(len(one.rooms) for one in net) + 4)
        except _Crumbs:
            return False
        return _net_sees_the_same(net, looks["most"]) or _nothing_is_left(looks["most"])

    if by_net and not rules_are_right(by_net):
        found = by_net
    elif (clear := _within_filled_walls(big, whole, look("" if is_flat else "most"))) is not None:
        found = clear
    elif is_flat or _has_no_grain(picture) and _same(look(""), look("most")):  # two looks at a clean picture that see the same are enough
        found = look("")
    else:
        three: List[List[Found]] = []
        for way in ("most", "soft", "finer"):
            three.append(look(way))
            if time.monotonic() - begun > ENOUGH * len(three) / (len(three) + 1):  # a large sheet with several plans: what was seen so far has to do
                break
        found = _agreed(three)
    return [one._replace(place=(one.place[0] / zoom, one.place[1] / zoom, one.place[2] * zoom)) for one in found]


def by_the_net(big: Grey) -> Optional[List[Found]]:
    """The same, from what our own net sees (backend/wall_model.py). None: it is not there, it sees no building with rooms, or it is in doubt about most of the sheet."""
    seen = wall_model.look(big)
    if seen is None or seen.count < 2 or seen.doubt > DOUBT:
        return None
    found = []
    for n in range(1, int(seen.building.max()) + 1):
        here = seen.building == n
        numbers = [int(k) for k in np.unique(seen.inner[here]) if k >= 0]
        if not numbers:
            continue
        ys, xs = np.nonzero(here)
        margin = 0.06 * max(big.shape)
        alone = int(seen.building.max()) == 1
        x0, y0, x1, y1 = (0, 0, big.shape[1], big.shape[0]) if alone else (max(0, int(xs.min() - margin)), max(0, int(ys.min() - margin)), min(big.shape[1], int(xs.max() + margin)), min(big.shape[0], int(ys.max() + margin)))
        own = big[y0:y1, x0:x1]
        picture = fitted(own)
        zoom = picture.shape[1] / own.shape[1]
        rooms, kept = [], []
        for k in numbers:
            boxes = _rectangles(_filled(seen.inner[y0:y1, x0:x1] == k), max(3.0, 0.8 * seen.wall))
            if boxes:
                rooms.append([(x * zoom, y * zoom, w * zoom, d * zoom) for x, y, w, d in boxes])
                kept.append(k)
        openings = [(o.kind, (o.a[0] - x0) * zoom, (o.a[1] - y0) * zoom, (o.b[0] - x0) * zoom, (o.b[1] - y0) * zoom, round(o.sure, 2)) for o in seen.openings if set(o.between) & set(kept)]
        doors = sorted(max(abs(o[3] - o[1]), abs(o[4] - o[2])) for o in openings if o[0] == wall_model.DOOR and o[5] > 0.6)
        stairs = [((x - x0) * zoom, (y - y0) * zoom, w * zoom, d * zoom) for x, y, w, d in seen.stairs if here[min(int(y + d / 2), here.shape[0] - 1), min(int(x + w / 2), here.shape[1] - 1)]]
        fine = fitted(own, min(FINE, max(own.shape))) if max(own.shape) > 1.2 * SIDE else own if max(own.shape) < SIDE else None  # letters of a small picture are not enlarged twice
        found.append(Found(picture, rooms, seen.wall * zoom, doors[len(doors) // 2] if doors else 0.0, (float(x0), float(y0), zoom), fine, None, openings, stairs, [seen.things[k] for k in kept]))
    return found if sum(len(one.rooms) for one in found) > 1 else None


def _within_filled_walls(big: Grey, whole: Tuple[int, int, int, int], usual: List[Found]) -> Optional[List[Found]]:
    """
    An architect's plan has filled walls and, between them, a hundred thin lines: measures, furniture, tiles. The usual look takes those for walls and finds crumbs.
    Then only the filled walls count. Whether it is so is told by the names of the rooms: crumbs have none. None: the usual look is the better one, or there are no names to
    tell it, or the walls of this plan are not filled.
    """
    many = sum(len(one.rooms) for one in usual)
    if many < 12 or (walls := only_walls(big)) is None:
        return None
    found = _look(walls, whole, 0)
    clear = sum(len(one.rooms) for one in found)
    if clear < 5 or many < 2 * clear or float(np.mean([_at_walls(walls, one, room) < 0.6 for one in usual for room in one.rooms])) < 0.3:
        return None
    seen = words(big)
    if _named(found, seen) < 1.3 * _named(usual, seen) + 0.05:
        return None
    return [_on(big, one)._replace(words=[s._replace(x=(s.x - x) * by, y=(s.y - y) * by, w=s.w * by, h=s.h * by) for s in seen]) for one in found for x, y, by in [one.place]]


def _named(found: List[Found], seen: List[Seen]) -> float:
    """How well rooms and names belong together: 1 when each room has one name and each name its room."""
    from backend.plan_labels import labels
    from backend.plan_reading import understood
    names = labels(seen, lambda said: understood(said).kind)
    inside = []
    for one in found:
        x0, y0, by = one.place
        for room in one.rooms:
            inside.append(sum(any(x <= (s.x - x0) * by <= x + w and y <= (s.y - y0) * by <= y + d for x, y, w, d in room) for s in names))
    return 2 * sum(n == 1 for n in inside) / max(1, len(inside) + len(names))


def _at_walls(walls: Grey, one: Found, room: List[Box]) -> float:
    """How much of the edge of a room lies on a filled wall: nearly all of it for a room, and little for the space between two measures."""
    x0, y0, by = one.place
    near = round(0.6 * one.wall / by) + 3
    edge = hit = 0
    for x, y, w, d in room:
        left, top, right, low = (round(v) for v in (x / by + x0, y / by + y0, (x + w) / by + x0, (y + d) / by + y0))
        for strip, across in ((walls[max(0, top - near):top + near, left:right], 0), (walls[max(0, low - near):low + near, left:right], 0),
                              (walls[top:low, max(0, left - near):left + near], 1), (walls[top:low, max(0, right - near):right + near], 1)):
            if strip.size:
                there = (strip < 128).any(across)
                edge, hit = edge + len(there), hit + int(there.sum())
    return hit / max(1, edge)


def _on(big: Grey, one: Found) -> Found:
    """What was found in the clean picture of the walls, with the real picture under it."""
    x, y, by = one.place
    h, w = one.picture.shape
    own = big[round(y):round(y + h / by), round(x):round(x + w / by)]
    return one._replace(picture=resized(own, w, h), fine=fitted(own, min(FINE, max(own.shape))) if max(own.shape) > 1.2 * SIDE else None)


def _has_no_grain(picture: Grey) -> bool:
    """Drawn by a program and never on paper: nearly all of the sheet has one and the same colour."""
    count = np.bincount(picture[::2, ::2].astype(np.uint8).ravel(), minlength=256)
    most = int(count.argmax())
    return bool(count[max(0, most - 2):most + 3].sum() > 0.6 * count.sum())


def _in_the_picture(plans: List[Found]) -> List[List[Box]]:
    """All rooms of all plans, in the pixels of the whole picture."""
    return [[((x / p.place[2]) + p.place[0], (y / p.place[2]) + p.place[1], w / p.place[2], h / p.place[2]) for x, y, w, h in room] for p in plans for room in p.rooms]


def _net_sees_the_same(by_net: List[Found], by_rules: List[Found]) -> bool:
    """
    Whether the drawing is so tidy that the rules can be trusted: then they see every line, also where the net is not sure. What the net takes for one room may be two or three
    of theirs, if these fill it. On 32 invented drawings both ways were equally good, on 40 real plans the net was three times as good: so nearly all of it must fit.
    """
    one, two = _in_the_picture(by_net), _in_the_picture(by_rules)
    if not one or not two:
        return False
    seen = [any(_alike(a, b) > 0.6 for a in one) for b in two]
    met = 0
    for a in one:
        inside = [n for n, b in enumerate(two) if (share := sum(_shared(p, q) for p in a for q in b)) > 0.85 * _size(b) and share > 0.12 * _size(a)]
        parts = 2 <= len(inside) <= 3 and sum(_size(two[n]) for n in inside) > 0.8 * _size(a)
        for n in inside if parts else ():
            seen[n] = True
        met += parts or any(_alike(a, b) > 0.6 for b in two)
    return sum(seen) >= 0.85 * len(two) and met >= 0.5 * len(one)


def _nothing_is_left(by_rules: List[Found]) -> bool:
    """
    Whether every line of the drawing is the wall of a room that the rules have found. So it is on a bare sketch, which the net knows least: of 48 sketches by hand the rules read
    all, the net 28, and every one was explained to 100 %. Furniture, doors and words leave something over: of 32 invented drawings at most 93 % was explained, of 40 real plans 85 %.
    """
    there = ink_here = 0
    for one in by_rules:
        ink = ink_of(one.picture) > 0
        edge = np.zeros(ink.shape, np.uint8)
        half, near = one.wall / 2, round(max(4.0, 1.2 * one.wall))
        for room in one.rooms:
            filled = np.zeros(ink.shape, np.uint8)
            for x, y, w, d in room:
                cv2.rectangle(filled, (round(x - half), round(y - half)), (round(x + w + half), round(y + d + half)), 1, -1)
            lines, _ = cv2.findContours(filled, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            cv2.drawContours(edge, lines, -1, 1, 2 * near + 1)
        there += int((ink & (edge > 0)).sum())
        ink_here += int(ink.sum())
    return there > 0.97 * ink_here > 0


def _same(one: List[Found], two: List[Found]) -> bool:
    """Whether two looks see the same plans with the same rooms."""
    def rooms(plan: Found) -> List[List[Box]]:
        x0, y0, zoom = plan.place
        return [[(x / zoom + x0, y / zoom + y0, w / zoom, h / zoom) for x, y, w, h in room] for room in plan.rooms]

    return len(one) == len(two) and all(len(a.rooms) == len(b.rooms) and all(any(_alike(room, other) > 0.6 for other in rooms(b)) for room in rooms(a)) for a, b in zip(one, two, strict=True))


def _agreed(looks: List[List[Found]]) -> List[Found]:
    """A picture is looked at in three ways, and each of them goes wrong in another place. What most of them see comes first, then what one alone sees where nothing is yet."""
    count = sorted(len(look) for look in looks)[len(looks) // 2]
    looks = [look for look in looks if len(look) == count]
    plans = []
    for base in looks[min(1, len(looks) - 1)]:
        x0, y0, zoom = base.place
        h, w = (n / zoom for n in base.picture.shape)
        seen: List[Tuple[int, List[List[Box]]]] = []  # which look saw it first, and how each of them saw it
        for n, look in enumerate(looks):
            here = max(look, key=lambda f: _shared((x0, y0, w, h), (f.place[0], f.place[1], f.picture.shape[1] / f.place[2], f.picture.shape[0] / f.place[2])))
            by = zoom / here.place[2]
            rooms = [[(x * by + (here.place[0] - x0) * zoom, y * by + (here.place[1] - y0) * zoom, a * by, b * by) for x, y, a, b in room] for room in here.rooms]
            before = list(seen)
            for room in rooms:
                like = [(_alike(room, one[1][0]), k) for k, one in enumerate(before)]
                if like and max(like)[0] > 0.6:
                    seen[max(like)[1]][1].append(room)
                else:
                    seen.append((n, [room]))
        middle = [(-len(ways), n, sorted(ways, key=_size)[len(ways) // 2]) for n, ways in seen]
        kept: List[List[Box]] = []
        for _, _, room in sorted(middle, key=lambda m: (m[0], m[1], -_size(m[2]))):
            if sum(_shared(a, b) for a in room for other in kept for b in other) < 0.25 * _size(room):
                kept.append(room)
        plans.append(base._replace(rooms=kept))
    return plans


def _size(room: List[Box]) -> float:
    return sum(b[2] * b[3] for b in room)


def _alike(one: List[Box], two: List[Box]) -> float:
    """What they share, divided by what they take up together."""
    both = sum(_shared(a, b) for a in one for b in two)
    return both / max(1e-6, _size(one) + _size(two) - both)


def _with_shadows(found: List[Found], again: List[Found]) -> List[Found]:
    """With the rooms that only the second look has found, in the dark part of the photo and where the first one saw nothing."""
    if len(found) != len(again) or any(a.place != b.place or a.picture.shape != b.picture.shape for a, b in zip(found, again, strict=True)):
        return found
    both = []
    for one, more in zip(found, again, strict=True):
        light, rooms = _light(one.picture), list(one.rooms)
        least = 0.02 * max(one.picture.shape)
        for room in more.rooms:
            size = sum(b[2] * b[3] for b in room)
            dark = np.mean([light[int(b[1]):int(b[1] + b[3]) + 1, int(b[0]):int(b[0] + b[2]) + 1].mean() for b in room]) < 0.8
            if dark and len(room) == 1 and min(room[0][2:]) > least and sum(_shared(a, b) for a in room for r in one.rooms for b in r) < 0.1 * size:
                rooms.append(room)
        # The wall between two rooms was too faint for the first look: the second one sees rooms that fill the same place, side by side.
        for room in one.rooms:
            whole = sum(b[2] * b[3] for b in room)
            parts = [r[0] for r in more.rooms if len(r) == 1 and sum(_shared(r[0], b) for b in room) > 0.88 * r[0][2] * r[0][3]]
            if len(parts) < 2 or len(parts) < len(room) or sum(p[2] * p[3] for p in parts) < 0.8 * whole or min(min(p[2:]) for p in parts) < 2 * least:
                continue
            x, y = min(b[0] for b in room), min(b[1] for b in room)
            x1, y1 = max(b[0] + b[2] for b in room), max(b[1] + b[3] for b in room)
            if max(x1 - x, y1 - y) < 6 * min(x1 - x, y1 - y) and light[int(y):int(y1) + 1, int(x):int(x1) + 1].min() < 0.8:
                rooms = [r for r in rooms if r != room] + [[p] for p in parts]
        both.append(one._replace(rooms=rooms))
    return both


def _is_a_title(rooms: List[List[Box]], lines: Mask) -> bool:
    """The boxes for the project, the date and the scale beside a plan: at least three as wide as each other in one column, and no door in any of them."""
    boxes = [room[0] for room in rooms if len(room) == 1]
    if len(boxes) < 3 or len(boxes) != len(rooms):
        return False
    lefts, widths = [b[0] for b in boxes], [b[2] for b in boxes]
    if max(lefts) - min(lefts) > 0.06 * max(widths) or max(widths) - min(widths) > 0.06 * max(widths):
        return False
    closed = []
    for x, y, w, d in boxes:
        x0, y0, x1, y1, r = int(x), int(y), int(x + w), int(y + d), 9
        closed += [lines[max(0, y0 - r):y0 + r, x0:x1].any(0).mean(), lines[max(0, y1 - r):y1 + r, x0:x1].any(0).mean(), lines[y0:y1, max(0, x0 - r):x0 + r].any(1).mean(), lines[y0:y1, max(0, x1 - r):x1 + r].any(1).mean()]
    return sum(c > 0.95 for c in closed) >= 0.9 * len(closed)


def _look(big: Grey, box: Tuple[int, int, int, int], deep: int, in_shadow: bool = False, way: str = "", most: float = math.inf) -> List[Found]:
    """The plans in this part of the picture. What fills only a part of it is looked at again, larger. With more than `most` rooms it stops and raises _Crumbs."""
    seen = fitted(big[box[1]:box[3], box[0]:box[2]], FINER if way == "finer" else SIDE)
    zoom = seen.shape[1] / (box[2] - box[0])

    def part_of_big(x0: float, y0: float, x1: float, y1: float) -> Tuple[int, int, int, int]:
        return max(box[0], int(box[0] + x0 / zoom)), max(box[1], int(box[1] + y0 / zoom)), min(box[2], int(box[0] + x1 / zoom) + 1), min(box[3], int(box[1] + y1 / zoom) + 1)

    side = max(seen.shape)
    ink = ink_of(seen, in_shadow, way)
    kept, short = _without_things(ink, side)
    level, up = _lines(kept, max(14, side // 55))
    if short.any():  # only there short lines count: elsewhere they are the leaves of doors
        level, up = (long | few & short for long, few in zip((level, up), _lines(kept, max(12, side // 100)), strict=True))
    thick = _thickness(ink, level, up) if level.any() or up.any() else 0.0
    if thick:
        level, up = level | _short_ones(kept, level, thick, side), up | _short_ones(kept.T, up.T, thick, side).T
    framed = _inside_the_frame(level | up)
    if framed is None and not deep:
        framed = _inside_the_frame(_faint_lines(seen, side))
    if framed is None and deep < 2:
        framed = _on_its_ground(seen)
    if framed is not None:
        x0, y0, x1, y1 = framed
        if deep < 6:
            return _look(big, part_of_big(x0, y0, x1, y1), deep + 1, in_shadow, way, most)
        level, up = level.copy(), up.copy()
        for lines in (level, up):
            lines[:y0], lines[y1:], lines[:, :x0], lines[:, x1:] = False, False, False, False
    rooms, wall, door = _all_rooms(level, up, ink, side, most)
    rooms = _with_open_doors(rooms, wall, door)
    parts = _own_plans(rooms, level | up, door)  # before the corridors: what lies between two plans looks like one
    if len(parts) > 1:
        plans = [(x0, y0, x1, y1) for x0, y0, x1, y1 in parts if not _is_a_title([r for r in rooms if x0 <= r[0][0] + r[0][2] / 2 <= x1 and y0 <= r[0][1] + r[0][3] / 2 <= y1], level | up)]
        if len(plans) == 1 and deep < 6:
            return _look(big, part_of_big(*plans[0]), deep + 1, in_shadow, way, most)
        parts = plans or parts
    if len(parts) > 1 and deep < 6:
        return [found for part in parts for found in _look(big, part_of_big(*part), deep + 1, in_shadow, way, most)]
    if len(rooms) > 3:
        walls = _pairs_filled(level, 0.0135 * side) | _pairs_filled(up.T, 0.0135 * side).T
        rooms = _inside_the_building(rooms, walls, wall)
        rooms = _inside_the_building(_with_stairs(rooms, ink, level | up, wall, side), walls, wall, rooms)  # the steps in front of the door are no stairs
        rooms = _with_what_is_left(rooms, walls, wall, door)
        rooms = _without_scraps(_both_halves(_without_crumbs(_one_room_in_two(rooms, seen, ink, wall, side), seen, wall, side), seen, walls, wall, side), wall, side)
    own = big[box[1]:box[3], box[0]:box[2]]
    fine = fitted(own, min(FINE, max(own.shape))) if max(own.shape) > 1.2 * SIDE else None
    return [Found(seen, _once_each(_with_corridors(rooms, level | up, wall, door, side)), wall, door, (float(box[0]), float(box[1]), zoom), fine)]


def _all_rooms(level: Mask, up: Mask, ink: Mask, side: int, most: float = math.inf) -> Tuple[List[List[Box]], float, float]:
    """(rooms, thickness of the walls, width of the doors)"""
    level = level & ~_blurred_words(level, up, side)
    level, up = _pairs_filled(level, 0.0135 * side), _pairs_filled(up.T, 0.0135 * side).T
    wall = _thickness(ink | level | up, level, up)
    measures = _measures(level | up, ink, side, wall)
    level, up = level & ~measures, up & ~measures
    usual = _rooms_with(level, up, ink, side, wall, _door_widths(level, up, side, wall), most)
    if len(usual[0]) > 1:
        return usual
    # Nothing or one space: a small building on a large sheet, in which a door is a tenth of the whole length and more.
    small = _rooms_with(level, up, ink, side, wall, _door_widths(level, up, side, wall, 0.2))
    return small if 1 < len(small[0]) <= 6 else usual


def _with_open_doors(rooms: List[List[Box]], wall: float, door: float) -> List[List[Box]]:
    """Two rooms that only an open door joins, close to the corner of both: they lie beside each other and share no more than about a door, and each goes on beyond it on another side."""
    found: List[List[Box]] = []
    for room in rooms:
        groups = [[b] for b in room]
        for one, two in itertools.combinations(room, 2):
            (x, y, w, d), (a, b, c, e) = one, two
            for (p, q, r, s), (t, u) in (((y, d, b, e), (min(w, c), max(x, a) - min(x + w, a + c))), ((x, w, a, c), (min(d, e), max(y, b) - min(y + d, b + e)))):
                share = min(p + q, r + s) - max(p, r)
                if not -2 <= u <= 1.6 * wall or share < 4:
                    continue
                apart = door and share < 1.9 * door and share < 0.62 * min(q, s) and t > 1.5 * door and (p < r - 0.5 * wall) == (p + q < r + s - 0.5 * wall)
                if not apart:
                    mine, theirs = next(g for g in groups if one in g), next(g for g in groups if two in g)
                    if mine is not theirs:
                        groups.remove(theirs)
                        mine.extend(theirs)
        found.extend(groups)
    return found


def _blurred_words(level: Mask, up: Mask, side: int) -> Mask:
    """
    On a poor photo a word is one dark bar, and becomes a wall when a gap beside it is closed. It is short, touches nothing, and no wall goes on in the
    same line: a piece of wall between two doors has other pieces to its left or right.
    """
    pieces, count = pieces_of(thicker(thicker(level | up, 1).T, 1).T)
    spans = _spans(pieces, count)
    w, d = spans[:, 2] - spans[:, 0], spans[:, 3] - spans[:, 1]
    drop = (w > 0.011 * side) & (w < 0.09 * side) & (d < 0.021 * side) & (w > 1.6 * d) & (d > 4)
    drop[0] = False
    walls, reach = level & ~up & ~drop[pieces], round(0.09 * side)  # not the wall that stands across beside it
    for n in np.nonzero(drop)[0]:
        x0, y0, x1, y1 = spans[n]
        rows = slice(max(0, y0 - 1), y1 + 1)
        for beside, across in ((walls[rows, max(0, x0 - reach):x0][:, ::-1], up[rows, max(0, x0 - reach):x0][:, ::-1]), (walls[rows, x1:x1 + reach], up[rows, x1:x1 + reach])):
            there = across.mean(0) > 0.8  # a wall across: what goes on behind it is another one
            until = int(there.argmax()) if there.any() else beside.shape[1]
            if until and beside[:, :until].sum(1).max() > 0.012 * side:
                drop[n] = False
    return drop[pieces]


def _measures(lines: Mask, ink: Mask, side: int, wall: float) -> Mask:
    """Lines with the length of the building, beside it: long, flat and thin, with a tick at each end. A gap closed between such a line and a wall makes a room of the air in between."""
    pieces, count = pieces_of(thicker(thicker(lines, 1).T, 1).T)
    spans = _spans(pieces, count)
    w, d = spans[:, 2] - spans[:, 0], spans[:, 3] - spans[:, 1]
    amount = np.bincount(pieces.ravel(), weights=(ink & lines).ravel(), minlength=count + 1)
    long, flat = np.maximum(w, d), np.minimum(w, d)
    fine = amount <= max(4.0, 0.7 * wall) * long
    flat_enough = (flat <= 0.06 * side) | (flat <= 0.1 * long) & fine  # of a small building the ticks are as long as elsewhere
    drop, building = np.zeros(count + 1, bool), ~flat_enough & (np.arange(count + 1) > 0)
    if building.any():
        x0, y0, x1, y1 = spans[building, 0].min(), spans[building, 1].min(), spans[building, 2].max(), spans[building, 3].max()
        beside = (spans[:, 3] <= y0 + 2) | (spans[:, 1] >= y1 - 2) | (spans[:, 2] <= x0 + 2) | (spans[:, 0] >= x1 - 2)
        drop = beside & flat_enough & (long > 0.1 * side) & fine
        drop[0] = False
    return drop[pieces]


def _loose(lines: Mask, wall: float, door: float) -> Mask:
    """
    What stands alone in a room and is no larger than a word: closed like a door, the gaps beside it would cut the room into pieces. A piece of wall between two doors
    stands alone too. It is as thick as the walls, without holes, and has walls on both of its sides.
    """
    pieces, count = pieces_of(thicker(thicker(lines, 1).T, 1).T)
    spans = _spans(pieces, count)
    w, d = spans[:, 2] - spans[:, 0], spans[:, 3] - spans[:, 1]
    small = (np.maximum(w, d) < 4.5 * door) & (np.minimum(w, d) < 0.85 * door)
    small[0] = False
    rest, drop, reach = lines & ~small[pieces], np.zeros(count + 1, bool), int(1.7 * door)
    for n in np.nonzero(small)[0]:
        x0, y0, x1, y1 = (int(v) for v in spans[n])
        near = max(4, round(0.6 * wall))
        if rest[max(0, y0 - near):y1 + near, max(0, x0 - near):x1 + near].any():  # a hair away from a wall: what is left of one beside a door
            continue
        full = float((pieces[y0:y1, x0:x1] == n)[1:-1, 1:-1].mean()) if min(w[n], d[n]) > 2 else 1.0
        beside = bool(rest[y0:y1, max(0, x0 - reach):x0].any(0).any()) and bool(rest[y0:y1, x1:x1 + reach].any(0).any())
        above = bool(rest[max(0, y0 - reach):y0, x0:x1].any()) and bool(rest[y1:y1 + reach, x0:x1].any())
        drop[n] = not (full > 0.85 and 0.55 * wall < min(w[n], d[n]) < 1.6 * wall + 4 and (beside and w[n] >= 0.8 * d[n] or above and d[n] >= 0.8 * w[n]))
    return drop[pieces]


def _leaves(lines: Mask, across: Mask, wall: float, door: float) -> Mask:
    """
    Open doors: a line about as long as a door is wide that stands on a wall right beside an opening and ends in the room. In a small room the way from there to the
    wall behind it is no longer than a door, and would be closed like one.
    """
    alone = lines & ~thicker(across, 1)
    pieces, count = pieces_of(alone)
    spans = _spans(pieces, count)
    w, d = spans[:, 2] - spans[:, 0], spans[:, 3] - spans[:, 1]
    drop = np.zeros(count + 1, bool)
    both, (high, wide), near = lines | across, lines.shape, int(max(3, 0.3 * wall))
    for n in np.nonzero((d > 0.5 * door) & (d < 1.35 * door) & (w <= 0.7 * wall))[0]:
        x0, y0, x1, y1 = (int(v) for v in spans[n]) if n else (0, 0, 0, 0)
        above, below = (bool(across[max(0, a):b, max(0, x0 - 2):x1 + 2].any()) for a, b in ((y0 - 4, y0 + 1), (y1 - 1, y1 + 4)))
        if not n or above == below or both[y1 + 1:y1 + 1 + near, x0:x1].any() and above or both[max(0, y0 - 1 - near):max(0, y0 - 1), x0:x1].any() and below:
            continue
        beyond = alone[y1 + 1:int(y1 + 1.8 * door), x0:x1] if above else alone[max(0, int(y0 - 1.8 * door)):max(0, y0 - 1), x0:x1]
        behind = alone[max(0, int(y0 - 1.8 * wall - 6)):max(0, int(y0 - 1.2 * wall - 1)), x0:x1] if above else alone[int(y1 + 1.2 * wall + 1):int(y1 + 1.8 * wall + 7), x0:x1]
        if beyond.any(1).sum() > 0.25 * door or behind.any(1).sum() > 3:  # a wall with a door of its own goes on there, or a line that crosses another one
            continue
        foot = slice(max(0, int(y0 - 0.75 * wall)), max(1, y0 - 2)) if above else slice(min(high - 1, y1 + 2), int(y1 + 0.75 * wall) + 1)
        for along in (both[foot, x0:min(wide, int(x1 + 2.2 * door))].mean(0), both[foot, max(0, int(x0 - 2.2 * door)):x1].mean(0)[::-1]):
            open_ = along < 0.34
            begin = int(open_[:int(x1 - x0 + wall)].argmax()) if open_[:int(x1 - x0 + wall)].any() else -1
            if begin >= 0:
                length = int((~open_[begin:]).argmax()) if (~open_[begin:]).any() else 0
                drop[n] |= 0.5 * door < length < 1.6 * door
    return drop[pieces]


def _rooms_with(level: Mask, up: Mask, ink: Mask, side: int, wall: float, doors: List[int], enough: float = math.inf) -> Tuple[List[List[Box]], float, float]:
    if doors:
        things = _furniture(level | up, doors[0])
        things |= _loose((level | up) & ~things, wall, min(doors[0], 0.06 * side))
        level, up = level & ~things, up & ~things
    stops = _where_walls_stop(level, up, wall), _where_walls_stop(up.T, level.T, wall)
    bare = (level & ~_leaves(level.T, up.T, wall, doors[0]).T, up & ~_leaves(up, level, wall, doors[0])) if doors else (level, up)
    usual = 1.35 * max(door for door in doors if door == doors[0] or 3 * wall <= door <= 1.8 * doors[0]) if doors else 0.0  # an open doorway looks wider than a door, and the gaps of a shaky hand are narrow
    sure = _between_two_ends(bare[0], up, stops[0] & bare[0], usual) | _between_two_ends(bare[1].T, level.T, stops[1] & bare[1].T, usual).T
    best: Tuple[float, List[List[Box]], float] = (-1.0, [], 0.0)
    for door in doors or [0]:
        for factor in (1.2, 1.6, 2.1) if door else (1.0,):
            most = max(3, round(door * factor))
            shut = level | _shut(bare[0], up, stops[0] & bare[0], most, wall, door), up | _shut(bare[1].T, level.T, stops[1] & bare[1].T, most, wall, door).T
            rooms, share, wide = _rooms(level, up, *shut, ink, wall, door, side)
            if len(rooms) > enough:
                raise _Crumbs
            sizes = np.array([sum(b[2] * b[3] for b in r) for r in rooms] or [0.0])
            part = sizes / max(1.0, sizes.sum())
            single = part[[len(r) == 1 for r in rooms] or [False]].sum()  # what goes round corners is mostly several rooms with an open door between them
            closed = (shut[0] | shut[1]) & ~(level | up)
            # Every gap that is closed has to be worth it, but the one between two ends of a wall in one line, as wide as a door, is better closed than open: with long ones everything can be closed, also what is open. And one single room is no building.
            # And where one space takes nearly everything, doors are still open: the stairs were closed in, and all the other rooms run into each other.
            score = share + 0.15 * single + 0.2 * (1 - (part ** 2).sum()) - 0.4 * (len(rooms) > 1 and part.max() > 0.75) - 0.7 * (closed.sum() - 1.6 * (closed & sure).sum()) / max(1, (level | up).sum()) - 0.5 * (len(rooms) == 1)
            if score > best[0]:
                best = (score, rooms, wide or float(door))
    # The gaps of a shaky hand are no doors: most rooms are not wider than 14 doors.
    short = sorted(min(max(r, key=lambda b: b[2] * b[3])[2:]) for r in best[1])
    return best[1], wall, best[2] if short and best[2] >= short[len(short) // 2] / 14 else 0.0


def _inside_the_frame(lines: Mask) -> Optional[Tuple[int, int, int, int]]:
    """
    Around the plan there may be a frame, often with the title in boxes of its own that hang on it. It touches nothing of the plan, and most of what is drawn is
    inside of it. Gives the box around what is inside, or None. A building with a free-standing core looks alike, but its outer walls hold more than the core.
    """
    pieces, count = pieces_of(thicker(thicker(lines, 1).T, 1).T)
    if count < 2:
        return None
    spans = _spans(pieces, count)
    areas = (spans[:, 2] - spans[:, 0]) * (spans[:, 3] - spans[:, 1])
    areas[0] = 0
    h, w = lines.shape
    for n in np.argsort(-areas)[:3]:
        x0, y0, x1, y1 = spans[n]
        if n == 0 or (x1 - x0) < 0.4 * w or (y1 - y0) < 0.4 * h:
            continue
        frame = pieces == n
        free, many = pieces_of(~frame)
        others = lines & ~frame
        amount = np.bincount(free.ravel(), weights=others.ravel(), minlength=many + 1)
        amount[0] = 0
        amount[_inside_out(free)] = 0
        inner = int(amount.argmax())
        if amount[inner] < 0.6 * (lines & frame).sum():
            continue
        left, top, right, low = _spans(free, many)[inner]
        near = max(5, max(h, w) // 160)  # on a photo even a straight line is a little bent
        if frame[top + near:low - near, left + near:right - near].sum() > 0.01 * frame.sum():
            continue  # walls go from it into the space inside: a building
        ys, xs = np.nonzero(others & (free == inner))
        a, b, c, d = np.percentile(xs, 0.2), np.percentile(ys, 0.2), np.percentile(xs, 99.8), np.percentile(ys, 99.8)
        if (c - a) < 0.25 * (x1 - x0) or (d - b) < 0.2 * (y1 - y0):
            continue
        edge = 0.02 * max(h, w)
        margins = sorted((a - left, b - top, right - c, low - d))
        if margins[2] < edge:
            continue  # the outer one of the two lines of a wall
        return int(max(left + 2, a - edge)), int(max(top + 2, b - edge)), int(min(right - 2, c + edge)), int(min(low - 2, d + edge))
    return None


def _on_its_ground(grey: Grey) -> Optional[Tuple[int, int, int, int]]:
    """
    A coloured plan often lies on a field of one colour, a lawn for example, that is darker than the paper. The edge of it is no wall, but it stands out more than
    the walls do. Gives the box just inside of it, or None. Right inside the edge of a building there are walls and rooms of several colours instead.
    """
    by = max(1, round(max(grey.shape) / 400))
    small = _mean_around(_by(grey, by).astype(np.float32), 1)
    light = np.log(np.maximum(small, 4.0))
    step = np.zeros(small.shape, np.float32)
    step[1:-1, 1:-1] = np.maximum(np.abs(light[1:-1, 2:] - light[1:-1, :-2]), np.abs(light[2:, 1:-1] - light[:-2, 1:-1]))
    smooth, count = pieces_of(step < 0.09)
    if count < 2:
        return None
    size = np.bincount(smooth.ravel())
    size[0] = 0
    edge = np.concatenate([smooth[0], smooth[-1], smooth[:, 0], smooth[:, -1]])
    size[np.unique(edge)] = 0
    for n in np.argsort(-size)[:2]:
        if size[n] < 0.1 * small.size:
            return None
        ys, xs = np.nonzero(smooth == n)
        x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
        if not 0.3 * small.size < (x1 - x0) * (y1 - y0) < 0.97 * small.size or min(x0, y0, small.shape[1] - x1, small.shape[0] - y1) < 4:
            continue
        level, upright_ = np.linspace(x0 + 4, x1 - 5, 60).astype(int), np.linspace(y0 + 4, y1 - 5, 60).astype(int)
        sides = [(small[y0 + 3, level], small[y0 - 4, level]), (small[y1 - 4, level], small[y1 + 3, level]), (small[upright_, x0 + 3], small[upright_, x0 - 4]), (small[upright_, x1 - 4], small[upright_, x1 + 3])]
        against = np.concatenate([inside / np.maximum(outside, 1.0) for inside, outside in sides])  # the light is the same on both sides of the edge
        usual = float(np.median(against))
        if usual < 0.93 and float((np.abs(against - usual) < 0.07).mean()) > 0.9:
            return (x0 + 2) * by, (y0 + 2) * by, (x1 - 2) * by, (y1 - 2) * by
    return None


def _furniture(lines: Mask, door: float) -> Mask:
    """Pieces that stand alone and hold only spaces too small for a room: rows of desks, shelves, cubicles."""
    pieces, count = pieces_of(thicker(thicker(lines, 1).T, 1).T)
    free, many = pieces_of(~lines)
    outside, spans, sizes = _inside_out(free), _spans(free, many), np.bincount(free.ravel(), minlength=many + 1)
    door = min(door, 0.05 * max(lines.shape))  # what was taken for a door can be the width of a small room
    own: Dict[int, List[int]] = {}
    for n in range(1, many + 1):
        if n in outside or sizes[n] < 9:
            continue
        x0, y0, x1, y1 = spans[n]
        around = pieces[max(0, y0 - 2):y1 + 2, max(0, x0 - 2):x1 + 2]
        beside = np.bincount(around.ravel())[1:]
        if len(beside):
            own.setdefault(int(beside.argmax()) + 1, []).append(n)
    all_spans = _spans(pieces, count)
    drop = np.zeros(count + 1, bool)
    for piece, cells in own.items():
        x0, y0, x1, y1 = all_spans[piece]
        within = [n for n in cells if spans[n, 0] >= x0 and spans[n, 1] >= y0 and spans[n, 2] <= x1 and spans[n, 3] <= y1]
        drop[piece] = sum(sizes[n] for n in within) > 0.55 * (x1 - x0) * (y1 - y0) and max(x1 - x0, y1 - y0) < 0.6 * max(lines.shape) and all(sizes[n] < 2.5 * door * door or min(spans[n, 2] - spans[n, 0], spans[n, 3] - spans[n, 1]) < 0.75 * door for n in within)
    return drop[pieces]


def _own_plans(rooms: List[List[Box]], lines: Mask, door: float) -> List[Tuple[int, int, int, int]]:
    """The parts of a sheet that show a plan of their own: two floors beside each other, and no wall goes from one to the other."""
    h, w = lines.shape

    def opens_into(some: List[List[Box]], axis: int, edge: float, way: int, deep: int) -> List[bool]:
        """Of each room that ends at this edge: is there a door in its wall there?"""
        out = []
        for room in some:
            for b in room:
                at = b[axis] + b[axis + 2] if way > 0 else b[axis]
                if abs(at - edge) < 0.7 * door:
                    low, high = max(0, int(b[1 - axis] - 0.4 * door)), int(b[1 - axis] + b[3 - axis] + 0.4 * door)  # with the corners: a door is often right beside one
                    a, c = (int(at) - 2, int(at) + deep) if way > 0 else (int(at) - deep, int(at) + 2)
                    strip = lines[low:high, max(0, a):c] if axis == 0 else lines[max(0, a):c, low:high].T
                    _rows, starts, ends = _gaps(strip.any(1)[None, :])
                    out.append(bool(((ends - starts > 0.5 * door) & (ends - starts < 2.2 * door)).any()))
        return out

    def split(some: List[List[Box]], box: Tuple[int, int, int, int]) -> List[Tuple[int, int, int, int]]:
        for axis in (0, 1):
            across = 1 - axis
            spans = sorted((min(b[axis] for b in room), max(b[axis] + b[axis + 2] for b in room)) for room in some)
            end = spans[0][1]
            for start, _stop in spans[1:]:
                if start - end > 0.035 * max(w, h):
                    first, second = [r for r in some if r[0][axis] < end], [r for r in some if r[0][axis] >= end]
                    ends = round(0.015 * max(w, h))  # with the walls at both ends: they close a corridor
                    low = max(0, int(max(min(b[across] for r in side for b in r) for side in (first, second))) - ends)
                    high = int(min(max(b[across] + b[across + 2] for r in side for b in r) for side in (first, second))) + ends
                    third = (start - end) / 3  # walls are drawn beside the rooms, so only the middle has to be free
                    a, b = int(end + third), int(start - third)
                    between = lines[low:high, a:b] if axis == 0 else lines[a:b, low:high].T
                    doors = [*opens_into(first, axis, end, 1, a - int(end)), *opens_into(second, axis, start, -1, int(start) - b)]
                    if start - end < (4.2 if sum(doors) > 0.5 * len(doors) else 3.2) * door and sum(doors) > 0.3 * len(doors):
                        end = max(end, _stop)
                        continue  # a corridor: the rooms on both sides open into it
                    if between.size and min(len(first), len(second)) >= 3 and _closed(between, 6).mean(1).max() < 0.8:
                        # what stands in the middle belongs to neither: a line between the two, a title
                        one, two = ((box[0], box[1], a, box[3]), (b, box[1], box[2], box[3])) if axis == 0 else ((box[0], box[1], box[2], a), (box[0], b, box[2], box[3]))
                        return split(first, one) + split(second, two)
                end = max(end, _stop)
        return [box]

    return split(rooms, (0, 0, w, h)) if len(rooms) >= 6 else [(0, 0, w, h)]


def _flights(ink: Mask, side: int, faint: bool = False) -> List[Tuple[int, int, int, int]]:
    """Where at least five short level lines of the same length lie above each other at the same distance: a flight of stairs. `faint`: a step can be a row of dashes, or end at the rail."""
    pieces, count = pieces_of(_lines(_closed(ink, max(4, side // 200)) if faint else ink, max(10, side // 130))[0])
    spans = _spans(pieces, count)
    w, d = spans[:, 2] - spans[:, 0], spans[:, 3] - spans[:, 1]
    steps = sorted((spans[n].tolist() for n in np.nonzero((w >= 0.007 * side) & (w <= 0.1 * side) & (d <= max(4, 0.004 * side)))[0] if n), key=lambda s: (s[1], s[0]))
    chains: List[List[List[int]]] = []
    for step in steps:
        best = None
        for chain in chains:
            last = chain[-1]
            gap = step[1] - last[1]
            near = 3 + 0.12 * (last[2] - last[0])
            off = sorted((abs(step[0] - last[0]), abs(step[2] - last[2])))
            half = faint and 0.42 < (step[2] - step[0]) / max(1, last[2] - last[0]) < 2.4
            if not 3 <= gap <= 0.03 * side or off[0] > near or (off[1] > near and not half):
                continue
            usual = float(np.median([b[1] - a[1] for a, b in itertools.pairwise(chain)])) if len(chain) > 1 else gap
            if any(abs(gap - k * usual) <= 1.5 + 0.2 * usual for k in (1, 2, 3)) and (best is None or last[1] > best[-1][1]):  # a word can hide one
                best = chain
        if best is None:
            chains.append([step])
        else:
            best.append(step)
    # A label of several lines hides more of them. The steps above and below it are the same flight, when they are as long and as far apart.
    chains = sorted((c for c in chains if len(c) >= 2), key=lambda c: c[0][1])
    for n, chain in enumerate(chains):
        for other in chains[:n]:
            if len(other) < 2:
                continue
            (a, b), gap = (float(np.median([q[1] - p[1] for p, q in itertools.pairwise(c)])) for c in (other, chain)), chain[0][1] - other[-1][1]
            same = all(abs(chain[0][k] - other[-1][k]) <= max(3.0, 0.004 * side) for k in (0, 2))
            if same and abs(a - b) <= 1.5 + 0.1 * a and 0 < gap <= min(8.5 * a, 0.06 * side):
                chain[:0] = other
                other.clear()
    return [(min(s[0] for s in c), c[0][1], max(s[2] for s in c), c[-1][3]) for c in chains if len(c) >= 5]


def _with_stairs(rooms: List[List[Box]], ink: Mask, walls: Mask, wall: float, side: int) -> List[List[Box]]:
    """Stairs whose door or landing stayed open run into nothing or into what is around them. Their steps show where they are, up to the walls around."""
    for faint, turned in itertools.product((False, True), (False, True)):  # what is faint counts only where nothing else was found
        lines, solid = (ink.T, walls.T) if turned else (ink, walls)
        flights = _flights(lines, side, faint)
        # Rows of desks look like steps too, but they stand in many places, each row as wide as the next. A floor has a few stairs.
        flights = [f for f in flights if sum(abs(f[2] - f[0] - g[2] + g[0]) <= 2 + 0.08 * (f[2] - f[0]) for g in flights) < 7]
        while flights:  # flights beside each other are the same stairs
            x0, y0, x1, y1 = flights.pop()
            for other in flights[:]:
                if max(x0, other[0]) - min(x1, other[2]) <= 0.012 * side and min(y1, other[3]) - max(y0, other[1]) > 0.5 * min(y1 - y0, other[3] - other[1]):
                    x0, y0, x1, y1 = min(x0, other[0]), min(y0, other[1]), max(x1, other[2]), max(y1, other[3])
                    flights.remove(other)
            across, along = x1 - x0, y1 - y0
            if not 0.012 * side <= across <= 0.1 * side or along > 0.2 * side:
                continue
            # From the steps on to the next wall on each side, if one is near.
            reach = [round(0.6 * across), round(0.6 * along + 0.02 * side)]
            left = next((x0 - k for k in range(1, reach[0]) if x0 - k >= 0 and solid[y0:y1, x0 - k].mean() > 0.6), x0)
            right = next((x1 + k for k in range(reach[0]) if x1 + k < solid.shape[1] and solid[y0:y1, x1 + k].mean() > 0.6), x1)
            top = next((y0 - k for k in range(2, reach[1]) if y0 - k >= 0 and solid[y0 - k, left + 1:right].mean() > 0.45), y0)
            bottom = next((y1 + k for k in range(2, reach[1]) if y1 + k < solid.shape[0] and solid[y1 + k, left + 1:right].mean() > 0.45), y1)
            near = max(6.0, 0.5 * wall)
            for room in rooms:  # the last step before the landing
                x, y, w, d = (room[0][1], room[0][0], room[0][3], room[0][2]) if turned else room[0]
                if len(room) == 1 and d < 0.6 * across and x > left - 4 and x + w < right + 4:
                    top, bottom = round(y) - 1 if 0 <= top - y - d < near else top, round(y + d) + 1 if 0 <= y - bottom < near else bottom
                if len(room) == 1 and w * d < 0.4 * (right - left) * (bottom - top) and x > left - 4 and x + w < right + 4 and y < bottom - 0.2 * d and y + d > top + 0.2 * d:
                    top, bottom = min(top, round(y) - 1), max(bottom, round(y + d) + 1)
            if bottom - top > 0.23 * side:  # rows of desks in two rooms, with the wall between them for one more step
                continue
            box = (float(left + 1), float(top + 1), float(right - left - 1), float(bottom - top - 1))
            if turned:
                box = (box[1], box[0], box[3], box[2])
            size = box[2] * box[3]
            if any(_shared(box, b) > 0.5 * size for room in rooms for b in room if b[2] * b[3] > 0.6 * size) or min(box[2:]) < max(6.0, wall):
                continue
            if faint and (min(box[2:]) < 1.6 * wall + 6 or any(_shared(box, b) > 0.05 * size and (_shared(box, b) < 0.8 * b[2] * b[3] or b[2] * b[3] > 0.3 * size) for room in rooms for b in room)):  # the pattern of a wall looks like steps too
                continue
            rooms = [room for room in rooms if sum(_shared(box, b) for b in room) < 0.6 * sum(b[2] * b[3] for b in room)] + [[box]]
    return rooms


def _has_steps(picture: Grey, box: Box, side: int) -> bool:
    """Whether something repeats at even distances from top to bottom, also when each line alone is too faint to be seen as one."""
    x, y, w, d = (int(v) for v in box)
    part = picture[y + 3:y + d - 3, x + 3:x + w - 3].astype(np.float32)
    if min(part.shape) < 6 or part.shape[0] < 30:
        return False
    rows = part.mean(1)
    rows = rows - np.convolve(np.pad(rows, 10, mode="edge"), np.ones(21) / 21, "valid")
    whole = float((rows * rows).sum())
    if whole <= 0 or float(rows.std()) < 1.0:
        return False
    alike = [float((rows[k:] * rows[:-k]).sum()) / whole for k in range(1, min(len(rows) // 3, round(0.03 * side)))]
    best = max(range(4, len(alike)), key=lambda k: alike[k], default=0)
    return best > 0 and alike[best] > 0.45 and min(alike[:best]) < 0.1


def _both_halves(rooms: List[List[Box]], picture: Grey, walls: Mask, wall: float, side: int) -> List[List[Box]]:
    """Stairs of which only the way up was found: the rail looks like a wall. The way down beside it is as wide, belongs to no room, and ends at a wall."""
    for turned in (False, True):
        seen, solid = (picture.T, walls.T) if turned else (picture, walls)
        for n, room in enumerate(rooms):
            x, y, w, d = (room[0][1], room[0][0], room[0][3], room[0][2]) if turned else room[0]
            if len(room) != 1 or not 0.009 * side < w < 0.045 * side or not 2 * w < d < 0.2 * side:
                continue
            if not _has_steps(seen, (x, y, w, d), side):
                continue
            top, bottom = int(y + 0.15 * d), int(y + 0.85 * d)
            for way in (-1, 1):
                begin = x if way < 0 else x + w
                full = [0 <= round(begin + way * k) < solid.shape[1] and bool(solid[top:bottom, round(begin + way * k)].mean() > 0.6) for k in range(round(2.2 * w + wall))]
                first = full.index(True) if True in full[:5] else 0
                free = next((k for k in range(first, len(full)) if not full[k]), 0)  # behind the rail, which is thinner than a wall
                far = next((k for k in range(free, len(full)) if full[k]), 0)
                if not free or free > max(6.0, 0.75 * wall) or not 0.55 * w < far - free < 1.7 * w:
                    continue
                left, right = (begin - far + 1, x + w) if way < 0 else (x, begin + far - 1)
                whole = (y, left, d, right - left) if turned else (left, y, right - left, d)
                if sum(_shared(whole, b) for m, other in enumerate(rooms) if m != n for b in other) < 0.05 * whole[2] * whole[3]:
                    rooms = [r if m != n else [whole] for m, r in enumerate(rooms)]
                    break
    return rooms


def _one_room_in_two(rooms: List[List[Box]], picture: Grey, ink: Mask, wall: float, side: int) -> List[List[Box]]:
    """
    A label from wall to wall, the edge of a shadow or a step of the stairs looks like a wall across a small room, and makes two of it. What is between
    the two then is fainter than their other walls or higher than a wall is thick, or it is many short pieces next to each other.
    """
    dark = np.clip(_mean_around(picture.astype(np.float32), side // 40) - picture, 0, None)
    near = int(max(4, 2 * wall))

    def darkest(strip: np.ndarray, along: int) -> float:
        return float(strip.mean(along).max()) if strip.size else 0.0

    def rail(one: Box, two: Box) -> bool:
        """The way up and the way down with the rail between them."""
        (_x, y, w, d), (_a, b, c, e) = one, two
        return bool(max(d, e) < 0.032 * side and min(w, c) > 2.2 * max(d, e) and b - y - d < 0.6 * wall)

    def with_a_door(strip: np.ndarray, usual: float) -> bool:
        """A short wall is mostly its door: as dark as the other walls from both corners on, or from one of them, and one empty hole."""
        if min(strip.shape) < 3 or strip.shape[1] < 12:
            return False
        most = int(strip.mean(1).argmax())
        drawn = strip[max(0, most - 1):most + 2].max(0) > 0.6 * usual
        edge = max(2, strip.shape[1] // 14)
        _, starts, ends = _gaps(np.concatenate([[True], drawn, [True]])[None, :])
        if not len(starts):
            return False
        hole = int((ends - starts).argmax())
        begin, end = int(starts[hole]) - 1, int(ends[hole]) - 1
        rest = np.concatenate([drawn[:begin], drawn[end:]])
        return bool(0.15 * len(drawn) < end - begin < 0.8 * len(drawn) and rest.mean() > 0.88 and (drawn[:edge].mean() > 0.8 or drawn[-edge:].mean() > 0.8))

    def no_wall(rows: np.ndarray, lines: Mask, one: Box, two: Box) -> bool:
        (x, y, w, d), (a, b, c, e) = one, two
        left, right = int(max(x, a) + 0.08 * w), int(min(x + w, a + c) - 0.08 * w)
        first, last, top, bottom = max(0, int(y + d) - 3), int(b) + 4, int(y + 0.1 * d), int(y + 0.9 * d)
        if right - left < 12 or bottom - top < 4:
            return False
        if rail(one, two):
            return True
        others = [darkest(rows[max(0, int(y) - near):int(y) + 2, left:right], 1), darkest(rows[max(0, int(b + e) - 2):int(b + e) + near, left:right], 1),
                  darkest(rows[top:bottom, max(0, int(x) - near):int(x) + 2], 0), darkest(rows[top:bottom, max(0, int(x + w) - 2):int(x + w) + near], 0)]
        if with_a_door(rows[first:last, int(max(x, a)) + 1:int(min(x + w, a + c)) - 1], float(np.median(others))):
            return False
        share = darkest(rows[first:last, left:right], 1) / max(1.0, float(np.median(others)))
        if share < (0.36 if wall > 14 else 0.42) or share < 0.75 and (b - y - d > 1.6 * wall or wall > 14 and b - y - d < 0.35 * wall and max(d, e) < min(w, c) < 0.07 * side and d + e > 0.95 * max(w, c)):  # higher than a wall, or across a small room and much thinner
            return True
        strip = rows[first:last, int(max(x, a)) + 4:int(min(x + w, a + c)) - 4]
        if strip.shape[1] >= 12:
            most = int(strip.mean(1).argmax())
            parts = [part.mean() for part in np.array_split(strip[max(0, most - 1):most + 2].mean(0), 12)]
            if share < 0.62 and max(parts[0], parts[-1]) < 0.25 * float(np.median(parts)):  # a word leaves room at both ends. A faint wall may have lost one of them
                return True
        strip = lines[first:last, left:right]
        filled = strip.mean(1)
        return bool(0 < filled.max() < (0.72 if wall < 0.007 * side else 0.55) and np.bincount(_runs(strip)[0], minlength=len(strip))[filled > 0.6 * filled.max()].max() >= 4)

    def turned(r: Box) -> Box:
        return r[1], r[0], r[3], r[2]

    def landing(m: int, n: int) -> Optional[Box]:
        """The corner beside the last steps, where nothing is drawn: a small square within the width of the stairs, right next to them, and nobody else's."""
        (x, y, w, d), (a, b, c, e) = rooms[m][0], rooms[n][0]
        if c * e > 0.35 * w * d or min(w, d) > 0.1 * side:
            return None
        beside = x - 4 < a and a + c < x + w + 4 and c < 0.75 * w and -0.5 * e < max(y - b - e, b - y - d) < max(5.0, 0.4 * wall)
        below = y - 4 < b and b + e < y + d + 4 and e < 0.75 * d and -0.5 * c < max(x - a - c, a - x - w) < max(5.0, 0.4 * wall)
        x0, y0 = min(x, a), min(y, b)
        whole = x0, y0, max(x + w, a + c) - x0, max(y + d, b + e) - y0
        alone = all(_shared(whole, r) < 0.03 * whole[2] * whole[3] for k, room in enumerate(rooms) if k not in (m, n) for r in room)
        return whole if (beside or below) and alone else None

    flights = [(float(a), float(b), float(c - a), float(e - b)) for a, b, c, e in _flights(ink, side)] + [(float(b), float(a), float(e - b), float(c - a)) for a, b, c, e in _flights(ink.T, side)]
    stairs = {room[0] for room in rooms if any(_shared(room[0], f) > 0.6 * f[2] * f[3] for f in flights)}
    for m, n in itertools.permutations(range(len(rooms)), 2):
        if len(rooms[m]) == len(rooms[n]) == 1 and rooms[m] != rooms[n] and rooms[m][0] in stairs and (whole := landing(m, n)):
            rooms[m], rooms[n] = [whole], [whole]
    rooms = [room for k, room in enumerate(rooms) if room not in rooms[:k]]

    # One lane of the stairs is open to the corridor and was taken for a part of it
    for n, one in enumerate(rooms):
        for lane in one if len(one) > 1 else ():
            for m, other in enumerate(rooms):
                if m == n or len(other) != 1 or lane not in rooms[n] or not _has_steps(picture, lane, side):
                    continue
                left, right = sorted((turned(lane), turned(other[0])), key=lambda r: r[1])
                if rail(left, right) and right[1] - left[1] - left[3] > -3 and min(abs(left[0] - right[0]), abs(left[0] + left[2] - right[0] - right[2])) < 0.006 * side and abs(left[2] - right[2]) < 0.2 * max(left[2], right[2]):
                    x0, x1 = min(left[0], right[0]), max(left[0] + left[2], right[0] + right[2])
                    rooms[n], rooms[m] = [b for b in rooms[n] if b != lane], [turned((x0, left[1], x1 - x0, right[1] + right[3] - left[1]))]

    again = True
    while again:
        again = False
        for (m, n), on_its_side in itertools.product(itertools.permutations(range(len(rooms)), 2), (False, True)):
            if len(rooms[m]) != 1 or len(rooms[n]) != 1:
                continue
            one, two = (turned(rooms[m][0]), turned(rooms[n][0])) if on_its_side else (rooms[m][0], rooms[n][0])
            (x, y, w, d), (a, b, c, e) = one, two
            ends = sorted((abs(x - a), abs(x + w - a - c)))  # a door at the foot of the stairs takes a piece of one side
            if not -3 < b - y - d <= 0.035 * side or ends[1] > (0.018 if ends[0] < 0.004 * side and rail(one, two) else 0.012) * side:
                continue
            if no_wall(dark.T if on_its_side else dark, ink.T if on_its_side else ink, one, two):
                whole = (min(x, a), y, max(x + w, a + c) - min(x, a), b + e - y)
                rooms = [r for k, r in enumerate(rooms) if k not in (m, n)] + [[turned(whole) if on_its_side else whole]]
                again = True
                break
    return rooms


def _without_crumbs(rooms: List[List[Box]], picture: Grey, wall: float, side: int) -> List[List[Box]]:
    """
    A room in crumbs: its name touches the rows of desks, and together they part it like walls. The crumbs fill one box with walls all around it, and what is
    between them is fainter than walls are, or has holes.
    """
    dark = np.clip(_mean_around(picture.astype(np.float32), side // 40) - picture, 0, None)
    near = int(max(4, 1.5 * wall))

    def strength(strip: np.ndarray) -> Tuple[float, float]:
        """How dark the darkest line along a strip is, all in all and where it is drawn: a door makes a hole in a wall, but the rest is as dark as before."""
        if min(strip.shape) < 1 or strip.shape[1] < 5:
            return 0.0, 0.0
        most = int(strip.mean(1).argmax())
        line = strip[max(0, most - 1):most + 2].max(0)
        return float(line.mean()), float(np.percentile(line, 80))

    def sides(box: Box) -> List[Tuple[float, float]]:
        x0, y0, x1, y1 = int(box[0]), int(box[1]), int(box[0] + box[2]), int(box[1] + box[3])
        return [strength(s) for s in (dark[max(0, y0 - near):y0 + 3, x0 + 3:x1 - 3], dark[max(0, y1 - 2):y1 + near, x0 + 3:x1 - 3],
                                      dark[y0 + 3:y1 - 3, max(0, x0 - near):x0 + 3].T, dark[y0 + 3:y1 - 3, max(0, x1 - 2):x1 + near].T)]

    single, own = {}, {}  # each box, and the room that it is a part of
    for room, (k, b) in zip([n for n, r in enumerate(rooms) for _ in r], enumerate(b for r in rooms for b in r), strict=True):
        single[k], own[k] = b, room
    crumbs = {k for k, b in single.items() if min(b[2], b[3]) < 0.032 * side and max(b[2], b[3]) < 0.25 * side}  # what is longer is a corridor
    if len(crumbs) < 2 or len(single) - len(crumbs) < 3:
        return rooms
    usual = float(np.median([s[1] for k, b in single.items() if k not in crumbs for s in sides(b)]))

    def open_between(one: Box, two: Box) -> bool:
        for of, a, b in ((dark, one, two), (dark.T, (one[1], one[0], one[3], one[2]), (two[1], two[0], two[3], two[2]))):
            for (x, y, w, d), (e, f, g, _h) in ((a, b), (b, a)):
                left, right = max(x, e), min(x + w, e + g)
                if -4 < f - y - d < 0.02 * side and right - left > max(6.0, 0.5 * min(w, g)):
                    _, drawn = strength(of[max(0, int(y + d) - 3):int(f) + 4, int(left) + 1:int(right) - 1])
                    return drawn < 0.62 * usual
        return False

    group = dict(own)
    for m, n in itertools.combinations(single, 2):
        if (m in crumbs or n in crumbs) and group[m] != group[n] and open_between(single[m], single[n]):
            old, to = group[n], group[m]
            group = {k: to if g == old else g for k, g in group.items()}
    gone, whole = set(), []
    for g in set(group.values()):
        them = [k for k in single if group[k] == g]
        if len(them) < 3 or len(crumbs & set(them)) < 2:
            continue
        x, y = min(single[k][0] for k in them), min(single[k][1] for k in them)
        box = x, y, max(single[k][0] + single[k][2] for k in them) - x, max(single[k][1] + single[k][3] for k in them) - y
        taken = sum(_shared(box, b) for k, b in single.items() if k not in them)
        if sum(single[k][2] * single[k][3] for k in them) > 0.55 * box[2] * box[3] and taken < 0.03 * box[2] * box[3] and min(s[1] for s in sides(box)) > 0.62 * usual:
            gone |= {own[k] for k in them}
            whole.append([box])
    return [room for k, room in enumerate(rooms) if k not in gone] + whole


def _inside_the_building(rooms: List[List[Box]], lines: Mask, wall: float, known: Sequence[List[Box]] = ()) -> List[List[Box]]:
    """Without the paper between a building with thick walls and the lines of its measures: from there, one side at least looks at thin lines only."""
    if wall < 8:
        return rooms
    solid = _thicker_than(lines, max(1, round(wall / 5)), wall)
    # A wall can also be two fine lines with paper between them, which a photo did not let anything fill.
    level, up = (solid | _long(_closed(lines, round(1.2 * wall)), round(0.5 * wall)), solid | _long(_closed(lines.T, round(1.2 * wall)), round(0.5 * wall)).T)
    if known:  # beyond them there is no wall: the line under the title is as thick as one
        x0, y0 = (max(0, int(min(b[k] for room in known for b in room) - 3 * wall)) for k in (0, 1))
        x1, y1 = (int(max(b[k] + b[k + 2] for room in known for b in room) + 3 * wall) for k in (0, 1))
        for walls in (level, up):
            walls[:y0] = walls[y1:] = walls[:, :x0] = walls[:, x1:] = False

    def open_side(box: Box) -> bool:
        x0, y0, x1, y1 = int(box[0]), int(box[1]), int(box[0] + box[2]), int(box[1] + box[3])
        x, y = (x0 + x1) // 2, (y0 + y1) // 2
        return min(level[y0:y1, :x].any(1).mean(), level[y0:y1, x:].any(1).mean(), up[:y, x0:x1].any(0).mean(), up[y:, x0:x1].any(0).mean()) < 0.05

    outside = [[open_side(box) for box in room] for room in rooms]
    if sum(any(flags) for flags in outside) > 0.4 * len(rooms):  # then the walls are drawn in another way
        return rooms
    return [kept for room, flags in zip(rooms, outside, strict=True) if (kept := [box for box, out in zip(room, flags, strict=True) if not out])]


def _once_each(rooms: List[List[Box]]) -> List[List[Box]]:
    """Two rooms cannot be in the same place: what lies in other, larger rooms for the most part is furniture or a second look at the same lines."""
    def lies_in_others(k: int) -> bool:
        own = sum(b[2] * b[3] for b in rooms[k])
        larger = [b for m, room in enumerate(rooms) if m != k and sum(b[2] * b[3] for b in room) > own for b in room]
        return sum(_shared(a, b) for a in rooms[k] for b in larger) > 0.7 * own

    return [room for k, room in enumerate(rooms) if not lies_in_others(k)]


def _without_scraps(rooms: List[List[Box]], wall: float, side: int) -> List[List[Box]]:
    """Without a table inside a room, and without the letters of the title far from the building."""
    kept, near = [], 3 * wall + 0.006 * side
    groups: List[List[Box]] = []
    for one in rooms:
        beside = [g for g in groups if any(max(r[0] - b[0] - b[2], b[0] - r[0] - r[2], r[1] - b[1] - b[3], b[1] - r[1] - r[3]) <= near for r in g for b in one)]
        groups = [g for g in groups if not any(g is b for b in beside)] + [[*one, *(r for g in beside for r in g)]]
    most = max(sum(r[2] * r[3] for r in g) for g in groups)
    scraps = {r for g in groups if sum(r[2] * r[3] for r in g) < 0.02 * most and all(min(r[2:]) < 0.03 * side for r in g) for r in g}
    for n, one in enumerate(rooms):
        x, y, w, d = one[0]
        others = [r for k, many in enumerate(rooms) if k != n for r in many]
        inside = any(r[2] * r[3] > 1.5 * w * d and x >= r[0] - 2 and y >= r[1] - 2 and x + w <= r[0] + r[2] + 2 and y + d <= r[1] + r[3] + 2 for r in others)
        if one[0] not in scraps and (len(one) > 1 or not inside):
            kept.append(one)
    return kept


def _a_wall_between(room: List[Box], own: Box, solid: Mask, wall: float) -> bool:
    """Whether there is a wall, with its doors, on each side where the room goes on beyond `own`."""
    x0, y0, x1, y1 = (round(v) for v in (own[0], own[1], own[0] + own[2], own[1] + own[3]))
    thick, far = round(1.5 * wall) + 2, 2 * wall + 6
    left, top, right, low = min(b[0] for b in room), min(b[1] for b in room), max(b[0] + b[2] for b in room), max(b[1] + b[3] for b in room)
    there = []
    for beyond, strip, along in ((y0 - top, solid[max(0, y0 - thick):y0 + 2, x0:x1], 0), (low - y1, solid[y1 - 2:y1 + thick, x0:x1], 0), (x0 - left, solid[y0:y1, max(0, x0 - thick):x0 + 2], 1), (right - x1, solid[y0:y1, x1 - 2:x1 + thick], 1)):
        if beyond > far:
            there.append(strip.any(along).mean() > 0.6)
    return bool(there) and all(there)


def _with_what_is_left(rooms: List[List[Box]], lines: Mask, wall: float, door: float) -> List[List[Box]]:
    """
    A door that nothing closed lets a room run into the corridor or out of the building, and then it is missing. What is left between the walls is wider than a
    door: a square as wide as that fits into the room, and not through the door.
    """
    if door < 6 or not lines.any():
        return rooms
    fine = max(1, round(wall / 9))
    # Between thick walls the thin lines are steps and furniture. First only what is about as thick as the outer walls counts, then the walls inside too.
    for thin in (max(1, round(wall / 5)), fine) if wall >= 8 and fine < round(wall / 5) else (fine,):
        solid = _thicker_than(lines, thin, max(wall, door)) if wall >= 8 else lines
        ys, xs = np.nonzero(solid)
        if not len(xs):
            continue
        building = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
        width = building[2] - building[0]
        way = min(max(door, 0.011 * width), 0.03 * width)  # on a poor photo the usual width of the gaps is anything
        # Several rooms that ran into each other are one so far: each of them is there for itself when only what is wider than a door counts.
        alone = _between_the_walls(solid, wall, way, building)
        wider = _between_the_walls(solid, wall, 2.2 * way, building)  # the last bit of wall between a door and the corner is missing at times
        done: List[List[Box]] = []
        for room in rooms:
            within = [a for a in alone if a[2] * a[3] > 12 * way * way and sum(_shared(a, b) for b in room) > 0.85 * a[2] * a[3]]
            size = sum(b[2] * b[3] for b in room)
            within = within or [a for a in wider if 0.5 * size < a[2] * a[3] < 0.93 * size and sum(_shared(a, b) for b in room) > 0.97 * a[2] * a[3]]
            if len(within) == 1 and 0.5 * size < within[0][2] * within[0][3] < 0.93 * size:  # a large room and a piece of the corridor in front of it
                done.append(within if _a_wall_between(room, within[0], solid, wall) else room)
                continue
            done += [[a] for a in within] if len(within) > 1 and sum(a[2] * a[3] for a in within) > 0.5 * size else [room]
        rooms, blocked = done, solid.copy()
        for room in rooms:
            for x, y, w, d in room:
                blocked[max(0, int(y) - 1):int(y + d) + 2, max(0, int(x) - 1):int(x + w) + 2] = True
        more = _between_the_walls(blocked, wall, way, building, solid)
        if wall >= 8:  # a porch lies in front of the building, and between the steps of stairs there is no room
            every = [b for room in rooms for b in room]
            x0, y0, x1, y1 = min(b[0] for b in every), min(b[1] for b in every), max(b[0] + b[2] for b in every), max(b[1] + b[3] for b in every)
            more = [(x, y, w, d) for x, y, w, d in more if max(w, d) <= 3.2 * min(w, d) and (w * d > 25 * way * way or x0 - w < x and x + w < x1 + w and y0 - 0.5 * d < y and y + d < y1 + 0.5 * d)
                    and (thin != fine or (lines & ~solid)[int(y):int(y + d), int(x):int(x + w)].mean() < 0.03)]
        rooms = rooms + [[a] for a in more]
    return rooms


def _thicker_than(lines: Mask, thin: int, lump: float) -> Mask:
    """What is thicker than twice this. Two steps with a missing one between them look like a lump of wall and stand alone."""
    core = ~thicker(thicker(~lines, thin).T, thin).T
    solid = thicker(thicker(core, thin + 1).T, thin + 1).T & lines
    pieces, count = pieces_of(solid)
    spans = _spans(pieces, count)
    return solid & ~(np.maximum(spans[:, 2] - spans[:, 0], spans[:, 3] - spans[:, 1]) < 1.6 * lump)[pieces]


def _between_the_walls(blocked: Mask, wall: float, door: float, building: Tuple[int, int, int, int], solid: Optional[Mask] = None) -> List[Box]:
    """The rectangles with walls around them into which a square as wide as a door fits. `solid`: the walls, where something else is not free either."""
    solid = blocked if solid is None else solid
    left, top, right, bottom = building
    blocked = blocked.copy()
    blocked[:top], blocked[bottom:], blocked[:, :left], blocked[:, right:] = True, True, True, True
    r = max(3, int(0.5 * door + 0.5))
    fits = ~thicker(thicker(blocked, r).T, r).T
    pieces, count = pieces_of(thicker(thicker(fits, r).T, r).T & ~blocked)
    more: List[Box] = []
    reach = round(wall) + 4
    for n, (x0, y0, x1, y1) in enumerate(_spans(pieces, count).tolist()):
        w, d = x1 - x0, y1 - y0
        if n == 0 or min(w, d) < 1.05 * door or max(w, d) > 0.4 * max(right - left, bottom - top) or (pieces[y0:y1, x0:x1] == n).mean() < 0.8:
            continue
        around = [solid[max(0, y0 - reach):y0 + 3, x0:x1].any(0).mean(), solid[y1 - 3:y1 + reach, x0:x1].any(0).mean(), solid[y0:y1, max(0, x0 - reach):x0 + 3].any(1).mean(), solid[y0:y1, x1 - 3:x1 + reach].any(1).mean()]
        if sorted(around)[1] > 0.75 and min(around) > 0.35:
            more.append((float(x0), float(y0), float(w), float(d)))
    return more


def _with_corridors(rooms: List[List[Box]], walls: Mask, wall: float, door: float, side: int) -> List[List[Box]]:
    """A corridor is often open at an end, so nothing closes it in. It is the long empty strip between two rows of rooms."""
    taken = np.zeros(walls.shape, bool)
    for room in rooms:
        for x, y, w, d in room:
            taken[int(y):int(y + d), int(x):int(x + w)] = True
    widest, thin = min(0.13 * side, 5.0 * door) if door else 0.08 * side, max(8.0, 2.2 * wall)
    more: List[Box] = []
    for turned in (False, True):
        t, solid = (taken, walls) if turned else (taken.T, walls.T)  # gaps along the rows
        rows, starts, ends = _gaps(t)
        keep = (ends - starts >= thin) & (ends - starts <= widest)
        pieces, count = pieces_of(_closed(_painted(t.shape, rows[keep], starts[keep], ends[keep]).T, round(3 * wall) + 4).T)
        for n, (x0, y0, x1, y1) in enumerate(_spans(pieces, count).tolist()):
            if n == 0 or y1 - y0 < 3 * (x1 - x0) or y1 - y0 < 0.12 * side:
                continue
            here = pieces[y0:y1, x0:x1] == n
            cols = np.nonzero(here.mean(0) > 0.6)[0]
            if not len(cols):
                continue
            a, b = x0 + cols[0], x0 + cols[-1]
            filled = solid[y0:y1, a:b + 1].mean(0) > 0.2  # the walls of the rooms on both sides, as thick as they are here
            most = max(4, round(1.6 * wall) + 2)
            a, b = a + 1 + max(np.nonzero(filled[:most])[0], default=0), b - 1 - max(np.nonzero(filled[::-1][:most])[0], default=0)
            if b - a >= max(8.0, 1.3 * wall) and solid[y0:y1, a:b].mean() < 0.06:
                more.append((float(a), float(y0), float(b - a), float(y1 - y0)) if turned else (float(y0), float(a), float(y1 - y0), float(b - a)))
    for strip in more:
        inside = [n for n, room in enumerate(rooms) if sum(_shared(strip, b) for b in room) > 0.6 * sum(b[2] * b[3] for b in room)]
        if any(sum(_shared(strip, b) for b in rooms[n]) > 0.85 * strip[2] * strip[3] for n in inside):
            continue
        rooms = [room for n, room in enumerate(rooms) if n not in inside] + [[strip]]
    return rooms


def _shared(a: Box, b: Box) -> float:
    return max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])) * max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))


def _only_the_building(walls: Mask, side: int) -> Mask:
    """The largest drawing on the sheet with what is in it, without the lines of measures, the frame and the title around it."""
    pieces, count = pieces_of(thicker(thicker(walls, 1).T, 1).T)
    if count < 2:
        return walls
    kept = np.zeros(count + 1, bool)
    spans = []
    for n in range(1, count + 1):
        ys, xs = np.nonzero(pieces == n)
        spans.append((int(np.ptp(xs)) * int(np.ptp(ys)), n, xs.min(), ys.min(), xs.max(), ys.max(), len(xs)))
    spans.sort(reverse=True)
    area, n, *_ = spans[0]
    if len(spans) > 1 and spans[1][0] > 0.12 * area and _is_frame(pieces == n):
        spans.pop(0)
        area, n, *_ = spans[0]
    _, _, x0, y0, x1, y1, _ = spans[0]
    for size, m, a, b, c, d, _ in spans:
        inside = a >= x0 - 3 and b >= y0 - 3 and c <= x1 + 3 and d <= y1 + 3
        kept[m] = m == n or size > 0.25 * area or (inside and max(c - a, d - b) > 0.045 * side)
    return walls & kept[pieces]


def _is_frame(piece: Mask) -> bool:
    """A rectangle around the sheet with nothing on it but itself."""
    ys, xs = np.nonzero(piece)
    y0, x0, y1, x1 = ys.min(), xs.min(), ys.max(), xs.max()
    edge = min(y1 - y0, x1 - x0) * 0.03 + 4
    return bool(((ys - y0 < edge) | (y1 - ys < edge) | (xs - x0 < edge) | (x1 - xs < edge)).mean() > 0.97)
