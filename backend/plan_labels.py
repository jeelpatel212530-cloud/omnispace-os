"""
What is written on a floor plan, and where: the labels of the rooms among measures, notes about the floor and marks for doors and windows.
A label in an open space says that there is a room of its own, and the areas and measures in the rooms say how large everything is.
"""

from __future__ import annotations

import collections
import difflib
import functools
import itertools
import re
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple, Union

import numpy as np

from backend import word_reading
from backend.word_reading import Seen

Box = Tuple[float, float, float, float]
TRUSTED = 0.85  # how sure the reading of a label has to be before it changes the rooms

_FLOORING = re.compile(r"\b(?:tiles?|t[il1]+es|porcelain|vitrified|ceramic|marble|granite|kota|flooring|skirting|dado|deep|mounted|mirror|f\.? ?f\.?(?: ?l)?)\b|[\dGO]{2} ?[cm]m\b|\b[cm]m ?[x×*]|(?<!\w)[±+=-] ?\d", re.IGNORECASE)
_NUMBER = re.compile(r"[\d\s.,:;+±=°'\"*/()|~_-]+")
_AREA = re.compile(r"(\d{1,4}(?:[.,]\d{1,2})?|\d{3,5}) ?(?:[s58][qo0][.,]? ?(?:m(?:tr?s?)?|ft)|m2|m²|sq\.? ?(?:m|ft)\w*)(?![a-z])\.?", re.IGNORECASE)
_MARK = re.compile(r"(?:D|W|V|M|DW|WD|SD|MD|VT|KW|FD|GD|RS|SW|FW|LW)[-. ]?\d{1,2}[A-Z]?", re.IGNORECASE)
_FIXTURE = re.compile(r"^(?:p\.? ?duct|duct|shaft|ohd|up|dn|down|ref|sink|ac|tv|dg|ups|meter)$", re.IGNORECASE)  # they have a kind, but stand inside of another room
_SIGN = r"[\u3020-\u30ff\u4e00-\u9fff]"  # a letter of Chinese or Japanese. One alone beside other writing is a piece of a line
_SHAPES = r"[\[\]|\u2500-\u25ff\u3000-\u301f]+"  # boxes and corners are always one
# Words on plans, as they are written. One that is read with a wrong letter or a gap ("DINNG", "HO STEL") becomes the right one.
_KNOWN = """academy activity admin automobile campus cricket farmer fountain marine medicinal vehicle vidyalaya vigyan administration amphitheatre anatomy archive assembly assistant atrium auditorium badminton balcony bathroom battery bedroom biology block boardroom boys building cabin cafe cafeteria
canteen center centre central chamber changing chemistry class classroom common computer conference control corridor counter court dean department design dining director discussion dormitory drawing dressing
electrical electronics engineering entrance equipment examination executive exhibition faculty football foyer garden gate generator girls ground guest gymnasium health hostel house incubation information international
janitor journal kitchen laboratory ladies laundry lecture library living lobby locker lounge machine maintenance management mechanical medical medicine meeting multipurpose nursery nursing office open pantry
parking passage pharmacy physics placement playground porch prayer president principal printing professor quarters reading reception records registrar research residency robotics room science secretary security
seminar server shopping shower sports staff stair stairs staircase stationery storage store student studio study swimming switch technology tennis terrace theatre toilet training tutorial university utility vestibule
visitors waiting warden warehouse washroom wellness workshop workstation verandah veranda volleyball""".split()


class Label(NamedTuple):
    words: str  # line by line
    kind: str
    x: float  # the middle
    y: float
    w: float
    h: float
    sure: float = 1.0
    area: float = 0.0  # square metres as they are written below the name; 1244 may be 12.44


@functools.cache
def _nearly(word: str) -> str:
    """The word of a plan that this was, or nothing. Short words and numbers stay: there one letter makes another word."""
    if len(word) < 5 or not word.isalpha() or word in _KNOWN or word.removesuffix("s") in _KNOWN:
        return word if word.removesuffix("s") in _KNOWN else ""
    close = difflib.get_close_matches(word, [k for k in _KNOWN if abs(len(k) - len(word)) <= 2 and len(k) >= 5], 2, 0.8)
    return close[0] if close and (len(close) == 1 or difflib.SequenceMatcher(None, word, close[0]).ratio() > difflib.SequenceMatcher(None, word, close[1]).ratio()) else ""


