"""
The geometry of a building plan: from a list of wishes to corridors, rooms, doors, stairs and lifts, and the checks on it.

Nothing here is a guess of a language model. The same wishes always give the same plan. All lengths are metres, to 10 cm; x goes to
the right, y goes down, and every part is a rectangle on one floor. A part is a room, a corridor or lobby (somebody walks through),
or a shaft (stairs, lift, washroom), which stands at the same place on every floor.

The space for one seat and the widths are rules of thumb for a first idea. They are not the building code of any country.
"""

from __future__ import annotations

import base64
import copy
import json
import math
import re
import struct
from collections import defaultdict
from html import escape
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Tuple

Part = Dict[str, Any]
Layout = Dict[str, Any]


class Kind(NamedTuple):
    title: str
    per_seat: float  # square metres
    seats: int  # if nobody says how many
    area: float = 0.0  # for rooms without seats
    teaches: bool = False  # counts for the number of students a building holds
    words: str = ""  # how people write it, as a pattern


KINDS: Dict[str, Kind] = {
    "classroom": Kind("Classroom", 1.5, 50, teaches=True, words=r"class ?rooms?|teaching rooms?"),
    "lecture_hall": Kind("Lecture hall", 1.2, 120, teaches=True, words=r"lecture (?:halls?|theat(?:re|er)s?|rooms?)"),
    "seminar_room": Kind("Seminar room", 1.8, 30, teaches=True, words=r"seminar (?:rooms?|halls?)|tutorial rooms?"),
    "computer_lab": Kind("Computer lab", 2.5, 40, teaches=True, words=r"(?:computer|it|language|programming|software|coding) lab(?:oratorie|oratory|)s?"),
    "wet_lab": Kind("Laboratory", 3.0, 30, teaches=True, words=r"(?:(?:wet|science|chemistry|physics|biology|research) )?lab(?:oratorie|oratory|)s?"),
    "auditorium": Kind("Auditorium", 1.0, 300, teaches=True, words=r"auditoriums?|auditoria"),
    "exam_hall": Kind("Examination hall", 1.6, 150, teaches=True, words=r"exam(?:ination)? halls?"),
    "library": Kind("Library", 2.8, 80, words=r"librar(?:y|ies)|reading rooms?"),
    "study_room": Kind("Study room", 2.2, 20, words=r"study rooms?|common rooms?"),
    "boardroom": Kind("Meeting room", 2.2, 16, words=r"(?:meeting|conference|board) ?rooms?"),
    "office": Kind("Office", 8.0, 2, words=r"(?:(?:administrative|admin|faculty|staff) )?offices?|staff ?rooms?|faculty rooms?"),
    "canteen": Kind("Canteen", 1.6, 100, words=r"canteens?|cafeterias?|cafes?"),
    "hostel_room": Kind("Hostel room", 7.0, 2, words=r"(?:hostel|dorm(?:itory)?|student) (?:bed)?rooms?|bed ?rooms?"),
    "guest_room": Kind("Guest room", 10.0, 2, words=r"guest ?rooms?"),
    "sports_court": Kind("Sports hall", 8.0, 30, words=r"sports? halls?|(?:indoor |badminton |basketball |tennis |squash |volleyball )(?:sports? )?courts?"),
    "gym": Kind("Gym", 4.0, 30, words=r"gyms?|gymnasiums?|fitness rooms?"),
    "storage_room": Kind("Store room", 0.0, 1, 15.0, words=r"(?:store|storage) ?rooms?|stores?"),
    "electrical_room": Kind("Electrical room", 0.0, 1, 12.0, words=r"electrical rooms?"),
    "server_room": Kind("Server room", 0.0, 1, 15.0, words=r"server rooms?"),
}
WALKS = {"corridor": "Corridor", "lobby": "Entrance hall"}
SHAFTS = {"stairs": "Stairs", "lift": "Lift", "washroom": "Washrooms"}
TITLES = {**{k: v.title for k, v in KINDS.items()}, **WALKS, **SHAFTS}

DEPTH = 8.0  # of a row of rooms
CORRIDOR, STOREY = 2.4, 3.6
STAIRS_W, LIFT_W, WASHROOM_W, LOBBY_W = 3.0, 2.4, 4.0, 4.0
DOOR_W, ENTRANCE_W = 1.0, 1.8
MOST_FLOORS, MOST_ROOMS, MOST_LENGTH = 20, 400, 250.0
FAR = 30.0  # metres to the next stairs, worth a remark
TOUCH = 0.05
OPPOSITE = {"N": "S", "S": "N", "E": "W", "W": "E"}
NOT_CERTIFIED = "This is a first idea, not an architect's plan. Nobody has checked it against building, fire, structural or accessibility rules."


def _r(value: float) -> float:
    return round(float(value) + 0.0, 1)


def _n(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".")


def area_for(kind: str, seats: int) -> float:
    k = KINDS[kind]
    return max(k.area, k.per_seat * seats, 6.0)


def holds(part: Part) -> int:
    """How many seats fit by the rule of thumb."""
    k = KINDS[part["kind"]]
    return int(part["w"] * part["d"] / k.per_seat + 1e-6) if k.per_seat else part["seats"]


# ---- from wishes to a plan ------------------------------------------------------------
class _Wish(NamedTuple):
    kind: str
    seats: int
    w: float
    d: float
    fixed: bool  # somebody said how large
    near: str
    given: Dict[str, Any]  # code, name and so on, for a room that exists


