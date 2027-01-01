"""
The walls, doors, windows and stairs of a floor plan as our own small net sees them, and what follows from that: the rooms, which of them have a door between them,
and which only share a wall.

The net says for each pixel what is there. It learned that from invented drawings only (training/train_walls.py, training/wall_drawings.py), runs on the processor in about
a second and sends nothing anywhere. What it is not sure about is said, not hidden: each opening and each room has a number for how sure it is.
Where the file or onnxruntime is missing, `look` gives None and the rules of backend/plan_sight.py do the work alone, as before.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

import cv2
import numpy as np

from backend.plan_files import CORES

Grey = np.ndarray
Mask = np.ndarray
OUTSIDE, ROOM, WALL, DOOR, WINDOW, STAIRS = range(6)
FILE = Path(os.environ.get("OMNISPACE_WALL_MODEL", "") or Path(__file__).parent / "models" / "walls.onnx")
SIDE = 1024  # pixels of the longer side that the net looks at
STEP = 32  # its sizes are multiples of this
TURNS = tuple(int(t) for t in os.environ.get("OMNISPACE_TURNS", "0"))
LEAST_ROOM = 0.0012  # of the whole picture


class Opening(NamedTuple):
    """A door or a window: the line in the middle of the wall from one end to the other, in pixels of the picture that was given."""
    kind: int  # DOOR or WINDOW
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
    sure: List[float]  # for each room
    wall: float  # thickness in pixels
    zoom: float  # the net's pixels for one pixel of the picture


@functools.cache
def _net() -> Optional[Any]:
    if not FILE.is_file():
        return None
    try:
        import onnxruntime
    except ImportError:
        return None
    how = onnxruntime.SessionOptions()
    how.intra_op_num_threads = CORES
    how.log_severity_level = 3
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
    total = np.zeros((6, high, wide), np.float32)
    for turn in TURNS:  # the same plan from several sides: what it sees each time is so, and the rest was chance
        said = net.run(None, {"ink": np.ascontiguousarray(np.rot90(small, turn))[None, None].astype(np.float32) / 255})[0][0]
        said = np.exp(said - said.max(0))
        total += np.rot90(said / said.sum(0), -turn, (1, 2))
    return total / len(TURNS)


def look(picture: Grey, side: int = SIDE) -> Optional[Seen]:
    share = shares(picture, side)
    return None if share is None else understood(share, picture.shape[:2])


def understood(share: np.ndarray, shape: Tuple[int, int]) -> Seen:
    """What the sureness of each kind at each pixel means as rooms and openings."""
    high, wide = share.shape[1:]
    across, down = shape[1] / wide, shape[0] / high  # pixels of the picture for one of the net's
    closed = share[WALL] + share[DOOR] + share[WINDOW]
    inside = share[ROOM] + share[STAIRS]
    free = (inside > closed) & (inside > share[OUTSIDE])
    count, pieces, facts, _ = cv2.connectedComponentsWithStats(free.astype(np.uint8), connectivity=4)
    kept = [k for k in range(1, count) if facts[k, cv2.CC_STAT_AREA] >= LEAST_ROOM * free.size]
    number = np.full(count, -1, np.int32)
    number[kept] = np.arange(len(kept))
    core = number[pieces]
    what = share.argmax(0)
    wall = _thickness(what == WALL)
    rooms = _to_the_middle(core, what == OUTSIDE, 0.75 * wall + 3)
    openings = [o for kind in (DOOR, WINDOW) for o in _openings(what == kind, kind, core, share, wall)]
    sure = [float(inside[core == n].mean()) for n in range(len(kept))]
    steps = (share[STAIRS] > 0.5).astype(np.uint8)
    n_steps, _, facts, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(steps, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)), connectivity=4)
    stairs = [(x * across, y * down, w * across, d * down) for x, y, w, d, size in facts[1:n_steps].tolist() if size > 0.5 * LEAST_ROOM * free.size]

    def as_given(small: np.ndarray) -> np.ndarray:
        return np.asarray(cv2.resize(small, (shape[1], shape[0]), interpolation=cv2.INTER_NEAREST))

    return Seen(
        as_given(rooms), as_given(core), as_given(_buildings(what, core, wall)), len(kept),
        [o._replace(a=(o.a[0] * across, o.a[1] * down), b=(o.b[0] * across, o.b[1] * down)) for o in openings],
        {pair: long * (across + down) / 2 for pair, long in _beside(rooms).items()},
        stairs, sure, wall * (across + down) / 2, 2 / (across + down),
    )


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
