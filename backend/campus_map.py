"""
The map of a campus, as it hangs at the gate or stands on the website: where each building is, what shape it has and what it is called.

A floor plan has walls, a map has filled shapes. So the colours that fill something are looked for, and each closed shape of one colour is a building, a ground or a
parking place. The roads have one colour too, but they are long and thin and go round everything. A shape without a colour counts when a name stands in it.
The words come from backend/word_reading.py.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterator, List, NamedTuple, Optional, Sequence, Tuple

import cv2
import numpy as np

from backend.plan_labels import spelled
from backend.word_reading import Seen

SIDE = 2400  # pixels of the longer side that are looked at
LEAST, MOST = 0.00005, 0.05  # of the map: smaller is a symbol, larger is the land itself

# What stands on a map besides houses, with how high it is in metres. The first that fits counts.
_KINDS = [(kind, re.compile(rf"\b(?:{words})\b", re.IGNORECASE), high) for kind, words, high in (
    ("water", r"ponds?|lakes?|swimming ?pool|pool|fountain|river|tank", 0.2),
    ("dining", r"din+ing|mess|canteen|cafeteria|food ?court|restaurant|cafe", 5.0),
    ("shop", r"shopping|shops?|store|market|bank|post ?office", 5.0),
    ("parking", r"parking|car ?park|garage", 0.2),
    ("green", r"gardens?|forest|lawn|park|plantation|nursery|green", 0.4),
    ("ground", r"grounds?|courts?|track|stadium|cricket|football|volley ?ball|basket ?ball|tennis|kho|playground|field|oval", 0.2),
    ("gate", r"gate|entrance|entry|exit|security", 5.0),
    ("theatre", r"(?:open ?air|amphi) ?theat(?:re|er)", 3.0),
    ("hostel", r"hostels?|dormitor(?:y|ies)|residence|boys|girls hostel|quarters|residency|guest ?house|block", 13.0),
    ("teaching", r"facult(?:y|ies)|colleges?|departments?|schools?|institutes?|academic|lecture|class|laborator(?:y|ies)|labs?|workshops?|w/?s|centre|center|library|vidyalaya|academy|studies|fo[a-z]{1,3}|fssh|fadp", 13.0),
    ("office", r"offices?|administration|admin|health|hospital|lounge|information|visitors?", 5.0),
)]
USUAL_HEIGHT = 9.0


class Place(NamedTuple):
    name: str  # what is written on it, "" when nothing is
    kind: str  # one of _KINDS, or "building"
    shape: List[Tuple[int, int]]  # the corners, in pixels of the picture
    colour: str  # #rrggbb as on the map, "" for a shape without one
    high: float  # metres, guessed from the kind
    sure: float  # of the name


class Road(NamedTuple):
    line: List[Tuple[int, int]]  # around it, in pixels of the picture
    holes: List[List[Tuple[int, int]]]  # the land that it goes round


class CampusMap(NamedTuple):
    places: List[Place]
    roads: List[Road]
    metre: float  # pixels for a metre, 0 when nothing on the map tells
    metre_from: str  # what told it


class _Piece(NamedTuple):
    colour: int
    x: int
    y: int
    w: int
    d: int
    full: np.ndarray  # without holes
    own: np.ndarray
    area: int
    road: bool


def read(picture: np.ndarray, seen: Sequence[Seen]) -> CampusMap:
    """`picture` in colour (blue, green, red), `seen` the words in its pixels. The places from the top to the bottom. None: this is no map with filled shapes."""
    short = key_of(seen)
    zoom = min(1.0, SIDE / max(picture.shape))
    small = picture if zoom == 1 else cv2.resize(picture, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_AREA)
    words = [s._replace(x=s.x * zoom, y=s.y * zoom, w=s.w * zoom, h=s.h * zoom) for s in seen if len(re.findall(r"[^\W_]", s.text)) > 1]
    which, colours, paper = _filled(small)
    if not colours:
        return CampusMap([], [], 0.0, "")
    _with_their_words(which, len(colours), words)
    pieces = [p for n in range(len(colours)) for p in _pieces(cv2.morphologyEx((which == n).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)), n, LEAST)]
    road = np.zeros(len(colours))
    for p in pieces:
        road[p.colour] += p.area if p.road else 0
    roads: List[Road] = []
    if road.max() > 0:  # short pieces of road have the colour of the roads
        of_roads = int(road.argmax())
        alike = [p for p in pieces if p.colour == of_roads and not p.road]
        mask = which == of_roads
        if sum(p.area for p in alike) > road.max():  # some maps give houses nearly the same colour: then only what has the form of a road is one
            mask = np.zeros_like(mask)
            for p in pieces:
                if p.colour == of_roads and p.road:
                    mask[p.y:p.y + p.d, p.x:p.x + p.w] |= p.own
            pieces = [p for p in pieces if p.colour != of_roads or not p.road]
        else:
            pieces = [p for p in pieces if p.colour != of_roads]
        roads = _roads(mask, zoom)
    bare = [p for p in _pieces(_bare(paper, words), -1, 0.00012) if p.area < 0.004 * paper.size and not p.road and p.area > 0.45 * p.w * p.d]
    owner = np.zeros(paper.shape, np.int32)
    kept: List[_Piece] = []
    for p in sorted(pieces, key=lambda p: -p.area) + sorted(bare, key=lambda p: -p.area):
        there = owner[p.y:p.y + p.d, p.x:p.x + p.w]
        if p.area > MOST * paper.size or (there[p.full] > 0).mean() > 0.3:  # inside of another one, or the ground around others
            continue
        if p.colour < 0 and cv2.countNonZero((which[p.y:p.y + p.d, p.x:p.x + p.w] >= 0).astype(np.uint8) * p.full) > 0.05 * p.area:
            continue  # a plot of land with houses on it
        kept.append(p)
        there[p.full & (there == 0)] = len(kept)
    inside: Dict[int, List[Seen]] = {}
    for s in words:
        part = owner[max(0, round(s.y - s.h / 2)):round(s.y + s.h / 2) + 1, max(0, round(s.x - s.w / 2)):round(s.x + s.w / 2) + 1]
        count = np.bincount(part.ravel(), minlength=len(kept) + 1)
        if part.size and len(count) > 1 and count[1:].max() > 0.3 * part.size:
            inside.setdefault(int(count[1:].argmax()), []).append(s)
    found = []
    for n, p in enumerate(kept):
        said = inside.get(n, [])
        if not said and (p.colour < 0 or p.area < 0.00022 * paper.size):
            continue
        name = _in_full(_name(said), short)
        if p.colour < 0 and not _kind(name)[0]:  # a frame around some words
            continue
        kind, high = _kind(name)
        edges, _ = cv2.findContours(np.pad(p.full, 1).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        line = cv2.approxPolyDP(max(edges, key=cv2.contourArea), 0.0011 * max(paper.shape), True)[:, 0]
        if len(line) < 3:
            continue
        colour = "" if p.colour < 0 else "#{2:02x}{1:02x}{0:02x}".format(*(int(v) for v in colours[p.colour]))
        found.append(Place(name, kind or "building", [(round((x + p.x - 1) / zoom), round((y + p.y - 1) / zoom)) for x, y in line.tolist()], colour, high, min((s.sure for s in said), default=0.0)))
    found = _without_names([f for f in found if f.name or not _goes_round(f, found)])
    found.sort(key=lambda f: (min(y for _, y in f.shape), min(x for x, _ in f.shape)))
    return CampusMap(found, roads, *_metre(found))


def _goes_round(ring: Place, found: Sequence[Place]) -> bool:
    """The bank of a pond, the seats around a court: a shape without a name that goes round another one and is no house."""
    line = np.array(ring.shape, np.float32)
    hull = cv2.convexHull(line)
    return bool(cv2.contourArea(line) < 0.6 * cv2.contourArea(hull)) and any(
        cv2.pointPolygonTest(hull, tuple(float(v) for v in np.mean(np.array(other.shape), 0)), False) > 0 for other in found if other is not ring)


def _without_names(found: List[Place]) -> List[Place]:
    """A map gives one colour to what is alike, so a shape without a name is what most of its colour are."""
    alike: Dict[str, List[Place]] = {}
    for f in found:
        if f.name and f.kind != "building":
            alike.setdefault(f.colour, []).append(f)
    made = []
    for f in found:
        others = alike.get(f.colour, [])
        if not f.name and len(others) > 2:
            low = [o for o in others if o.high < 1]
            f = f._replace(kind="ground", high=0.2) if len(low) > len(others) / 2 else f._replace(high=float(np.median([o.high for o in others if o.high >= 1])))
        made.append(f)
    return made


def _roads(mask: np.ndarray, zoom: float) -> List[Road]:
    """The lines beside and across the roads are ink: what is narrower than that is closed."""
    whole = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    edges, order = cv2.findContours(whole, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    found = []

    def line(edge: np.ndarray) -> List[Tuple[int, int]]:
        return [(round(x / zoom), round(y / zoom)) for x, y in cv2.approxPolyDP(edge, 1.2, True)[:, 0].tolist()]

    for n, edge in enumerate(edges):
        if order[0][n][3] >= 0 or cv2.contourArea(edge) < 0.00003 * mask.size or len(line(edge)) < 3:
            continue
        holes, k = [], int(order[0][n][2])
        while k >= 0:
            if cv2.contourArea(edges[k]) > 0.00002 * mask.size and len(inner := line(edges[k])) > 2:
                holes.append(inner)
            k = int(order[0][k][0])
        found.append(Road(line(edge), holes))
    return found


# What has the same size everywhere -> how long and how wide it is in metres
_ALWAYS = [(re.compile(words, re.IGNORECASE), long, wide) for words, long, wide in (
    (r"cricket", 137.0, 130.0), (r"football|athletic|track|stadium", 177.0, 93.0), (r"(?<!table )tennis", 36.6, 34.0), (r"basket ?ball", 32.0, 19.0), (r"volley ?ball", 24.0, 15.0),
)]
_USUAL_LENGTH = 50.0  # metres of a house on a campus


def _metre(found: Sequence[Place]) -> Tuple[float, str]:
    """From the largest sports ground, because these are alike everywhere. Without one from how long houses are, which is only a guess."""
    def size(p: Place) -> Tuple[float, float]:
        _, sides, _ = cv2.minAreaRect(np.array(p.shape, np.float32))
        return max(sides), min(sides)

    grounds = [(size(p)[0] / long, p) for p in found for words, long, wide in _ALWAYS if words.search(p.name) and 0.7 < size(p)[0] / max(1.0, size(p)[1]) / (long / wide) < 1.4]
    if grounds:
        metre, ground = max(grounds, key=lambda g: size(g[1])[0])
        return metre, ground.name
    houses = [size(p)[0] for p in found if p.high > 4]
    return (float(np.median(houses)) / _USUAL_LENGTH, "houses") if len(houses) > 3 else (0.0, "")


def _filled(small: np.ndarray) -> Tuple[np.ndarray, List[np.ndarray], np.ndarray]:
    """(for each pixel the number of its colour or -1; the colours that fill something, blue, green, red; where there is paper)"""
    lab = cv2.cvtColor(cv2.medianBlur(small, 3), cv2.COLOR_BGR2LAB).astype(np.float32)
    weight = np.array([1, 1, 0.5], np.float32)  # yellow comes out of a JPEG in many shades
    coarse = (lab[..., 0] // 10).astype(int) * 1024 + (lab[..., 1] // 8).astype(int) * 32 + (lab[..., 2] // 16).astype(int)
    paper = lab[coarse == np.bincount(coarse.ravel()).argmax()].mean(0)
    far = (np.abs(lab - paper) * weight).sum(2)
    plain = (far > 18) & (lab[..., 0] > 70)  # darker than that is ink
    inner = cv2.erode(plain.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    counts = np.bincount(coarse[inner]) if inner.any() else np.zeros(1, int)
    colours: List[np.ndarray] = []
    for k in np.argsort(-counts):
        if counts[k] < 0.00012 * far.size or len(colours) == 24:
            break
        one = lab[inner & (coarse == k)].mean(0)
        if all((np.abs(one - other) * weight).sum() > 26 for other in colours):
            colours.append(one)
    if not colours:
        return np.full(far.shape, -1), [], far <= 18
    near = np.stack([(np.abs(lab - c) * weight).sum(2) for c in colours])
    which = np.where(plain & (near.min(0) < 34), near.argmin(0), -1)
    return which, [cv2.cvtColor(np.clip(c, 0, 255).astype(np.uint8)[None, None], cv2.COLOR_LAB2BGR)[0, 0] for c in colours], far <= 18


def _with_their_words(which: np.ndarray, colours: int, words: Sequence[Seen]) -> None:
    """What is written on a shape belongs to it, also where the words stand in a white box."""
    for s in words:
        x0, y0, x1, y1 = s.x - s.w / 2, s.y - s.h / 2, s.x + s.w / 2, s.y + s.h / 2
        left, top = max(0, round(x0 - 9)), max(0, round(y0 - 9))
        around = which[top:round(y1 + 9), left:round(x1 + 9)]
        box = slice(max(0, round(y0 - 2) - top), round(y1 + 2) - top), slice(max(0, round(x0 - 2) - left), round(x1 + 2) - left)
        ring = np.ones(around.shape, bool)
        ring[box] = False
        count = np.bincount(around[ring] + 1, minlength=colours + 1)
        most = int(count[1:].argmax())
        if count[most + 1] > 0.45 * max(1, int(ring.sum())):
            around[box] = most
        elif not _aslant(s) and count[most + 1] > 0.7 * max(1, int(count[1:].sum())):  # a small house: its name is as wide as the house, which shows on two sides of it
            same = (around == most) & ring
            above, below = same[:box[0].start].any(0), same[box[0].stop:].any(0)
            before, after = same[:, :box[1].start].any(1), same[:, box[1].stop:].any(1)
            if (above & below).sum() > 0.25 * s.w:
                around[box[0], np.flatnonzero(above & below).min():np.flatnonzero(above & below).max() + 1] = most
            elif (before & after).sum() > 0.25 * s.h:
                around[np.flatnonzero(before & after).min():np.flatnonzero(before & after).max() + 1, box[1]] = most


def _aslant(s: Seen) -> bool:
    """Written neither level nor upright: then its box reaches over what stands beside it."""
    return len(s.text) > 4 and max(s.w, s.h) < 0.35 * len(s.text) * min(s.w, s.h)


def _bare(paper: np.ndarray, words: Sequence[Seen]) -> np.ndarray:
    """Paper, also under the words: a house that has only an outline."""
    free = paper.astype(np.uint8)
    for s in words:
        part = free[max(0, round(s.y - s.h / 2)):round(s.y + s.h / 2), max(0, round(s.x - s.w / 2)):round(s.x + s.w / 2)]
        if part.size and part.mean() > 0.3:
            part[:] = 1
    return free


def _pieces(mask: np.ndarray, colour: int, least: float) -> Iterator[_Piece]:
    side = max(mask.shape)
    count, numbers, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
    for n in range(1, count):
        x, y, w, d, area = (int(v) for v in stats[n])
        if area < least * mask.size:
            continue
        own = (numbers[y:y + d, x:x + w] == n).astype(np.uint8)
        wide = 2 * float(cv2.distanceTransform(np.pad(own, 1), cv2.DIST_L2, 3).max())
        edges, _ = cv2.findContours(own, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        full = np.zeros_like(own)
        cv2.drawContours(full, edges, -1, 1, -1)
        long = max(w, d)
        # A road is long, thin everywhere, and fills little of the land that it goes round. A single straight one fills its box, and no house is twelve times as long as it is wide.
        road = long > 0.05 * side and wide < 0.03 * side and area < 0.25 * long ** 2 and (area < 0.35 * w * d or long > 12 * wide)
        yield _Piece(colour, x, y, w, d, full > 0, own > 0, int(full.sum()), road)


def _name(said: List[Seen]) -> str:
    lines: List[List[Seen]] = []
    for s in sorted(said, key=lambda s: s.y):
        if lines and s.y - lines[-1][-1].y < 0.6 * min(s.h, lines[-1][-1].h):
            lines[-1].append(s)
        else:
            lines.append([s])
    return re.sub(r"\s+", " ", " ".join(spelled(s.text) for line in lines for s in sorted(line, key=lambda s: s.x))).strip(" .,;:-")[:100]


def _in_full(name: str, short: Dict[str, str]) -> str:
    """FOP (SKPCPER) is the Faculty of Pharmacy (SKPCPER), when the map says what FOP means. A reader sees "FO ET" now and then."""
    for few, many in short.items():
        name = re.sub(r"\b" + r" ?".join(few) + r"\b", lambda _, many=many: many, name)  # type: ignore[misc]
    return name[:100]


def _kind(name: str) -> Tuple[str, float]:
    return next(((kind, high) for kind, words, high in _KINDS if words.search(name)), ("", USUAL_HEIGHT))


def is_a_map(found: Sequence[Place]) -> bool:
    """A floor plan has names of rooms, and few shapes that are filled with a colour. A map has many, with the names of houses."""
    named = [p for p in found if p.name and p.kind != "building"]
    return len(found) >= 6 and len(named) >= 4 and len({p.colour for p in found}) >= 2


def key_of(words: Sequence[Seen]) -> Dict[str, str]:
    """What the short names mean, when the map has a list of them: "FOP: Faculty of Pharmacy"."""
    found: Dict[str, str] = {}
    lines = sorted(words, key=lambda s: (s.y, s.x))
    for s in lines:
        m: Optional[Any] = re.match(r"([A-Z]{2,6})\s*[:=-]\s*(.*)", s.text)
        if not m:
            continue
        text = m[2] or next((o.text for o in lines if o is not s and abs(o.y - s.y) < 0.6 * s.h and 0 < o.x - s.x < 12 * s.w), "")
        if len(text) > 5:
            found[m[1]] = spelled(text)
    return found