def _size(kind: str, seats: int, w: float, d: float) -> Tuple[float, float]:
    if w and d:
        return _r(w), _r(d)
    area = area_for(kind, seats)
    depth = DEPTH if area <= DEPTH * 18 else math.sqrt(area / 1.6)
    if area < DEPTH * 3:
        depth = max(4.0, min(DEPTH, area / 3.0))
    depth = math.ceil(depth * 2) / 2
    return max(3.0, math.ceil(area / depth * 10 - 1e-6) / 10), depth


def _spread(spec: Dict[str, Any]) -> Dict[int, List[_Wish]]:
    """Which rooms are on which floor. Those without a floor go where the rows are shortest, large ones to the entrance floor first."""
    floors = range(1, spec["floors"] + 1)
    on: Dict[int, List[_Wish]] = {f: [] for f in floors}
    free: List[_Wish] = []
    for room in spec["rooms"]:
        w, d = _size(room["kind"], room["seats"], room.get("w") or 0, room.get("d") or 0)
        wish = _Wish(room["kind"], room["seats"], w, d, bool(room.get("w") and room.get("d")), room.get("near") or "", room.get("given") or {})
        chosen = list(floors) if room["on"] == "each" else room["on"] if isinstance(room["on"], list) else []
        for f in chosen:
            on[f] += [wish] * room["count"]
        if not chosen:
            free += [wish] * room["count"]
    for wish in sorted(free, key=lambda x: -x.w * x.d):
        on[min(floors, key=lambda f: (_r(sum(x.w for x in on[f])) if wish.d <= DEPTH else sum(x.d > DEPTH for x in on[f]) * 1000, f))].append(wish)
    return on


def _in_order(wishes: List[_Wish]) -> List[_Wish]:
    """Whoever wants to be next to something stands right behind it, or at the front, where stairs, lift and entrance are."""
    front = [x for x in wishes if x.near in ("stairs", "lift", "entrance")]
    order = front + [x for x in wishes if not x.near]
    for wish in wishes:
        if wish.near and wish not in front:
            place = next((n for n, x in enumerate(order) if x.kind == wish.near), None)
            order.insert(len(order) if place is None else place + 1, wish)
    return order


def generate(spec: Dict[str, Any]) -> Layout:
    """A corridor in the middle, rooms on both sides, stairs at the ends. `spec` has gone through plan_words.complete()."""
    floors, corridor = spec["floors"], spec.get("corridor") or CORRIDOR
    on = _spread(spec)
    stairs = spec["stairs"] if floors > 1 else 0
    lifts = spec["lifts"] if floors > 1 else 0
    # What stands at the ends of the two rows on every floor: (row, end) -> [(kind, width, depth)]
    ends: Dict[Tuple[str, str], List[Tuple[str, float, float]]] = defaultdict(list)
    corners = (("N", "W"), ("N", "E"), ("S", "W"), ("S", "E"))
    for n in range(stairs):
        ends[corners[n % 4]].append(("stairs", STAIRS_W, 6.0))
    for n in range(lifts):
        ends[(("N", "W"), ("N", "E"))[n % 2 if stairs > 1 else 0]].append(("lift", LIFT_W, 2.4))
    if spec["washrooms"]:
        ends["S", "W"].append(("washroom", WASHROOM_W, DEPTH))
    core = {key: _r(sum(w for _, w, _ in ends[key])) for key in corners}

    halls = max(0, spec["entrances"] - 2)  # the first two are at the ends of the corridor
    rows: Dict[Tuple[int, str], List[_Wish]] = {}
    for f, wishes in on.items():
        length = {"N": core["N", "W"] + core["N", "E"], "S": core["S", "W"] + core["S", "E"] + (halls * LOBBY_W if f == 1 else 0)}
        rows[f, "N"], rows[f, "S"] = [], []
        length["S"] += sum(x.w for x in wishes if x.d > DEPTH)  # they can only be there, so the other rooms make place
        beside = ""
        for wish in _in_order(wishes):
            row = "S" if wish.d > DEPTH else beside if wish.near in KINDS and beside else min("NS", key=lambda r: (round(length[r], 1), r))
            rows[f, row].append(wish)
            length[row] += wish.w if wish.d <= DEPTH else 0
            beside = row
    total = max([12.0, *(_r(sum(x.w for x in some) + core[row, "W"] + core[row, "E"] + (halls * LOBBY_W if (f, row) == (1, "S") else 0)) for (f, row), some in rows.items())])
    north, south = DEPTH, max([DEPTH, *(x.d for (_, row), some in rows.items() if row == "S" for x in some)])

    parts: List[Part] = []
    numbers: Dict[int, int] = defaultdict(int)

    def put(floor: int, kind: str, row: str, x: float, w: float, d: float, **more: Any) -> Part:
        y = _r(north - d) if row == "N" else _r(north + corridor) if row == "S" else north
        part = {"id": f"p{len(parts) + 1}", "floor": floor, "kind": kind, "name": TITLES[kind], "code": "", "seats": 0, "x": _r(x), "y": y, "w": _r(w), "d": _r(d), "doors": [], **more}
        parts.append(part)
        return part

    taken = {str(x.given.get("code") or "") for some in on.values() for x in some}
    for f in range(1, floors + 1):
        way = put(f, "corridor", "", 0, total, corridor)
        if f == 1:
            middle = _r((corridor - ENTRANCE_W) / 2)
            way["doors"] = [{"side": side, "at": middle, "w": ENTRANCE_W, "out": True} for side in "WE"[:spec["entrances"]]]
        count: Dict[str, int] = defaultdict(int)
        for (row, end), some in sorted(ends.items(), key=lambda e: corners.index(e[0])):
            x = 0.0 if end == "W" else _r(total - core[row, end])
            for kind, w, d in some if end == "W" else reversed(some):
                count[kind] += 1
                put(f, kind, row, x, w, d, shaft=f"{kind}{count[kind]}", name=f"{TITLES[kind]} {count[kind]}" if kind != "washroom" else TITLES[kind])
                x = _r(x + w)
        for row in "NS":
            x, end_x = core[row, "W"], _r(total - core[row, "E"])
            wanted = rows[f, row]
            lobbies = halls if (f, row) == (1, "S") else 0
            spare = _r(end_x - x - sum(q.w for q in wanted) - lobbies * LOBBY_W)
            loose = sum(q.w for q in wanted if not q.fixed)
            wider = min(0.25, spare / loose) if loose else 0.0  # rooms grow a little, so that no gaps are left
            for _ in range(lobbies):
                put(f, "lobby", row, x, LOBBY_W, south, doors=[{"side": "S", "at": _r((LOBBY_W - ENTRANCE_W) / 2), "w": ENTRANCE_W, "out": True}])
                x = _r(x + LOBBY_W)
            for n, q in enumerate(wanted):
                w = q.w if q.fixed else math.floor(q.w * (1 + wider) * 10 + 1e-6) / 10
                if n == len(wanted) - 1 and not q.fixed and 0 < end_x - x - w < 1.5:
                    w = _r(end_x - x)
                code = str(q.given.get("code") or "")
                while not code:
                    numbers[f] += 1
                    code = f"{f}{numbers[f]:02d}"
                    code = "" if code in taken else code
                put(f, q.kind, row, x, w, q.d, code=code, seats=q.seats, **{k: v for k, v in q.given.items() if k != "code"})
                x = _r(x + w)
    layout = {"floors": floors, "storey": spec.get("storey") or STOREY, "capacity": spec["capacity"], "site": spec.get("site"), "lift_wanted": bool(spec.get("accessible") and floors > 1), "parts": parts}
    return with_doors(layout)