def _with_gap(m: re.Match[str]) -> str:
    """Seminarroom: two words of plans whose gap was not seen."""
    word = m[0].lower()
    end = next((e for e in ("room", "hall", "office", "area", "block", "lab") if word.endswith(e)), "")
    return f"{m[0][:-len(end)]} {m[0][-len(end):]}" if end and word not in _KNOWN and word[:-len(end)] in _KNOWN else m[0]


def spelled(text: str) -> str:
    """As it stands on the plan, as far as the words of plans tell."""
    text = re.sub(rf"^{_SHAPES}|{_SHAPES}$", "", text).strip()
    if re.search(r"[A-Za-z0-9]", text) and not re.search(rf"{_SIGN}{{2}}", text):
        text = re.sub(rf"^{_SIGN} ?|(?<=[A-Za-z0-9.]) ?{_SIGN}$", "", text)  # "204コ": the corner of a desk beside the number
    if re.search(r"[A-Za-z]{3}", text):
        text = re.sub(r"^[\s_–—-]+|[\s_–—-]+$", "", text)  # "Canteen]", "-Stairs 1": what it touches
    text = re.sub(r"(?<=[A-Za-z]{4})(?=\d)", " ", text)  # BEDROOM03
    text = re.sub(r"[A-Za-z]{7,}", _with_gap, text)
    text = re.sub(r"(room|lab|hall|office|toilet|bath|store) ?(?:[OCDQ0][IL|]|[OQ]1)$", r"\1 01", text, flags=re.IGNORECASE)  # BEDROOM CI; "LAB C1" stays, it can be a number
    parts = text.split(" ")
    joined: List[str] = []
    for part in parts:
        start = re.match(r"[A-Za-z]*", part)[0].lower()  # type: ignore[index]  # also of "CK-D" in "BLO CK-D"
        before = joined[-1].lower() if joined and joined[-1].isalpha() else ""
        if before and start and not (before in _KNOWN and start in _KNOWN) and ((before + start) in _KNOWN or (len(before + start) > 8 and before not in _KNOWN and start not in _KNOWN and _nearly(before + start))):
            joined[-1] += part
        else:
            joined.append(part)

    def one(m: re.Match[str]) -> str:
        word = m[0]
        right = _nearly(word.lower())
        if not right or right == word.lower():
            return word
        return right.upper() if word.isupper() or sum(c.isupper() for c in word) > len(word) / 2 else right.capitalize() if word[0].isupper() else right

    return re.sub(r"[A-Za-z]{5,}", one, " ".join(joined))


def area(text: str) -> float:
    """Square metres, 0 when none are written. The point is easily lost: 1244 is 12.44, and the sizes of the rooms decide (see metre_of)."""
    m = _AREA.search(text)
    if not m or re.search(r"ft", m[0], re.IGNORECASE):
        return 0.0
    return float(m[1].replace(",", "."))


