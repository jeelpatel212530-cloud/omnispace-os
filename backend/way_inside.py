"""
The way inside a building, for everybody of the institution: from an entrance or a room to another room, on the plan that was
published last (backend/building_plans.py). Nobody walks through a room: a way goes from door to door along corridors and entrance
halls, and between floors by stairs or lift. Out of a building and into another one it goes on with a map link.

route() only knows geometry. Ways knows the campus: what the rooms are called now, and what is known of buildings without a plan.
"""

from __future__ import annotations

import heapq
from collections import defaultdict
from math import asin, cos, radians, sin, sqrt
from typing import Any, Callable, Dict, Iterator, List, NamedTuple, Optional, Tuple

from backend.core import OmniSpaceStore
from backend.plan_geometry import DOOR_W, KINDS, WALKS, Layout, Part, _door_ends, _leads, _r, _shared, outline, overlap

Point = Tuple[float, float]
WAY_OUT = "way-out"  # as a goal: the nearest entrance
SECONDS_PER_METRE = 1 / 1.3
STAIRS_SECONDS, LIFT_WAIT, LIFT_SECONDS = 20, 35, 4  # per floor, once, per floor
METRES_PER_MINUTE, DETOUR = 80, 1.3  # on foot outside, and how much longer paths are than a straight line


class NoWay(ValueError):
    """There is none, and why."""


class _Stop(NamedTuple):
    """A place on the way: a door, an entrance, or where two corridors meet."""
    point: Point
    part: str = ""  # of whose door it is
    entrance: int = 0  # 1, 2 ...


def metres_between(a: Point, b: Point) -> float:
    """Between two map positions (latitude, longitude), in a straight line."""
    (lat1, lng1), (lat2, lng2) = (tuple(map(radians, p)) for p in (a, b))
    return 2 * 6_371_000 * asin(sqrt(sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2))


def entrances(layout: Layout) -> List[Dict[str, Any]]:
    """The ways into the building, numbered from left to right and from top to bottom."""
    found = []
    for p in layout["parts"]:
        for door in p["doors"] if p["kind"] in WALKS else ():
            if door.get("out"):
                (x1, y1), (x2, y2) = _door_ends(p, door)
                found.append({"part": p["id"], "floor": p["floor"], "x": _r((x1 + x2) / 2), "y": _r((y1 + y2) / 2)})
    found.sort(key=lambda e: (e["floor"], e["x"], e["y"]))
    return [{"number": n, "name": f"entrance {n}" if len(found) > 1 else "the entrance", **e} for n, e in enumerate(found, 1)]