# ---- edges and doors --------------------------------------------------------------------
def _shared(a: Part, b: Part) -> Optional[Tuple[str, float, float]]:
    """The side of `a` where `b` stands against it, and from where to where, counted along x or y."""
    for side, mine, theirs in (("N", a["y"], b["y"] + b["d"]), ("S", a["y"] + a["d"], b["y"]), ("W", a["x"], b["x"] + b["w"]), ("E", a["x"] + a["w"], b["x"])):
        if abs(mine - theirs) < TOUCH:
            axis, size = ("x", "w") if side in "NS" else ("y", "d")
            start, end = max(a[axis], b[axis]), min(a[axis] + a[size], b[axis] + b[size])
            if end - start > TOUCH:
                return side, start, end
    return None


def overlap(a: Part, b: Part) -> bool:
    return a["x"] < b["x"] + b["w"] - TOUCH and b["x"] < a["x"] + a["w"] - TOUCH and a["y"] < b["y"] + b["d"] - TOUCH and b["y"] < a["y"] + a["d"] - TOUCH


def door_line(part: Part, door: Dict[str, Any]) -> Tuple[float, float]:
    """From where to where a door is, along x or y."""
    start = part["x" if door["side"] in "NS" else "y"] + door["at"]
    return start, start + door["w"]


def _leads(part: Part, door: Dict[str, Any], others: Iterable[Part]) -> Optional[Part]:
    """What is behind this door."""
    start, end = door_line(part, door)
    for other in others:
        edge = _shared(part, other) if other is not part else None
        if edge and edge[0] == door["side"] and edge[1] - TOUCH <= start and end <= edge[2] + TOUCH:
            return other
    return None


def door_is_drawn(part: Part) -> bool:
    return any(door.get("drawn") for door in part["doors"])


def neighbours(layout: Layout) -> List[Tuple[str, str, str]]:
    """Which parts of a floor are beside each other: (id, id, "door" or "wall"). "door" when one can walk from one to the other, also where a corridor simply goes on."""
    found = []
    for n, a in enumerate(layout["parts"]):
        for b in layout["parts"][n + 1:]:
            if a["floor"] != b["floor"]:
                continue
            edge = _shared(a, b)
            if not edge and not overlap(a, b):
                continue
            goes_on = a["kind"] in WALKS and b["kind"] in WALKS and (not edge or edge[2] - edge[1] >= DOOR_W)
            door = any(_leads(one, d, [other]) for one, other in ((a, b), (b, a)) for d in one["doors"])
            if door or goes_on or edge and edge[2] - edge[1] >= 0.5:
                found.append((a["id"], b["id"], "door" if door or goes_on else "wall"))
    return found


def _on_wall(part: Part, door: Dict[str, Any]) -> bool:
    return door["at"] >= -TOUCH and door["at"] + door["w"] <= part["w" if door["side"] in "NS" else "d"] + TOUCH