def labels(seen: Sequence[Seen], kind_of: Callable[[str], str], measured: bool = False, rooms: Sequence[List[Box]] = ()) -> List[Label]:
    """
    The names of rooms: lines with a word for a kind of room, and what belongs to them above and below. `kind_of`: the kind that words speak of, or nothing.
    `measured`: the plan is full of measures, so a number below a name is a piece of one and no room number. `rooms`: as far as they are known. What stands in two rooms is never one name.
    """
    lines = [s._replace(text=spelled(s.text)) for s in seen]
    if rooms:
        lines = [piece for s in lines for piece in _in_their_rooms(s, rooms, kind_of)]
    home = {s: next((n for n, room in enumerate(rooms) if _within(s, room)), -1) for s in lines}

    def one_name(a: Seen, b: Seen, high: float = 0.6) -> bool:
        return (home[a] == home[b] or min(home[a], home[b]) < 0) and _belongs(a, b, high)

    often: Dict[str, int] = {}
    for s in lines:
        often[s.text] = often.get(s.text, 0) + 1
    upright = [s for s in lines if s.h < 1.6 * s.w or len(s.text) < 3]
    names = [s for s in upright if re.search(r"[A-Za-z]{2}", s.text) and not _FLOORING.search(s.text) and not _AREA.search(s.text) and not (_MARK.fullmatch(s.text) and len(s.text) < 6)]
    numbers = [s for s in upright if re.fullmatch(r"[A-Z]{0,3}[-. ]?\d{2,4}[A-Z]?", s.text) and often[s.text] == 1]
    groups: List[List[Seen]] = []
    for s in sorted(names, key=lambda s: (s.y, s.x)):
        near = [g for g in groups if any(one_name(s, o) for o in g)]
        joined = [s, *itertools.chain.from_iterable(near)]
        groups = [g for g in groups if not any(g is n for n in near)] + [joined]
    found = []
    for g in groups:
        g.sort(key=lambda s: (s.y, s.x))
        text = "\n".join(s.text for s in g)
        kind = kind_of(text)
        if not kind or all(_FIXTURE.match(s.text.strip(" .")) for s in g):
            continue
        # What only stands near it, read badly or a piece of a measure, is no part of the name.
        own = [s for s in g if kind_of(s.text) or s.sure >= TRUSTED and not re.search(r"\d[.,]\d{2}", s.text) and not (measured and re.search(r"\d{3}", s.text))]
        if len(own) < len(g) and kind_of("\n".join(s.text for s in own)) == kind:
            g = own
        if not re.search(r"\d", "".join(s.text for s in g)):
            beside = [n for n in numbers if any(one_name(n, o) for o in g) and not (measured and n.y > g[0].y)]
            # About as high as the name. In the same room one number may differ more: the tail of a y or a piece of a desk beside it makes a line look higher.
            g += [n for n in beside if any(one_name(n, o, 0.8) for o in g)] or [n for n in beside if len(beside) == 1 and home[n] >= 0 and len(n.text) < 4]
        g.sort(key=lambda s: (s.y, s.x))
        x0, y0, x1, y1 = min(s.x - s.w / 2 for s in g), min(s.y - s.h / 2 for s in g), max(s.x + s.w / 2 for s in g), max(s.y + s.h / 2 for s in g)
        below = [s for s in lines if area(s.text) and -0.5 * s.h < s.y - y0 < y1 - y0 + 3 * s.h and abs(s.x - (x0 + x1) / 2) < (x1 - x0) / 2 + s.h]
        found.append(Label("\n".join(s.text for s in g), kind, (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0, min(s.sure for s in g), area(below[0].text) if below else 0.0))
    return found


def _in_their_rooms(s: Seen, rooms: Sequence[List[Box]], kind_of: Callable[[str], str]) -> List[Seen]:
    """The names of small rooms beside each other nearly touch, and are read as one line. It is cut at the walls, when each piece is the name or the number of a room."""
    left, right = s.x - s.w / 2, s.x + s.w / 2
    spans = []
    for room in rooms:
        here = [(max(left, x), min(right, x + w)) for x, y, w, d in room if y <= s.y <= y + d and min(right, x + w) - max(left, x) > 1.5 * s.h]
        if here:
            spans.append((min(a for a, _ in here), max(b for _, b in here)))
    spans.sort()
    joints = [i for i in range(1, len(s.text)) if s.text[i] == " " or s.text[i - 1].islower() and s.text[i].isupper()]
    if s.h > s.w or len(spans) < 2 or len(joints) < len(spans) - 1:
        return [s]
    cuts = [0]
    for (_, end), (start, _) in itertools.pairwise(spans):
        at = ((end + start) / 2 - left) / s.w * len(s.text)
        cuts.append(min(joints, key=lambda i: abs(i - at)))
        if abs(cuts[-1] - at) > 3:
            return [s]
    words = [s.text[i:j].strip() for i, j in itertools.pairwise([*cuts, len(s.text)])]
    if not all(re.fullmatch(r"[A-Z]?\d{2,4}[A-Z]?", w) or kind_of(w) for w in words):
        return [s]
    return [s._replace(text=w, x=(a + b) / 2, w=b - a) for w, (a, b) in zip(words, spans, strict=True)]


def _belongs(a: Seen, b: Seen, high: float = 0.6) -> bool:
    """Two lines of one label: close above each other, or beside each other in one line, and about as high."""
    h = max(a.h, b.h)
    if min(a.h, b.h) < high * h:
        return False
    beside = min(a.x + a.w / 2, b.x + b.w / 2) - max(a.x - a.w / 2, b.x - b.w / 2)
    gap = abs(a.y - b.y) - (a.h + b.h) / 2
    return gap < 0.9 * h and beside > 0.3 * min(a.w, b.w) or abs(a.y - b.y) < 0.5 * h and beside > -1.2 * h


def read_and_used(picture: np.ndarray, fine: Optional[np.ndarray], rooms: List[List[Box]], wall: float, seen: Optional[List[Seen]] = None) -> Tuple[List[List[Box]], Dict[int, Tuple[str, float]], float]:
    """`seen`: words that are known already. (the rooms, also those that only their names show; what is written in them and how sure that is; pixels for a metre or 0). All in the pixels of `picture`."""
    from backend import plan_sight
    from backend.plan_reading import understood
    from backend.solid_walls import only_walls
    by = 1.0 if fine is None else fine.shape[1] / picture.shape[1]
    seen = seen if seen is not None else [Seen(s.text, s.x / by, s.y / by, s.w / by, s.h / by, s.sure) for s in word_reading.words(picture if fine is None else fine)]
    if not seen:
        return rooms, {}, 0.0
    ink = plan_sight.ink_of(picture)
    metre = metre_from_measures(ink, seen)
    measured = bool(metre)
    found = labels(seen, lambda words: understood(words).kind, measured, rooms)
    metre = metre or metre_from_the_whole(seen, rooms, wall)
    sure = [s for s in found if s.sure >= TRUSTED and not _FIXTURE.match(s.words)]
    homes = [next((n for n, room in enumerate(rooms) if _within(s, room)), -1) for s in sure]
    if len(set(homes)) < len(homes) or -1 in homes:
        filled = only_walls(picture)
        lines = plan_sight.long_lines(picture, ink)
        firm = lines if filled is None else filled < 128
        rooms = parted(rooms, sure, firm, wall)
        rooms = [*rooms, *([box] for box in around(sure, rooms, firm, lines, wall, metre))]
    said: Dict[int, Tuple[str, float]] = {}
    for s in sorted(found, key=lambda s: s.sure):  # the surest last, so that it stays
        n = next((n for n, room in enumerate(rooms) if _within(s, room)), None)
        if n is not None and not _FIXTURE.match(s.words):
            said[n] = s.words, s.sure
    if not measured:
        said = {**_numbers_alone(seen, rooms, said), **said}
    for one in seen:  # sizes that are written in the rooms tell how large everything is
        n = next((n for n, room in enumerate(rooms) if _within(one, room)), -1)
        if n in said and understood(one.text).size[0] and not understood(said[n][0]).size[0]:
            said[n] = f"{said[n][0]}\n{one.text}", said[n][1]
    return rooms, said, metre


def _numbers_alone(seen: Sequence[Seen], rooms: List[List[Box]], said: Dict[int, Tuple[str, float]]) -> Dict[int, Tuple[str, float]]:
    """Rooms in which only a number stands, as in many hostels. It is one of a room if others on the plan are like it: 101, 102, 105. Measures such as 230 and 900 are not."""
    there: Dict[int, List[Tuple[str, float]]] = {}
    for s in seen:
        if s.sure >= TRUSTED and re.fullmatch(r"[A-Z]{0,2}[-. ]?\d{3}[A-Z]?", text := spelled(s.text)):
            there.setdefault(next((n for n, room in enumerate(rooms) if _within(s, room)), -1), []).append((text, s.sure))
    there.pop(-1, None)
    like = collections.Counter(re.sub(r"\d{2}[A-Z]?$", "", text) for text in {text for some in there.values() for text, _ in some})  # the floor, and the letter of the building
    often = collections.Counter(text for some in there.values() for text, _ in some)
    return {n: some[0] for n, some in there.items() if n not in said and len(some) == 1 and often[some[0][0]] == 1 and like[re.sub(r"\d{2}[A-Z]?$", "", some[0][0])] >= 3}


def _within(s: Union[Label, Seen], room: List[Box]) -> bool:
    return any(x <= s.x <= x + w and y <= s.y <= y + d for x, y, w, d in room)


# ---- rooms without a wall between them -------------------------------------------------------------------------------------
def parted(rooms: List[List[Box]], found: Sequence[Label], walls: np.ndarray, wall: float) -> List[List[Box]]:
    """
    A space with the labels of several rooms is cut where the least is open: along pieces of wall and through doors. `walls`: where there is wall in the picture.
    """
    out: List[List[Box]] = []
    for room in rooms:
        inside = [s for s in found if not _FIXTURE.match(s.words) and any(x <= s.x <= x + w and y <= s.y <= y + d for x, y, w, d in room)]
        out += _cut(room, inside[:5], walls, max(2.0, wall))[1] if len(inside) > 1 else [room]
    return out


def _cut(room: List[Box], inside: List[Label], walls: np.ndarray, wall: float) -> Tuple[float, List[List[Box]]]:
    """(how much is open along the cuts, the pieces)"""
    if len(inside) < 2:
        return 0.0, [room]
    best: Tuple[float, List[List[Box]]] = (float("inf"), [room])
    for turned in (False, True):
        middles = sorted({s.y if turned else s.x for s in inside})
        for a, b in itertools.pairwise(middles):
            if b - a < 3 * wall:
                continue
            first = [s for s in inside if (s.y if turned else s.x) <= a]
            rest = [s for s in inside if s not in first]
            low = max((s.y + s.h / 2 if turned else s.x + s.w / 2) for s in first)
            high = min((s.y - s.h / 2 if turned else s.x - s.w / 2) for s in rest)
            if high - low < 2:  # labels that reach past each other: cut between their middles
                low, high = a, b
            tries = [(_open_along(room, walls, at, turned, wall), abs(at - (low + high) / 2), at) for at in np.arange(low + 1, high, 2.0)]
            if not tries:
                continue
            for opened, _, at in sorted(tries)[:1]:
                one, two = _halves(room, at, turned)
                if not one or not two or min(_narrow(one), _narrow(two)) < 3 * wall:
                    continue
                more, pieces = _cut(one, first, walls, wall)
                further, others = _cut(two, rest, walls, wall)
                if opened + more + further < best[0]:
                    best = opened + more + further, pieces + others
    return best


def _narrow(room: List[Box]) -> float:
    return max(min(w, d) for _, _, w, d in room)


def _halves(room: List[Box], at: float, turned: bool) -> Tuple[List[Box], List[Box]]:
    one: List[Box] = []
    two: List[Box] = []
    for x, y, w, d in room:
        begin, size = (y, d) if turned else (x, w)
        for side, lo, hi in ((one, begin, min(at, begin + size)), (two, max(at, begin), begin + size)):
            if hi - lo > 4:
                side.append((x, lo, w, hi - lo) if turned else (lo, y, hi - lo, d))
    return one, two


def _open_along(room: List[Box], walls: np.ndarray, at: float, turned: bool, wall: float) -> float:
    """How many pixels of this cut through the room have no wall near them."""
    there = walls.T if turned else walls
    near = there[:, max(0, round(at - 0.5 * wall)):round(at + 0.5 * wall) + 1].any(1)
    cut = np.zeros(len(near), bool)
    for x, y, w, d in room:
        begin, size, lo, hi = (y, d, x, x + w) if turned else (x, w, y, y + d)
        if begin <= at <= begin + size:
            cut[max(0, round(lo)):round(hi)] = True
    return float((cut & ~near).sum())


# ---- rooms that were not found, though their name is there -----------------------------------------------------------------
def around(found: Sequence[Label], rooms: List[List[Box]], firm: np.ndarray, thin: np.ndarray, wall: float, metre: float = 0.0) -> List[Box]:
    """
    A balcony, a porch, stairs that are open below: no wall closes them on every side, so they are no room in the picture, but their name stands in them. For each such name
    the rectangle around it whose sides lie most on walls (`firm`), and otherwise on lines (`thin`) or on the edge of another room. With `metre`, pixels for a metre, the area
    below the name helps to choose.
    """
    worth = np.where(firm, 1.0, np.where(thin, 0.5, 0.0)).astype(np.float32)
    taken = np.zeros(firm.shape, bool)
    for room in rooms:
        for x, y, w, d in room:
            taken[max(0, round(y - wall / 2)):round(y + d + wall / 2), max(0, round(x - wall / 2)):round(x + w + wall / 2)] = True
    worth[taken] = 1.0
    sums = [np.pad(m, ((1, 0), (1, 0))).cumsum(0, dtype=np.int64).cumsum(1) for m in (taken, firm)]
    tried: List[Tuple[float, Box]] = []
    for s in found:
        x, y = round(s.x), round(s.y)
        if not (0 <= x < firm.shape[1] and 0 <= y < firm.shape[0]) or taken[y, x] or _FIXTURE.match(s.words):
            continue
        score, box = _best_box(s, worth, sums[0], sums[1], max(3, round(wall)), metre)
        if box:
            tried.append((score, box))
    made: List[Box] = []
    for _, box in sorted(tried, reverse=True):
        if not any(_shared(box, other) > 0.1 * min(box[2] * box[3], other[2] * other[3]) for other in made):
            made.append(box)
    return made


def _shared(a: Box, b: Box) -> float:
    return max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])) * max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))