class _Net:
    """Where somebody can walk: the corridors, and the doors and crossings on each of them."""

    def __init__(self, layout: Layout) -> None:
        self.parts: Dict[str, Part] = {p["id"]: p for p in layout["parts"]}
        self.stops: List[_Stop] = []
        self.on: Dict[int, List[str]] = defaultdict(list)  # stop -> its corridors
        self.along: Dict[str, List[int]] = defaultdict(list)  # corridor -> its stops
        self.doors: Dict[str, List[int]] = defaultdict(list)  # room or shaft -> its doors
        self.shafts: Dict[str, List[Part]] = defaultdict(list)
        self.ways_in = entrances(layout)
        for e in self.ways_in:
            self._add(_Stop((e["x"], e["y"]), entrance=e["number"]), e["part"])
        for floor in range(1, layout["floors"] + 1):
            here = [p for p in layout["parts"] if p["floor"] == floor]
            walks = [p for p in here if p["kind"] in WALKS]
            for n, a in enumerate(walks):
                for b in walks[n + 1:]:
                    middle = self._meet(a, b)
                    if middle:
                        self._add(_Stop(middle), a["id"], b["id"])
            for p in here:
                if p["kind"] in WALKS:
                    continue
                if p["kind"] in ("stairs", "lift") and p.get("shaft"):
                    self.shafts[p["shaft"]].append(p)
                for door in p["doors"]:
                    way = _leads(p, door, walks)
                    if way:
                        (x1, y1), (x2, y2) = _door_ends(p, door)
                        self.doors[p["id"]].append(self._add(_Stop((_r((x1 + x2) / 2), _r((y1 + y2) / 2)), part=p["id"]), way["id"]))

    def _add(self, stop: _Stop, *walks: str) -> int:
        self.stops.append(stop)
        number = len(self.stops) - 1
        for walk in walks:
            self.on[number].append(walk)
            self.along[walk].append(number)
        return number

    @staticmethod
    def _meet(a: Part, b: Part) -> Optional[Point]:
        if overlap(a, b):
            return (_r((max(a["x"], b["x"]) + min(a["x"] + a["w"], b["x"] + b["w"])) / 2), _r((max(a["y"], b["y"]) + min(a["y"] + a["d"], b["y"] + b["d"])) / 2))
        edge = _shared(a, b)
        if not edge or edge[2] - edge[1] < DOOR_W:
            return None
        side, middle = edge[0], (edge[1] + edge[2]) / 2
        if side in "NS":
            return _r(middle), _r(a["y"] + (a["d"] if side == "S" else 0))
        return _r(a["x"] + (a["w"] if side == "E" else 0)), _r(middle)

    def line(self, walk: str, a: int, b: int) -> List[Point]:
        """Along the middle of a corridor."""
        p, (x1, y1), (x2, y2) = self.parts[walk], self.stops[a].point, self.stops[b].point
        if p["w"] >= p["d"]:
            y = _r(p["y"] + p["d"] / 2)
            return [(x1, y1), (x1, y), (x2, y), (x2, y2)]
        x = _r(p["x"] + p["w"] / 2)
        return [(x1, y1), (x, y1), (x, y2), (x2, y2)]

    def next(self, stop: int, step_free: bool) -> Iterator[Tuple[int, float, str]]:
        """From here: (next stop, seconds, along which corridor, or "" between floors)."""
        for walk in self.on[stop]:
            for other in self.along[walk]:
                if other != stop:
                    yield other, _metres(self.line(walk, stop, other)) * SECONDS_PER_METRE, walk
        part = self.parts.get(self.stops[stop].part)
        if part and part.get("shaft") in self.shafts and not (step_free and part["kind"] == "stairs"):
            for other_part in self.shafts[part["shaft"]]:
                floors = abs(other_part["floor"] - part["floor"])
                if floors:
                    for other in self.doors[other_part["id"]]:
                        yield other, STAIRS_SECONDS * floors if part["kind"] == "stairs" else LIFT_WAIT + LIFT_SECONDS * floors, ""


def _metres(line: List[Point]) -> float:
    return sum(abs(x - a) + abs(y - b) for (x, y), (a, b) in zip(line, line[1:], strict=False))


def _code(part: Part) -> str:
    return part["code"] or part["name"]