def with_doors(layout: Layout) -> Layout:
    """
    Give every room a door to a corridor where it has none that still leads there. Doors that work stay where they are, and doors that stand in the drawing of a
    building (`drawn`) also when they lead to another room. Where the doors of a drawing were read, none is invented: problems() says which room shows none.
    """
    read = any(door.get("drawn") for p in layout["parts"] for door in p["doors"])
    for f in range(1, layout["floors"] + 1):
        here = [p for p in layout["parts"] if p["floor"] == f]
        walks = [p for p in here if p["kind"] in WALKS]
        for part in walks:
            for door in part["doors"]:
                length = part["w" if door["side"] in "NS" else "d"]
                door["at"] = _r(max(0.0, min(door["at"], length - door["w"])))
        for part in here:
            if part["kind"] in WALKS:
                continue
            part["doors"] = [door for door in part["doors"] if _on_wall(part, door) and (_leads(part, door, here) or door.get("out") if door.get("drawn") else _leads(part, door, walks))]
            if part["doors"] or read:
                continue
            edges = [(e[2] - e[1], e) for e in (_shared(part, way) for way in walks) if e]
            if not edges or max(edges)[0] < DOOR_W:
                continue
            length, (side, start, end) = max(edges)
            begin = part["x" if side in "NS" else "y"]
            first = start + min(0.5, (length - DOOR_W) / 2)
            part["doors"] = [{"side": side, "at": _r(first - begin), "w": DOOR_W}]
            if part["seats"] > 60 and length >= 6:
                part["doors"].append({"side": side, "at": _r(end - 0.5 - DOOR_W - begin), "w": DOOR_W})
    return layout


# ---- checks -------------------------------------------------------------------------------
def _name(part: Part) -> str:
    return part["code"] or f"{part['name']} on floor {part['floor']}"


def capacity(layout: Layout) -> int:
    return sum(p["seats"] for p in layout["parts"] if p["kind"] in KINDS and KINDS[p["kind"]].teaches)


def outline(layout: Layout) -> Tuple[float, float]:
    return _r(max((p["x"] + p["w"] for p in layout["parts"]), default=0)), _r(max((p["y"] + p["d"] for p in layout["parts"]), default=0))


def problems(layout: Layout) -> List[Dict[str, Any]]:
    """
    What is wrong (it cannot be published like this) and what is only worth a look. In a building that exists (`as_built`: the plan was read
    from its drawing) a narrow room or one without a door to a corridor is no mistake of the plan.
    """
    found: List[Dict[str, Any]] = []
    as_built = bool(layout.get("as_built"))
    read = any(door.get("drawn") for p in layout["parts"] for door in p["doors"])  # the doors of a drawing
    linked = {i for a, b, how in neighbours(layout) if how == "door" for i in (a, b)} | {p["id"] for p in layout["parts"] for door in p["doors"] if door.get("out")} if read else set()

    def say(text: str, *parts: Part, wrong: bool = True, always: bool = False) -> None:
        wrong = wrong and (always or not as_built)
        found.append({"wrong": wrong, "text": text, "parts": [p["id"] for p in parts], "floor": parts[0]["floor"] if parts else 0})

    by_code: Dict[str, List[Part]] = defaultdict(list)
    shafts: Dict[str, List[Part]] = defaultdict(list)
    for p in layout["parts"]:
        if p["kind"] in KINDS:
            by_code[p["code"].upper()].append(p)
        if p.get("shaft"):
            shafts[p["shaft"]].append(p)
    for code, some in by_code.items():
        if not code:
            say(f"{len(some)} room{'s have' if len(some) > 1 else ' has'} no code.", *some, always=True)
        elif len(some) > 1:
            say(f"{code} is there {len(some)} times. Every room needs its own code.", *some, always=True)

    for f in range(1, layout["floors"] + 1):
        here = [p for p in layout["parts"] if p["floor"] == f]
        walks = [p for p in here if p["kind"] in WALKS]
        stairs = [p for p in here if p["kind"] == "stairs"]
        for n, a in enumerate(here):
            for b in here[n + 1:]:
                if overlap(a, b):
                    say(f"{_name(a)} and {_name(b)} overlap.", a, b, always=True)
        if not walks:
            say(f"Floor {f} has no corridor.", *here[:1])
        far: List[Part] = []
        reached = walks[:1]
        for way in reached:  # grows while it is walked through
            reached += [w for w in walks if w not in reached and (overlap(way, w) or (edge := _shared(way, w)) and edge[2] - edge[1] >= DOOR_W)]
        if len(reached) < len(walks):
            say(f"The corridors on floor {f} are not connected.", *[w for w in walks if w not in reached])
        if layout["floors"] > 1 and not any(_leads(s, door, walks) for s in stairs for door in s["doors"]):
            say(f"No stairs lead to floor {f}.", *walks[:1])
        for p in here:
            if p["kind"] in WALKS:
                if min(p["w"], p["d"]) < 1.5:
                    say(f"The {TITLES[p['kind']].lower()} on floor {f} is only {_n(min(p['w'], p['d']))} m wide.", p, wrong=False)
                continue
            if read and p["id"] not in linked:
                say(f"The drawing shows no door to {_name(p)}, or it could not be seen.", p)
            elif not read and not any(_leads(p, door, walks) for door in p["doors"]):
                say(f"{_name(p)} has no door to a corridor.", p)
            if p["kind"] not in KINDS:
                continue
            short, long = sorted((p["w"], p["d"]))
            if short < 2.0:
                say(f"{_name(p)} is only {_n(short)} m wide.", p)
            elif long > 3 * short:
                say(f"{_name(p)} is long and narrow: {_n(p['w'])} by {_n(p['d'])} m.", p, wrong=False)
            if KINDS[p["kind"]].per_seat and p["seats"] > holds(p):
                say(f"{_name(p)} is too small for {p['seats']}: {_n(p['w'])} by {_n(p['d'])} m is enough for about {holds(p)}.", p)
            if p["seats"] > 60 and len(p["doors"]) < 2:
                say(f"{_name(p)} has {p['seats']} seats and one door.", p, wrong=False)
            if stairs and p["doors"]:
                a, b = door_line(p, p["doors"][0])
                side = p["doors"][0]["side"]
                x, y = ((a + b) / 2, p["y"] + (p["d"] if side == "S" else 0)) if side in "NS" else (p["x"] + (p["w"] if side == "E" else 0), (a + b) / 2)
                way = min(abs(x - s["x"] - s["w"] / 2) + abs(y - s["y"] - s["d"] / 2) for s in stairs)
                if way > FAR:
                    far.append(p)
        if far:
            say(f"More than {FAR:.0f} m to the next stairs from {', '.join(map(_name, far[:6]))}{f' and {len(far) - 6} more' if len(far) > 6 else ''}.", *far, wrong=False)
    ways_in = [(p, door) for p in layout["parts"] if (p["kind"] in WALKS or door_is_drawn(p)) and p["floor"] == 1 for door in p["doors"] if door.get("out")]
    if not ways_in:
        say("The building has no entrance.")
    for p, door in ways_in:
        start, end = door_line(p, door)
        for other in layout["parts"]:
            edge = _shared(p, other) if other["floor"] == 1 and other is not p else None
            if edge and edge[0] == door["side"] and edge[1] < end - TOUCH and start < edge[2] - TOUCH:
                say(f"{_name(other)} stands in front of an entrance.", other)
    for some in shafts.values():
        if len({(p["x"], p["y"], p["w"], p["d"]) for p in some}) > 1 or len(some) != layout["floors"]:
            say(f"{some[0]['name']} is not at the same place on every floor.", *some)
    if layout.get("lift_wanted") and not any(p["kind"] == "lift" for p in layout["parts"]):
        say("It should be possible to get to every floor without steps, but there is no lift.")
    width, depth = outline(layout)
    if layout.get("site") and not any(a <= max(layout["site"]) + TOUCH and b <= min(layout["site"]) + TOUCH for a, b in [(max(width, depth), min(width, depth))]):
        say(f"The building is {_n(width)} by {_n(depth)} m and does not fit on the site of {_n(layout['site'][0])} by {_n(layout['site'][1])} m. More floors or fewer rooms make it shorter.")
    there = capacity(layout)
    if layout.get("capacity") and there < layout["capacity"]:
        say(f"The rooms hold {there} students. {layout['capacity']} were asked for.")
    return sorted(found, key=lambda x: (not x["wrong"], x["floor"]))