def _best_box(s: Label, worth: np.ndarray, taken: np.ndarray, firm: np.ndarray, wall: int, metre: float) -> Tuple[float, Optional[Box]]:
    # A side may lie a little uneven: the best of three pixels counts.
    level = np.maximum(np.maximum(worth, np.roll(worth, 1, 0)), np.roll(worth, -1, 0))
    up = np.maximum(np.maximum(worth, np.roll(worth, 1, 1)), np.roll(worth, -1, 1))
    along = np.pad(level, ((0, 0), (1, 0))).cumsum(1, dtype=np.float64)
    down = np.pad(up, ((1, 0), (0, 0))).cumsum(0, dtype=np.float64)
    rows = slice(max(0, round(s.y - s.h / 2 - 2)), round(s.y + s.h / 2 + 3))
    columns = slice(max(0, round(s.x - s.w / 4 - 2)), round(s.x + s.w / 4 + 3))

    def sides(profile: np.ndarray, before: float, after: float) -> Tuple[List[int], List[int]]:
        """The nearest lines on both sides of the label: where each of them begins, seen from the label."""
        ink = profile > 0.35
        edges = np.flatnonzero(np.diff(np.r_[False, ink, False].astype(np.int8)))
        starts, ends = edges[::2], edges[1::2] - 1
        return [int(e) for e in ends[ends < before]][::-1][:9], [int(b) for b in starts[starts > after]][:9]

    def inside(sums: np.ndarray, left: int, top: int, right: int, low: int) -> float:
        return float(sums[low, right] - sums[top, right] - sums[low, left] + sums[top, left]) / ((right - left) * (low - top))

    lefts, rights = sides(up[rows].mean(0), s.x - s.w / 2, s.x + s.w / 2)
    tops, lows = sides(level[:, columns].mean(1), s.y - s.h / 2, s.y + s.h / 2)
    best: Tuple[float, Optional[Box]] = (0.62, None)
    most = wall // 2 + 2
    for left, right in itertools.product(lefts, rights):
        for top, low in itertools.product(tops, lows):
            w, d = right - left, low - top
            if min(w, d) < 3 * wall or max(w, d) > 8 * min(w, d) or inside(taken, left, top, right, low) > 0.12:
                continue
            four = ((along[top, right] - along[top, left]) / w, (along[low, right] - along[low, left]) / w, (down[low, left] - down[top, left]) / d, (down[low, right] - down[top, right]) / d)
            score = (2 * w * (four[0] + four[1]) + 2 * d * (four[2] + four[3])) / (4 * (w + d)) + 0.25 * min(four) - 3 * inside(firm, left + most, top + most, right - most, low - most)  # no wall goes through a room
            if metre and s.area and min(abs(w * d / metre ** 2 / a - 1) for a in (s.area, s.area / 100)) < 0.1:
                score += 0.25
            if score > best[0]:
                best = score, (float(left + 1), float(top + 1), float(w - 1), float(d - 1))
    return best