def route(layout: Layout, start: str, goal: str, step_free: bool = False, floor_names: Optional[Dict[int, str]] = None) -> Dict[str, Any]:
    """
    `start` and `goal`: the number of a part of the plan. Start "" is the best entrance, "in:2" the second one; goal WAY_OUT is the nearest
    entrance. The answer: steps in words, the line on each floor, metres and seconds. `step_free`: never by stairs.
    """
    net = _Net(layout)
    names = floor_names or {}
    if start and start == goal:
        return {"steps": ["You are there."], "lines": [], "metres": 0, "seconds": 0}
    ways_in = [n for n, s in enumerate(net.stops) if s.entrance]
    begin = [n for n in ways_in if f"in:{net.stops[n].entrance}" == start] if start.startswith("in:") else net.doors[start] if start else ways_in
    end = set(ways_in if goal == WAY_OUT else net.doors[goal])
    if not begin or not end:
        raise NoWay("The plan shows no door there.")
    known: Dict[int, Tuple[float, int, str]] = {n: (0.0, -1, "") for n in begin}
    todo = [(0.0, n) for n in begin]
    last = -1
    while todo:
        seconds, stop = heapq.heappop(todo)
        if seconds > known[stop][0]:
            continue
        if stop in end:
            last = stop
            break
        for other, more, walk in net.next(stop, step_free):
            if other not in known or seconds + more < known[other][0] - 1e-9:
                known[other] = (seconds + more, stop, walk)
                heapq.heappush(todo, (seconds + more, other))
    if last < 0:
        raise NoWay("There is no way without steps on the plan." if step_free else "The plan shows no way there.")
    legs, stop = [], last
    while known[stop][1] >= 0:
        legs.append((known[stop][1], stop, known[stop][2]))
        stop = known[stop][1]
    legs.reverse()
    # One piece for each floor: from a door along corridors to another door.
    pieces: List[Tuple[int, int, List[Point]]] = []
    for a, b, walk in legs:
        if not walk:
            continue
        line = net.line(walk, a, b)
        if pieces and pieces[-1][1] == a:
            pieces[-1] = (pieces[-1][0], b, pieces[-1][2] + line)
        else:
            pieces.append((a, b, line))
    steps: List[str] = []
    lines = []
    for n, (a, b, line) in enumerate(pieces):
        points, up_or_down = _smooth(line), ""
        floor = net.parts[net.on[a][0]]["floor"]
        if n + 1 < len(pieces):
            then = net.parts[net.on[pieces[n + 1][0]][0]]["floor"]
            up_or_down = f"{'up' if then > floor else 'down'} to {names.get(then) or f'Floor {then}'}"
        steps += _words(net, net.stops[a], net.stops[b], points, up_or_down)
        lines.append({"floor": floor, "points": [list(p) for p in points]})
    return {"steps": steps, "lines": lines, "metres": round(sum(_metres(line) for _, _, line in pieces)), "seconds": round(known[last][0])}


def _smooth(line: List[Point]) -> List[Point]:
    """Without points that are there twice or lie on a straight piece."""
    points: List[Point] = []
    for p in line:
        if points and p == points[-1]:
            continue
        while len(points) > 1 and _turn(_heading(points[-2], points[-1]), _heading(points[-1], p)) == "":
            points.pop()
        points.append(p)
    return points


def _heading(a: Point, b: Point) -> Point:
    dx, dy = b[0] - a[0], b[1] - a[1]
    return ((1.0 if dx > 0 else -1.0), 0.0) if abs(dx) > abs(dy) else (0.0, (1.0 if dy > 0 else -1.0))


def _turn(old: Point, new: Point) -> str:
    """y goes down, so turning clockwise is to the right."""
    cross = old[0] * new[1] - old[1] * new[0]
    return "right" if cross > 0 else "left" if cross < 0 else "" if old == new else "back"


def _words(net: _Net, a: _Stop, b: _Stop, points: List[Point], up_or_down: str) -> List[str]:
    pieces = [(_heading(p, q), abs(p[0] - q[0]) + abs(p[1] - q[1])) for p, q in zip(points, points[1:], strict=False)]
    begins = f"Go in at {net.ways_in[a.entrance - 1]['name']}" if a.entrance else f"Leave {_code(net.parts[a.part])}"
    side = "straight ahead"
    if b.part and len(pieces) > 1:  # the last piece only leads from the middle of the corridor to the door
        turn = _turn(pieces[-2][0], pieces[-1][0])
        side = f"on your {turn}" if turn in ("left", "right") else side
        pieces = pieces[:-1]
    does = [begins]
    for n, (heading, metres) in enumerate(pieces):
        if n:
            turn = _turn(pieces[n - 1][0], heading)
            does.append(f"turn {turn}" if turn != "back" else "turn around")
        if metres >= 3:
            does.append(f"go straight ahead for about {round(metres)} m")
    steps = [f"{', '.join(does[:-1])} and {does[-1]}." if len(does) > 1 else f"{does[0]}."]
    if b.entrance:
        return [*steps, f"You are at {net.ways_in[b.entrance - 1]['name']}."]
    part = net.parts[b.part]
    if not up_or_down:
        return [*steps, f"{_code(part)} is {side}."]
    return [*steps, f"Take {part['name']} {side} {up_or_down}."]