# ---- changing a plan by hand ------------------------------------------------------------------
def change(layout: Layout, does: List[Dict[str, Any]]) -> Layout:
    """The plan after these changes. The old one stays as it is."""
    new = copy.deepcopy(layout)
    for one in does:
        _change(new, one)
    if not new["parts"]:
        raise ValueError("A plan cannot be empty.")
    return with_doors(new)


def _change(layout: Layout, one: Dict[str, Any]) -> None:
    what, parts = one["do"], layout["parts"]
    if what == "add":
        rooms = sum(p["kind"] in KINDS for p in parts)
        if one["kind"] not in TITLES:
            raise ValueError(f"'{one['kind']}' is not a kind of room.")
        if one["kind"] in KINDS and rooms >= MOST_ROOMS:
            raise ValueError(f"A plan can have {MOST_ROOMS} rooms at most.")
        if not 1 <= one["floor"] <= layout["floors"]:
            raise ValueError("There is no such floor in this plan.")
        number = max((int(p["id"][1:]) for p in parts), default=0)
        shaft = {"shaft": f"{one['kind']}{number + 1}"} if one["kind"] in SHAFTS else {}
        codes = {p["code"] for p in parts}
        for f in range(1, layout["floors"] + 1) if shaft else [one["floor"]]:
            number += 1
            code = one.get("code") or next(c for n in range(1, 1000) if (c := f"{f}{n:02d}") not in codes) if one["kind"] in KINDS else ""
            new = {"id": f"p{number}", "floor": f, "kind": one["kind"], "name": one.get("name") or TITLES[one["kind"]], "code": code, "seats": one.get("seats") or 0, "doors": [], **shaft}
            parts.append(_placed(new, one))
        return
    if what == "floors":
        _floors(layout, one["count"])
        return
    if what == "scale":
        rescale(layout, one.get("w") or 0.0)
        layout.pop("size_guessed", None)  # somebody has said it
        return
    part = next((p for p in parts if p["id"] == one.get("id")), None)
    if part is None:
        raise ValueError("This room is not in the plan any more.")
    same = [p for p in parts if p.get("shaft") and p.get("shaft") == part.get("shaft")] or [part]
    if what == "remove":
        layout["parts"] = [p for p in parts if p not in same]
    elif what == "place":
        old = {k: part[k] for k in "xywd"}
        for p in same:
            _placed(p, one)
        if one.get("neighbours"):
            for p in same:
                _pull(p, old, parts, same)
    elif what == "door":
        if one.get("at") is None:
            part["doors"] = []  # with_doors() finds a place
            return
        door = {"side": one["side"], "at": _r(one["at"]), "w": ENTRANCE_W if one.get("out") else DOOR_W, **({"out": True} if one.get("out") else {})}
        if bool(one.get("out")) != (part["kind"] in WALKS):
            raise ValueError("An entrance belongs to a corridor or an entrance hall, a door to a room.")
        if not _on_wall(part, door):
            raise ValueError("The door does not fit into this wall.")
        if not one.get("out") and not _leads(part, door, [p for p in parts if p["floor"] == part["floor"] and p["kind"] in WALKS]):
            raise ValueError("Behind this wall there is no corridor.")
        part["doors"] = [d for d in part["doors"] if one.get("more")] + [door]
    elif what == "set":
        if layout.get("as_built") and one.get("kind") and one["kind"] in TITLES and (one["kind"] not in KINDS or part["kind"] not in KINDS):
            _become(layout, part, one)
            return
        if layout.get("as_built") and part["kind"] not in KINDS and not one.get("kind"):  # "it is right"
            part.pop("unsure", None)
            return
        if part["kind"] not in KINDS:
            raise ValueError("Only rooms can be described.")
        if one.get("kind") and one["kind"] not in KINDS:
            raise ValueError("A room cannot become a corridor or stairs. Remove it, then add the other one.")
        guessed = part.pop("unsure", ())  # somebody has looked at it
        usual = part["name"] == TITLES[part["kind"]]
        for key in ("kind", "code", "name", "seats", "department"):
            if one.get(key) is not None:
                part[key] = one[key].strip() if isinstance(one[key], str) else one[key]
        for other in layout["parts"]:  # the other part of a room around a corner
            if other.get("rest") and other["floor"] == part["floor"] and (edge := _shared(part, other)) and any(d.get("open") and d["side"] == edge[0] for d in part["doors"]):
                other["rest"] = part["kind"]
        if one.get("kind") and one.get("seats") is None and "seats" in guessed:  # they were guessed for what it was before
            part["seats"] = min(5000, max(1, holds(part))) if KINDS[part["kind"]].per_seat else 1
        if usual and not one.get("name") or not part["name"]:
            part["name"] = TITLES[part["kind"]]
        part["code"] = re.sub(r"\s+", "", part["code"]).upper()
    else:
        raise ValueError("This change is not known.")


