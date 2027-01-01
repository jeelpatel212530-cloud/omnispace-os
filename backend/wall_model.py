"""
The walls, doors, windows and stairs of a floor plan as our own small net sees them, and what follows from that: the rooms, which of them have a door between them,
and which only share a wall.

The net says for each pixel what is there. It learned that from invented drawings only (training/train_walls.py, training/wall_drawings.py), runs on the processor in about
a second and sends nothing anywhere. What it is not sure about is said, not hidden: each opening and each room has a number for how sure it is.
Where the file, onnxruntime or the memory is missing, `look` gives None and the rules of backend/plan_sight.py do the work alone, as before.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

import cv2
import numpy as np

from backend.plan_files import CORES, has_room_for_nets

Grey = np.ndarray
Mask = np.ndarray
OUTSIDE, ROOM, WALL, DOOR, WINDOW, STAIRS, BORDER = range(7)  # BORDER: one room ends and the next begins without a wall, as between a kitchen and the living room it is open to
KINDS = 7
THINGS = ("", "bath", "kitchen", "bed", "seats", "table", "desks", "cupboard")  # what stands in a room tells what it is for
FILE = Path(os.environ.get("OMNISPACE_WALL_MODEL", "") or Path(__file__).parent / "models" / "walls.onnx")
SIDE = 1024  # pixels of the longer side that the net looks at
STEP = 32  # its sizes are multiples of this
TURNS = tuple(int(t) for t in os.environ.get("OMNISPACE_TURNS", "0"))
LEAST_ROOM = 0.0012  # of the whole picture
SHUT = float(os.environ.get("SHUT", 0.5))  # from here on a place is part of a wall, a door or a window
NECK = float(os.environ.get("NECK", 0.45))  # of a usual door: what hangs together only through something narrower than twice that is two rooms
FAINT = float(os.environ.get("FAINT", 0.1))  # less than that between two pieces, and they are one room
OPEN = float(os.environ.get("OPEN", 0.35))  # of the edge of a room
LEAST_OPENING = float(os.environ.get("LEAST_OPENING", 0.4))  # of a usual door
SPECK = float(os.environ.get("SPECK", 3))  # thicknesses of a wall: shorter pieces that stand alone are no walls
THOUGHT = float(os.environ.get("THOUGHT", 1.0))  # an open border is nowhere drawn, so the net is never as sure of it as of a wall: it counts this much more
JOIN = float(os.environ.get("JOIN", 0.35))  # of a usual door: gaps in an opening that are closed


class Opening(NamedTuple):
    """A door, a window or an open border: the line in the middle of the wall from one end to the other, in pixels of the picture that was given."""
    kind: int  # DOOR, WINDOW or BORDER
    a: Tuple[float, float]
    b: Tuple[float, float]
    between: Tuple[int, int]  # the numbers of the rooms on both sides, -1 is outside
    sure: float


class Seen(NamedTuple):
    rooms: np.ndarray  # for each pixel the number of its room, -1 where there is none; up to the middle of the walls
    inner: np.ndarray  # the same up to the walls only
    building: np.ndarray  # for each pixel the number of the building it belongs to, 0 outside: two floors on one sheet are two
    count: int
    openings: List[Opening]
    beside: Dict[Tuple[int, int], float]  # two rooms with a wall between them: how long it is, in pixels
    stairs: List[Tuple[float, float, float, float]]  # x, y, w, d
    things: List[Dict[str, float]]  # for each room, how much of it each of THINGS takes
    sure: List[float]  # for each room
    wall: float  # thickness in pixels
    zoom: float  # the net's pixels for one pixel of the picture
    doubt: float  # on how much of what is not plainly outside the net cannot decide what it is


@functools.cache
def _net() -> Optional[Any]:
    if not FILE.is_file() or not has_room_for_nets():
        return None
    try:
        import onnxruntime
    except ImportError:
        return None
    how = onnxruntime.SessionOptions()
    how.intra_op_num_threads = CORES
    how.log_severity_level = 3
    how.enable_cpu_mem_arena = False  # what was needed once is given back
    how.add_session_config_entry("session.intra_op.allow_spinning", "0")  # waiting threads leave the processor to others
    return onnxruntime.InferenceSession(str(FILE), how, providers=["CPUExecutionProvider"])


def can_see() -> bool:
    return _net() is not None


def shares(picture: Grey, side: int = SIDE) -> Optional[np.ndarray]:
    """For each kind the share of sureness at each pixel, in a smaller picture of the same form."""
    net = _net()
    if net is None:
        return None
    by = side / max(picture.shape)
    high, wide = (max(2 * STEP, round(v * by / STEP) * STEP) for v in picture.shape)
    small = cv2.resize(picture, (wide, high), interpolation=cv2.INTER_AREA if by < 1 else cv2.INTER_LINEAR)
    total: np.ndarray = np.zeros(())
    for turn in TURNS:  # the same plan from several sides: what it sees each time is so, and the rest was chance
        said = net.run(None, {"ink": np.ascontiguousarray(np.rot90(small, turn))[None, None].astype(np.float32) / 255})[0][0]
        if len(said) not in (KINDS, KINDS + len(THINGS)):  # a net from before open borders were learned
            said = np.insert(said, BORDER, -100.0, axis=0)
        parts = [np.exp(some - some.max(0)) for some in (said[:KINDS], said[KINDS:]) if len(some)]  # two questions: what kind of place, and what stands there
        total = total + np.rot90(np.concatenate([some / some.sum(0) for some in parts]), -turn, (1, 2))
    return total / len(TURNS)


def look(picture: Grey, side: int = SIDE) -> Optional[Seen]:
    share = shares(picture, side)
    return None if share is None else understood(share, picture.shape[:2])


def understood(share: np.ndarray, shape: Tuple[int, int]) -> Seen:
    """What the sureness of each kind at each pixel means as rooms and openings."""
    high, wide = share.shape[1:]
    across, down = shape[1] / wide, shape[0] / high  # pixels of the picture for one of the net's
    share = np.concatenate([share[:BORDER], THOUGHT * share[BORDER:KINDS], share[KINDS:]])
    closed = share[WALL] + share[DOOR] + share[WINDOW] + share[BORDER]
    inside = share[ROOM] + share[STAIRS]
    what = share[:KINDS].argmax(0)
    drawn = share[OUTSIDE] < 0.9
    doubt = float((share[:KINDS].max(0)[drawn] < 0.7).mean()) if drawn.any() else 0.0
    wall = _thickness(what == WALL)
    shut = _without_specks(closed > SHUT, wall)
    door = _usual_door(what == DOOR, wall)
    free = ~shut & (inside + closed > share[OUTSIDE])
    core, count = _parted(free, closed, NECK * door, LEAST_ROOM * free.size)
    core, count = _closed_in(core, count, what == OUTSIDE, wall)
    rooms = _to_the_middle(core, what == OUTSIDE, 0.75 * wall + 3)
    openings = [o for kind in (DOOR, WINDOW, BORDER) for o in _openings(_joined(what == kind, wall, door), kind, core, share, wall) if max(abs(o.a[0] - o.b[0]), abs(o.a[1] - o.b[1])) > LEAST_OPENING * door]
    stands = share[KINDS:].argmax(0) if len(share) > KINDS else np.zeros_like(what)
    things = [{THINGS[k]: round(n / max(1, int((core == room).sum())), 3) for k, n in enumerate(np.bincount(stands[core == room], minlength=len(THINGS)).tolist()) if k and n} for room in range(count)]
    sure = [float(inside[core == n].mean()) for n in range(count)]
    steps = (share[STAIRS] > 0.5).astype(np.uint8)
    n_steps, _, facts, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(steps, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)), connectivity=4)
    stairs = [(x * across, y * down, w * across, d * down) for x, y, w, d, size in facts[1:n_steps].tolist() if size > 0.5 * LEAST_ROOM * free.size]

    def as_given(small: np.ndarray) -> np.ndarray:
        return np.asarray(cv2.resize(small, (shape[1], shape[0]), interpolation=cv2.INTER_NEAREST))

    return Seen(
        as_given(rooms), as_given(core), as_given(_buildings(what, core, wall)), count,
        [o._replace(a=(o.a[0] * across, o.a[1] * down), b=(o.b[0] * across, o.b[1] * down)) for o in openings],
        {pair: long * (across + down) / 2 for pair, long in _beside(rooms).items()},
        stairs, things, sure, wall * (across + down) / 2, 2 / (across + down), doubt,
    )


def _without_specks(shut: Mask, wall: float) -> Mask:
    """A letter or a tap that was taken for a wall stands alone in a room."""
    count, pieces, facts, _ = cv2.connectedComponentsWithStats(shut.astype(np.uint8), connectivity=8)
    large = np.maximum(facts[:, cv2.CC_STAT_WIDTH], facts[:, cv2.CC_STAT_HEIGHT]) >= SPECK * wall
    large[0] = False
    return np.asarray(large[pieces])


def _usual_door(doors: Mask, wall: float) -> float:
    """How wide most doors are, in pixels. Pieces of doors count little: half of all that is door lies in doors at least that wide."""
    count, _, facts, _ = cv2.connectedComponentsWithStats(doors.astype(np.uint8), connectivity=8)
    long = np.sort(np.maximum(facts[1:, cv2.CC_STAT_WIDTH], facts[1:, cv2.CC_STAT_HEIGHT]).astype(float))[::-1]
    if not len(long):
        return 5 * wall
    return float(np.clip(long[np.searchsorted(long.cumsum(), long.sum() / 2)], 2 * wall, 12 * wall))


def _joined(here: Mask, wall: float, door: float) -> Mask:
    """An opening that was seen in two or three pieces in one line is one."""
    far = max(3, round(JOIN * door)) | 1
    thin = max(1, round(0.5 * wall))
    small = here.astype(np.uint8)
    level, up = (cv2.morphologyEx(cv2.morphologyEx(small, cv2.MORPH_OPEN, np.ones(one, np.uint8)), cv2.MORPH_CLOSE, np.ones(other, np.uint8)) for one, other in (((1, 2 * thin + 1), (1, far)), ((2 * thin + 1, 1), (far, 1))))
    return np.asarray((small | level | up) > 0)


def _parted(free: Mask, closed: np.ndarray, neck: float, least: float) -> Tuple[np.ndarray, int]:
    """
    The rooms: what hangs together, also when a wall or a door between two of them has a hole. Each place starts from the middle of a space and grows until it meets
    the next one. (number of the room for each pixel or -1, how many)
    """
    far = cv2.distanceTransform(np.pad(free, 1).astype(np.uint8), cv2.DIST_L2, 5)[1:-1, 1:-1]
    count, middles = cv2.connectedComponents((far > neck).astype(np.uint8), connectivity=4)
    whole, pieces, facts, _ = cv2.connectedComponentsWithStats(free.astype(np.uint8), connectivity=4)
    with_middle = np.zeros(whole, bool)
    with_middle[np.unique(pieces[middles > 0])] = True
    lonely = ~with_middle & (facts[:, cv2.CC_STAT_AREA] >= least)  # narrow all over: a cupboard, a shaft
    lonely[0] = False
    number = np.zeros(whole, np.int32)
    number[lonely] = count + np.arange(int(lonely.sum()))
    rooms = np.where(middles > 0, middles, number[pieces]).astype(np.int32)
    near = np.ones((3, 3), np.uint8)
    for _ in range(round(4 * neck) + 4):
        open_ = free & (rooms == 0)
        if not open_.any():
            break
        grown = cv2.dilate(rooms.astype(np.float32), near).astype(np.int32)
        new = open_ & (grown > 0)
        if not new.any():
            break
        rooms[new] = grown[new]
    rooms = _one_again(rooms, closed)
    size = np.bincount(rooms.ravel())
    kept = [k for k in range(1, len(size)) if size[k] >= least]
    of = np.full(len(size), -1, np.int32)
    of[kept] = np.arange(len(kept))
    return np.asarray(of[rooms]), len(kept)


def _one_again(rooms: np.ndarray, closed: np.ndarray) -> np.ndarray:
    """Where two pieces touch and nothing like a wall or a door was seen between them, not even faintly, it was one room with a narrow place."""
    found: Dict[Tuple[int, int], List[float]] = {}
    for one, two, faint in ((rooms[:, :-1], rooms[:, 1:], np.maximum(closed[:, :-1], closed[:, 1:])), (rooms[:-1], rooms[1:], np.maximum(closed[:-1], closed[1:]))):
        at = (one != two) & (one > 0) & (two > 0)
        for a, b, much in zip(one[at].tolist(), two[at].tolist(), faint[at].tolist(), strict=True):
            found.setdefault((min(a, b), max(a, b)), []).append(much)
    of = np.arange(int(rooms.max()) + 1)
    for (a, b), much in found.items():
        if float(np.mean(much)) < FAINT:
            of[of == of[b]] = of[a]
    return np.asarray(of[rooms])


def _closed_in(core: np.ndarray, count: int, outside: Mask, wall: float) -> Tuple[np.ndarray, int]:
    """Only what has walls around it. A place whose edge lies open to the outside for a good part is a yard, or the space between two measures."""
    if not count or not outside.any():
        return core, count
    near = cv2.dilate(outside.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    inner = cv2.erode(np.pad((core >= 0).astype(np.uint8), 1), np.ones((3, 3), np.uint8))[1:-1, 1:-1] > 0
    edge = (core >= 0) & ~inner
    all_of_it = np.bincount(core[edge], minlength=count)
    open_ = np.bincount(core[edge & near], minlength=count)
    kept = np.flatnonzero(open_ < OPEN * np.maximum(1, all_of_it))
    of = np.full(count + 1, -1, np.int32)  # the last one is for -1
    of[kept] = np.arange(len(kept))
    return np.asarray(of[core]), len(kept)


def _buildings(what: np.ndarray, core: np.ndarray, wall: float) -> np.ndarray:
    """What hangs together is one building. Small things far from it, a legend or a title, are none."""
    near = round(1.5 * wall) + 3
    there = ((what != OUTSIDE) & ((core >= 0) | (what != ROOM))).astype(np.uint8)
    _, pieces = cv2.connectedComponents(cv2.morphologyEx(np.pad(there, near), cv2.MORPH_CLOSE, np.ones((near, near), np.uint8)), connectivity=8)
    pieces = pieces[near:-near, near:-near]
    size = np.bincount(pieces[(core >= 0) & (pieces > 0)], minlength=int(pieces.max()) + 1)
    of = np.zeros(len(size), np.int32)
    large = [k for k in np.argsort(-size).tolist() if size[k] > 0.08 * size.max() and k]
    of[large] = np.arange(1, len(large) + 1)
    return np.asarray(of[pieces])


def _thickness(walls: Mask) -> float:
    """Of most walls, in pixels: what is twice as far from the edge as its middle is."""
    if not walls.any():
        return 2.0
    far = cv2.distanceTransform(np.pad(walls, 1).astype(np.uint8), cv2.DIST_L2, 5)
    middle = far[(far > 0) & (far >= cv2.dilate(far, np.ones((3, 3), np.uint8)))]
    return float(max(1.0, 2 * np.median(middle) - 1))


def _to_the_middle(core: np.ndarray, outside: Mask, reach: float) -> np.ndarray:
    """Each room grows into the walls around it until it meets the next one: areas are measured to the middle of the walls, as rooms are kept in the app."""
    if (core < 0).all():
        return core.copy()
    far, which = cv2.distanceTransformWithLabels((core < 0).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    of = np.full(int(which.max()) + 1, -1, np.int32)
    of[which[core >= 0]] = core[core >= 0]
    grown = of[which]
    grown[far > reach] = -1
    if outside.any():
        grown[(core < 0) & (far > cv2.distanceTransform((~outside).astype(np.uint8), cv2.DIST_L2, 5))] = -1  # nearer to the outside than to the room
    return np.asarray(grown)


def _openings(here: Mask, kind: int, core: np.ndarray, share: np.ndarray, wall: float) -> List[Opening]:
    count, pieces, facts, _ = cv2.connectedComponentsWithStats(here.astype(np.uint8), connectivity=8)
    found = []
    high, wide = core.shape
    for k in range(1, count):
        x, y, w, d, size = (int(v) for v in facts[k])
        if max(w, d) < max(6.0, 0.8 * wall) or size < 12:
            continue
        ys, xs = np.nonzero(pieces[y:y + d, x:x + w] == k)
        (cx, cy), (long, deep), turn = cv2.minAreaRect(np.stack([xs + x, ys + y], 1).astype(np.float32))
        turn = np.deg2rad(turn)
        along = np.array([np.cos(turn), np.sin(turn)])
        best = None
        for way, length, thick in ((along, long, deep), (np.array([-along[1], along[0]]), deep, long)):
            side = np.array([-way[1], way[0]])
            rooms = [_at(core, np.array([cx, cy]), way * length * 0.3, side * sign, thick / 2 + 1, wall + 5) for sign in (-1, 1)]
            good = (rooms[0] != rooms[1]) + 0.5 * sum(r >= 0 for r in rooms) + 0.6 * (length >= thick)
            if best is None or good > best[0]:
                best = (good, way, length, rooms)
        assert best is not None
        _, way, length, rooms = best
        if rooms[0] == rooms[1]:  # inside of one room, or outside: a table, or an arc in the air
            continue
        a, b = np.array([cx, cy]) - way * length / 2, np.array([cx, cy]) + way * length / 2
        sure = float(share[kind][y:y + d, x:x + w][pieces[y:y + d, x:x + w] == k].mean())
        found.append(Opening(kind, (float(a[0]), float(a[1])), (float(b[0]), float(b[1])), (rooms[0], rooms[1]), sure))
    return found


def _at(core: np.ndarray, middle: np.ndarray, along: np.ndarray, side: np.ndarray, start: float, reach: float) -> int:
    """The room that is met first beside an opening: most of five looks."""
    met: List[int] = []
    for t in (-1, -0.5, 0, 0.5, 1):
        for far in np.arange(start, start + reach, 1.0):
            x, y = np.round(middle + along * t + side * far).astype(int)
            if not (0 <= y < core.shape[0] and 0 <= x < core.shape[1]):
                break
            if core[y, x] >= 0:
                met.append(int(core[y, x]))
                break
    return max(set(met), key=met.count) if len(met) >= 2 else -1


def _beside(rooms: np.ndarray) -> Dict[Tuple[int, int], float]:
    """Two rooms whose areas touch in the middle of a wall."""
    found: Dict[Tuple[int, int], float] = {}
    for one, two in ((rooms[:, :-1], rooms[:, 1:]), (rooms[:-1], rooms[1:])):
        at = (one != two) & (one >= 0) & (two >= 0)
        pairs, long = np.unique(np.sort(np.stack([one[at], two[at]], 1), 1), axis=0, return_counts=True)
        for (a, b), n in zip(pairs.tolist(), long.tolist(), strict=True):
            found[a, b] = found.get((a, b), 0.0) + n
    return found