# ---- the campus ---------------------------------------------------------------------------------
class Ways:
    def __init__(self, store: OmniSpaceStore) -> None:
        self.store = store

    def keep(self, building: Dict[str, Any], layout: Layout, spaces: Dict[str, str], lowest: int, at: str) -> None:
        """What was published, so that it stays the same for everybody while the plan is changed, and also when the plan is deleted."""
        self.store.building_models[building["building_id"]] = {
            "building_id": building["building_id"], "tenant_id": building["tenant_id"], "layout": layout, "spaces": dict(spaces), "lowest": lowest, "published_at": at}

    def _kept(self, building: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        kept = self.store.building_models.get(building["building_id"])
        if kept:
            return kept
        plan = self.store.building_plans.get(building.get("plan_id") or "")  # published before 28 December 2026
        version = self.store.building_plan_versions.get(f"{plan['plan_id']}:{plan.get('published_version')}") if plan else None
        if not plan or not version:
            return None
        return {"layout": version["layout"], "spaces": plan.get("spaces") or {}, "lowest": (plan.get("spec") or {}).get("lowest", 1), "published_at": plan.get("published_at")}

    def _layout(self, building: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """The published plan with what the rooms are called now. A room that was deleted or moved to another floor since is only a shape."""
        kept = self._kept(building)
        if not kept:
            return None
        parts = []
        for p in kept["layout"]["parts"]:
            part = {k: p[k] for k in ("id", "floor", "kind", "name", "code", "x", "y", "w", "d", "doors")}
            if p.get("shaft"):
                part["shaft"] = p["shaft"]
            if p["kind"] in KINDS:
                space = self.store.spaces.get(kept["spaces"].get(p["id"], ""))
                level = self.store.floors.get(space["floor_id"], {}).get("level") if space else None
                there = space and space["building_id"] == building["building_id"] and level == p["floor"] + kept["lowest"] - 1
                part.update({"space_id": space["space_id"], "code": space["code"], "name": space["name"], "seats": space["capacity"], **({"tags": space["labels"]} if space.get("labels") else {})} if space and there else {"code": "", "name": "Not used now", "seats": 0})
            parts.append(part)
        by_level = {f.get("level"): f["name"] for f in self.store.floors.values() if f["building_id"] == building["building_id"]}
        floors = kept["layout"]["floors"]
        return {"floors": floors, "storey": kept["layout"].get("storey") or 3.6, "parts": parts, "published_at": kept["published_at"],
                "names": {n: by_level.get(n + kept["lowest"] - 1) or f"Floor {n + kept['lowest'] - 1}" for n in range(1, floors + 1)}}

    def model(self, tenant_id: str, building_id: str) -> Dict[str, Any]:
        """The building to look at, flat or in 3D: for everybody of the institution. None if no plan of it was ever published."""
        building = self.store.get_by_tenant(self.store.buildings, tenant_id, building_id)
        layout = self._layout(building)
        if not layout:
            return {"building_id": building_id, "name": building["name"], "model": None}
        width, depth = outline(layout)
        return {"building_id": building_id, "name": building["name"], "model": {
            "floors": [{"number": n, "name": name} for n, name in layout["names"].items()], "storey": layout["storey"], "size": {"w": width, "d": depth},
            "parts": layout["parts"], "entrances": entrances(layout), "published_at": layout["published_at"]}}

    def way(self, tenant_id: str, to: str, start: str = "", step_free: bool = False) -> Dict[str, Any]:
        """
        From a room, or from the entrance if `start` is "" ("in:2": the second one), to a room. Between two buildings: out of the one, over the
        campus, into the other. Where there is no plan, only what is known is said.
        """
        store = self.store
        goal = store.get_by_tenant(store.spaces, tenant_id, to)
        there = store.enrich_building(store.get_by_tenant(store.buildings, tenant_id, goal["building_id"]))
        room = store.get_by_tenant(store.spaces, tenant_id, start) if start and not start.startswith("in:") else None
        if room is None or room["building_id"] == goal["building_id"]:
            return {"to": goal["code"], "outside": None, "parts": [self._inside(there, start, goal, step_free, room)]}
        here = store.enrich_building(store.get_by_tenant(store.buildings, tenant_id, room["building_id"]))
        return {"to": goal["code"], "outside": self._outside(tenant_id, here, there), "parts": [self._out_of(here, room, step_free), self._inside(there, "", goal, step_free, None)]}

    @staticmethod
    def _part_of(layout: Dict[str, Any], space_id: str) -> str:
        return next((p["id"] for p in layout["parts"] if p.get("space_id") == space_id), "")

    def _go(self, building: Dict[str, Any], find: Callable[[Dict[str, Any]], Tuple[str, str]], step_free: bool, otherwise: str) -> Dict[str, Any]:
        """On the plan of a building, or in the words that are known without one."""
        answer: Dict[str, Any] = {"building_id": building["building_id"], "building": building["name"], "steps": [otherwise], "lines": [], "metres": None, "on_plan": False}
        layout = self._layout(building)
        if not layout:
            return answer
        a, b = find(layout)
        if a is None or not b:
            return answer
        try:
            found = route(layout, a, b, step_free, layout["names"])
        except NoWay as problem:
            known = next((p for p in layout["parts"] if p["id"] == b), None)  # the door that is usual for such a room is not there, so it is not named
            return {**answer, "steps": [f"{problem} {_code(known)} is in {building['name']}, {layout['names'][known['floor']]}. Look at the plan, or ask there." if known else f"{problem} {otherwise}"]}
        return {**answer, **found, "on_plan": True}

    def _inside(self, building: Dict[str, Any], start: str, goal: Dict[str, Any], step_free: bool, room: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        where = self.store.get_space_navigation(goal["tenant_id"], goal["space_id"])["step_by_step"]

        def find(layout: Dict[str, Any]) -> Tuple[Any, str]:
            begin = (self._part_of(layout, room["space_id"]) or None) if room else start
            return begin, self._part_of(layout, goal["space_id"])

        return self._go(building, find, step_free, where)

    def _out_of(self, building: Dict[str, Any], room: Dict[str, Any], step_free: bool) -> Dict[str, Any]:
        return self._go(building, lambda layout: (self._part_of(layout, room["space_id"]) or None, WAY_OUT), step_free, f"Leave {building['name']}.")

    def _outside(self, tenant_id: str, here: Dict[str, Any], there: Dict[str, Any]) -> Dict[str, Any]:
        """Between two buildings: minutes that somebody entered count more than a guess from the map."""
        known = next((t["walk_time_mins"] for t in self.store.building_transit_matrix
                      if t["tenant_id"] == tenant_id and (t["from_building_id"], t["to_building_id"]) == (here["building_id"], there["building_id"])), None)
        a, b = ((x["latitude"], x["longitude"]) for x in (here, there))
        mapped = None not in (*a, *b)
        metres = round(metres_between(a, b)) if mapped else None
        minutes = known if known is not None else max(1, round(metres * DETOUR / METRES_PER_MINUTE)) if metres is not None else None
        link = f"https://www.google.com/maps/dir/?api=1&origin={a[0]},{a[1]}&destination={b[0]},{b[1]}&travelmode=walking" if mapped else None
        return {"from": here["name"], "to": there["name"], "minutes": minutes, "metres": metres, "map_link": link}