def _become(layout: Layout, part: Part, one: Dict[str, Any]) -> None:
    """A plan that was read from a drawing took a corridor for a room, or stairs for a store."""
    part.pop("unsure", None)
    if part["kind"] == one["kind"]:
        return
    usual = part["name"] == TITLES[part["kind"]]
    part["kind"] = one["kind"]
    part["name"] = (one.get("name") or "").strip() or (TITLES[one["kind"]] if usual else part["name"])
    for more in ("shaft", "air", "rest"):
        part.pop(more, None)
    part["doors"] = []
    if part["kind"] in KINDS:
        codes = {p["code"] for p in layout["parts"]}
        part["code"] = re.sub(r"\s+", "", one.get("code") or "").upper() or next(c for n in range(1, 2000) if (c := f"{part['floor']}{n:02d}") not in codes)
        part["seats"] = one.get("seats") or (max(1, holds(part)) if KINDS[part["kind"]].per_seat else 1)
    else:
        part["code"], part["seats"] = "", 0
        if part["kind"] in SHAFTS:
            part["shaft"] = f"{part['kind']}-{part['id']}"


def rescale(layout: Layout, wide: float) -> float:
    """The whole plan larger or smaller, so that it is `wide` metres from left to right. Gives the factor."""
    now = outline(layout)[0]
    if not 3 <= wide <= MOST_LENGTH:
        raise ValueError(f"A building is between 3 and {MOST_LENGTH:.0f} metres long.")
    factor = wide / now
    if any(min(p["w"], p["d"]) * factor < 0.95 for p in layout["parts"]):
        raise ValueError("Some rooms would be less than 1 m wide then. Is this really the length of the whole building?")
    for p in layout["parts"]:
        right, lower = _r((p["x"] + p["w"]) * factor), _r((p["y"] + p["d"]) * factor)
        p["x"], p["y"] = _r(p["x"] * factor), _r(p["y"] * factor)
        p["w"], p["d"] = max(1.0, _r(right - p["x"])), max(1.0, _r(lower - p["y"]))
        p["doors"] = [d for d in p["doors"] if d.get("out") or d.get("drawn")]  # with_doors() finds a place for the others
        for door in p["doors"]:
            long = p["w" if door["side"] in "NS" else "d"]
            door["w"] = min(_r(door["w"] * factor), long) if door.get("drawn") else door["w"]
            door["at"] = max(0.0, min(_r(door["at"] * factor), _r(long - door["w"])))
        if p["kind"] in KINDS and "seats" in p.get("unsure", ()) and KINDS[p["kind"]].per_seat:
            p["seats"] = min(5000, max(1, holds(p)))
    for place in (layout.get("pictures") or {}).values():
        place.update({k: round(place[k] * factor, 3) for k in "xywh"}, metre=round(place["metre"] / factor, 4))
    return factor


def _placed(part: Part, at: Dict[str, Any]) -> Part:
    for key in "xywd":
        if at.get(key) is not None:
            part[key] = _r(at[key])
    if min(part["w"], part["d"]) < 1.0:
        raise ValueError("Every side has to be at least 1 m long.")
    part["x"], part["y"] = max(0.0, part["x"]), max(0.0, part["y"])
    if part["x"] + part["w"] > MOST_LENGTH or part["y"] + part["d"] > MOST_LENGTH:
        raise ValueError(f"A building can be {MOST_LENGTH:.0f} m long at most.")
    return part