# ---- the size from the measures ------------------------------------------------------------------------------------------------
def metre_from_the_whole(seen: Iterable[Seen], rooms: List[List[Box]], wall: float) -> float:
    """Pixels for a metre from the one measure of the whole building: it stands beside the building, in the middle of its length or its depth. 0: there is none, or it cannot be true."""
    boxes = [b for room in rooms for b in room]
    if not boxes:
        return 0.0
    sides = [(min(b[i] for b in boxes) - wall / 2, max(b[i] + b[i + 2] for b in boxes) + wall / 2) for i in (0, 1)]
    longest: Dict[int, Tuple[float, float]] = {}  # along x or y -> metres, and pixels for one of them
    for s in seen:
        if m := re.fullmatch(r"(\d{1,3})[.,](\d{1,2}) ?m", s.text.strip()):
            metres = float(f"{m[1]}.{m[2]}")
        elif m := re.fullmatch(r"(\d{1,3})[., ]?(\d{3})(?: ?mm)?", s.text.strip()):
            metres = int(m[1] + m[2]) / 1000
        else:
            continue
        way = int(s.h > 1.3 * s.w)
        (start, end), (near, far) = sides[way], sides[1 - way]
        at, beside = (s.y, s.x) if way else (s.x, s.y)
        if not near < beside < far and abs(at - (start + end) / 2) < 0.02 * (end - start) and metres > longest.get(way, (4.0, 0.0))[0]:
            longest[way] = metres, (end - start) / metres
    fits = [by for _, by in longest.values()]
    if not fits or max(fits) > 1.08 * min(fits):
        return 0.0
    by = sum(fits) / len(fits)
    sizes = sorted(sum(b[2] * b[3] for b in room) / by ** 2 for room in rooms)
    return by if 4 < sizes[len(sizes) // 2] < 400 else 0.0


def metre_from_measures(ink: np.ndarray, seen: Iterable[Seen]) -> float:
    """
    Pixels for a metre from the measures in millimetres that stand on their lines: with the right one, each line has its two end strokes just where the number says. 0: too few
    of them, or more than one size fits.
    """
    lines = []
    for s in seen:
        m = re.fullmatch(r"\D{0,2}(\d{1,2})[.,]?(\d{3})\D{0,2}", s.text)
        if not m or not 900 <= (long := int(m[1] + m[2])) <= 60_000:
            continue
        turned = s.h > 1.3 * s.w
        (x, y, h), there = ((s.y, s.x, s.w), ink.T) if turned else ((s.x, s.y, s.h), ink)
        band = there[max(0, round(y - 1.2 * h)):round(y + 2.2 * h)].astype(np.uint8)
        if band.shape[0] <= h or h < 3:
            continue
        need = max(4, round(0.8 * h))
        runs = np.pad(band, ((1, 0), (0, 0))).cumsum(0, dtype=np.int32)
        stroke = ((runs[need:] - runs[:-need]) == need).any(0)
        stroke = np.convolve(stroke, np.ones(5), "same") > 0
        lines.append((long / 1000, x, stroke, float(stroke.mean()) ** 2))
    if len(lines) < 8:
        return 0.0
    sizes = np.exp(np.arange(np.log(max(ink.shape) / 400), np.log(max(ink.shape) / 4), 0.004))
    fits = np.zeros(len(sizes))
    for metres, x, stroke, luck in lines:
        a, b = np.round(x - metres * sizes / 2).astype(int), np.round(x + metres * sizes / 2).astype(int)
        inside = (a >= 0) & (b < len(stroke))
        fits += np.where(inside, stroke[np.clip(a, 0, len(stroke) - 1)] & stroke[np.clip(b, 0, len(stroke) - 1)], 0) - luck * inside
    fits /= len(lines)
    top = int(fits.argmax())
    others = fits[np.abs(np.log(sizes / sizes[top])) > 0.08]
    if fits[top] < 0.25 or fits[top] < 1.25 * others.max():
        return 0.0
    near = np.flatnonzero((fits > 0.96 * fits[top]) & (np.abs(np.log(sizes / sizes[top])) < 0.03))
    return float(np.exp(np.log(sizes[near]).mean()))