def _pull(part: Part, old: Dict[str, float], parts: List[Part], same: List[Part]) -> None:
    """The wall between two rooms was moved: the room on the other side becomes smaller or larger by that."""
    before = {**part, **old}
    for other in parts:
        if other["floor"] != part["floor"] or other in same or other.get("shaft") or other["kind"] in WALKS:
            continue
        edge = _shared(before, other)
        if not edge:
            continue
        end_x, end_y = _r(other["x"] + other["w"]), _r(other["y"] + other["d"])
        if edge[0] == "E":
            other["x"] = _r(part["x"] + part["w"])
            other["w"] = _r(end_x - other["x"])
        elif edge[0] == "W":
            other["w"] = _r(part["x"] - other["x"])
        elif edge[0] == "S":
            other["y"] = _r(part["y"] + part["d"])
            other["d"] = _r(end_y - other["y"])
        else:
            other["d"] = _r(part["y"] - other["y"])
        if min(other["w"], other["d"]) < 1.0:
            raise ValueError(f"Nothing would be left of {_name(other)}.")


def _floors(layout: Layout, count: int) -> None:
    """More floors are copies of the highest one, with codes of their own."""
    if not 1 <= count <= MOST_FLOORS:
        raise ValueError(f"A building can have 1 to {MOST_FLOORS} floors.")
    parts = [p for p in layout["parts"] if p["floor"] <= count]
    top = [p for p in parts if p["floor"] == layout["floors"]]
    if layout["floors"] == 1:
        top = [{**p, "doors": [d for d in p["doors"] if not d.get("out")]} for p in top if p["kind"] != "lobby"]
    number = max(int(p["id"][1:]) for p in layout["parts"])
    codes = {p["code"] for p in parts}
    for f in range(layout["floors"] + 1, count + 1):
        for p in top:
            number += 1
            code = ""
            if p["kind"] in KINDS:
                old = p["code"][len(str(layout["floors"])):] if p["code"].startswith(str(layout["floors"])) else ""
                code = f"{f}{old}" if old and f"{f}{old}" not in codes else next(c for n in range(1, 1000) if (c := f"{f}{n:02d}") not in codes)
                codes.add(code)
            mine = {k: v for k, v in copy.deepcopy(p).items() if k != "space_id"}  # a new room, not the one of the campus below it
            parts.append({**mine, "id": f"p{number}", "floor": f, "code": code})
    if sum(p["kind"] in KINDS for p in parts) > MOST_ROOMS:
        raise ValueError(f"A plan can have {MOST_ROOMS} rooms at most.")
    layout.update(parts=parts, floors=count)


# ---- files --------------------------------------------------------------------------------------
def as_svg(layout: Layout, floor: int, name: str) -> str:
    """One floor as a drawing, 1 m = 10 units."""
    width, depth = outline(layout)
    colors = {"corridor": "#f1f5f9", "lobby": "#e2e8f0", "stairs": "#cbd5e1", "lift": "#cbd5e1", "washroom": "#bae6fd"}
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-10 -30 {width * 10 + 20:.0f} {depth * 10 + 60:.0f}" font-family="sans-serif">',
           f'<text x="0" y="-12" font-size="14">{escape(name)}, floor {floor}</text>']
    for p in layout["parts"]:
        if p["floor"] != floor:
            continue
        x, y, w, d = (round(p[k] * 10, 1) for k in "xywd")
        label = p["code"] or p["name"]
        out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{d}" fill="{colors.get(p["kind"], "#ffffff")}" stroke="#0f172a" stroke-width="1.5"/>')
        out.append(f'<text x="{x + w / 2:.1f}" y="{y + d / 2:.1f}" font-size="{min(9.0, max(3.0, w / max(4, len(label)) * 1.6)):.1f}" text-anchor="middle">{escape(label)}</text>')
        if p["kind"] in KINDS:
            out.append(f'<text x="{x + w / 2:.1f}" y="{y + d / 2 + 9:.1f}" font-size="5" text-anchor="middle">{_n(p["w"])} x {_n(p["d"])} m, {p["seats"]}</text>')
    for p in layout["parts"]:
        for door in p["doors"] if p["floor"] == floor else ():
            (x1, y1), (x2, y2) = _door_ends(p, door)
            out.append(f'<line x1="{x1 * 10:.1f}" y1="{y1 * 10:.1f}" x2="{x2 * 10:.1f}" y2="{y2 * 10:.1f}" stroke="{"#16a34a" if door.get("out") else "#ea580c"}" stroke-width="3"/>')
    out.append(f'<text x="0" y="{depth * 10 + 14:.0f}" font-size="6">{escape(NOT_CERTIFIED)}</text></svg>')
    return "\n".join(out)


def _door_ends(part: Part, door: Dict[str, Any]) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    a, b = door_line(part, door)
    if door["side"] in "NS":
        y = part["y"] + (part["d"] if door["side"] == "S" else 0)
        return (a, y), (b, y)
    x = part["x"] + (part["w"] if door["side"] == "E" else 0)
    return (x, a), (x, b)


COLORS_3D = {"corridor": (0.55, 0.6, 0.68), "lobby": (0.62, 0.67, 0.74), "stairs": (0.58, 0.64, 0.72), "lift": (0.58, 0.64, 0.72), "washroom": (0.05, 0.45, 0.56), "wet_lab": (0.7, 0.33, 0.04),
             "computer_lab": (0.49, 0.23, 0.93), "auditorium": (0.75, 0.09, 0.36), "library": (0.08, 0.5, 0.24), "canteen": (0.76, 0.25, 0.05), "office": (0.39, 0.45, 0.55)}


def as_gltf(layout: Layout, name: str) -> str:
    """The building as a 3D model for Blender, Unity, viewers and others (glTF 2.0, metres, y goes up): one body for each part, with its name."""
    storey, data = float(layout.get("storey") or STOREY), bytearray()
    views: List[Dict[str, Any]] = []
    accessors: List[Dict[str, Any]] = []
    meshes: List[Dict[str, Any]] = []
    nodes: List[Dict[str, Any]] = []
    kinds = sorted({p["kind"] for p in layout["parts"]})

    def add(numbers: List[float], count: int, what: Dict[str, Any], kind: str, target: int) -> int:
        while len(data) % 4:
            data.append(0)
        packed = struct.pack(f"<{len(numbers)}{kind}", *numbers)
        views.append({"buffer": 0, "byteOffset": len(data), "byteLength": len(packed), "target": target})
        data.extend(packed)
        accessors.append({"bufferView": len(views) - 1, "count": count, **what})
        return len(accessors) - 1

    for p in layout["parts"]:
        gap = 0.1  # so that two rooms do not become one body
        low = (p["floor"] - 1) * storey
        high = low + (0.1 if p["kind"] in WALKS else storey * 0.75)
        x, z, right, back = p["x"] + gap, p["y"] + gap, p["x"] + p["w"] - gap, p["y"] + p["d"] - gap
        sides = (  # normal, then the four corners, seen from outside against the clock
            ((0, 1, 0), ((x, high, z), (x, high, back), (right, high, back), (right, high, z))), ((0, -1, 0), ((x, low, z), (right, low, z), (right, low, back), (x, low, back))),
            ((0, 0, 1), ((x, low, back), (right, low, back), (right, high, back), (x, high, back))), ((0, 0, -1), ((right, low, z), (x, low, z), (x, high, z), (right, high, z))),
            ((1, 0, 0), ((right, low, back), (right, low, z), (right, high, z), (right, high, back))), ((-1, 0, 0), ((x, low, z), (x, low, back), (x, high, back), (x, high, z))))
        points = [struct.unpack("<f", struct.pack("<f", v))[0] for _, corners in sides for corner in corners for v in corner]
        normals = [float(v) for normal, _ in sides for _ in range(4) for v in normal]
        order = [n * 4 + k for n in range(6) for k in (0, 1, 2, 0, 2, 3)]
        meshes.append({"primitives": [{"attributes": {
            "POSITION": add(points, 24, {"componentType": 5126, "type": "VEC3", "min": [min(points[k::3]) for k in range(3)], "max": [max(points[k::3]) for k in range(3)]}, "f", 34962),
            "NORMAL": add(normals, 24, {"componentType": 5126, "type": "VEC3"}, "f", 34962)}, "indices": add(order, 36, {"componentType": 5123, "type": "SCALAR"}, "H", 34963), "material": kinds.index(p["kind"])}]})
        nodes.append({"name": f"{p['code']} {p['name']}".strip(), "mesh": len(meshes) - 1, "extras": {"floor": p["floor"], "kind": p["kind"], "seats": p.get("seats", 0)}})
    nodes.append({"name": name, "children": list(range(len(nodes)))})
    return json.dumps({
        "asset": {"version": "2.0", "generator": "OmniSpace", "copyright": NOT_CERTIFIED}, "scene": 0, "scenes": [{"nodes": [len(nodes) - 1]}], "nodes": nodes, "meshes": meshes,
        "materials": [{"name": TITLES[k], "pbrMetallicRoughness": {"baseColorFactor": [*COLORS_3D.get(k, (0.15, 0.39, 0.92)), 1], "metallicFactor": 0, "roughnessFactor": 0.9}} for k in kinds],
        "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(data), "uri": f"data:application/octet-stream;base64,{base64.b64encode(bytes(data)).decode()}"}]}, ensure_ascii=False)


def as_dxf(layout: Layout, name: str) -> str:
    """All floors for a drawing program (DXF R12, metres), one layer for each floor and beside each other."""
    width, _ = outline(layout)
    out: List[Any] = [999, NOT_CERTIFIED, 0, "SECTION", 2, "ENTITIES"]

    def line(layer: str, x1: float, y1: float, x2: float, y2: float) -> None:
        out.extend([0, "LINE", 8, layer, 10, f"{x1:.3f}", 20, f"{-y1:.3f}", 11, f"{x2:.3f}", 21, f"{-y2:.3f}"])

    def text(layer: str, x: float, y: float, size: float, words: str) -> None:
        plain = re.sub(r"\s+", " ", words).encode("ascii", "replace").decode()
        out.extend([0, "TEXT", 8, layer, 10, f"{x:.3f}", 20, f"{-y:.3f}", 40, size, 1, plain])

    for f in range(1, layout["floors"] + 1):
        dx = (f - 1) * (width + 10)
        text(f"FLOOR_{f}_TEXT", dx, -1, 1.0, f"{name}, floor {f}")
        for p in layout["parts"]:
            if p["floor"] != f:
                continue
            x, y, right, low = p["x"] + dx, p["y"], p["x"] + p["w"] + dx, p["y"] + p["d"]
            for ends in ((x, y, right, y), (right, y, right, low), (right, low, x, low), (x, low, x, y)):
                line(f"FLOOR_{f}_WALLS", *ends)
            text(f"FLOOR_{f}_TEXT", x + 0.3, y + p["d"] / 2, 0.4, p["code"] or p["name"])
            for door in p["doors"]:
                (x1, y1), (x2, y2) = _door_ends(p, door)
                line(f"FLOOR_{f}_DOORS", x1 + dx, y1, x2 + dx, y2)
    out += [0, "ENDSEC", 0, "EOF"]
    return "\n".join(str(v) for v in out) + "\n"
