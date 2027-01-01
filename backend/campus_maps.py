"""
The campus of an institution from its own map: a picture of the map goes in, and its buildings, grounds, parking places and gates come out with their names and sizes.

Two steps. The first reads the map and stores nothing. An admin looks at what was found beside the map, corrects it and takes away what is wrong. The second adds what
is left, each with its place on the ground, so that the 3D campus is arranged as the real one. What the map cannot tell stays marked as a guess: how many floors a
building has, and the size of everything when no sports ground is on the map.
The shapes are found in backend/campus_map.py.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Sequence, Tuple

from backend.amenities import KINDS, asked_kinds
from backend.core import OmniSpaceStore
from backend.file_reading import read_apart
from backend.plan_files import CORES, MEMORY, SECONDS, checked_kind

Point = Tuple[float, float]
MOST_PLACES = 300
# What the map reader calls it -> the kind of place in the app
_KIND = {
    "water": "garden", "dining": "canteen", "shop": "shop", "parking": "parking", "green": "garden", "ground": "playground", "gate": "other", "theatre": "open_air_theatre",
    "hostel": "hostel", "teaching": "building", "office": "building", "building": "building",
}
_OWN_WORD = {"gate": "Gate"}
_FLOORS = {"hostel": 4, "teaching": 3}  # guessed, and shown as a guess


def _size(shape: Sequence[Point]) -> Tuple[float, float, float, float, float]:
    """The middle, and the length, depth and turn (degrees) of the smallest box around it."""
    import cv2
    import numpy as np
    (x, y), (w, d), turn = cv2.minAreaRect(np.array(shape, np.float32))
    if w < d:
        w, d, turn = d, w, turn + 90
    return float(x), float(y), float(w), float(d), float((turn + 90) % 180 - 90)


def area_of(shape: Sequence[Point]) -> float:
    return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(shape, [*shape[1:], shape[0]], strict=True))) / 2


def _is_shape(line: Sequence[Point]) -> bool:
    return len(line) >= 3 and all(len(c) == 2 and all(math.isfinite(v) for v in c) for c in line)


def _in_metres(line: Sequence[Point], size: Sequence[float], metre: float, north: float) -> List[List[float]]:
    """From the middle of the map: x to the east, z to the south."""
    c, s = math.cos(math.radians(north)), math.sin(math.radians(north))
    there = [((x - size[0] / 2) / metre, (y - size[1] / 2) / metre) for x, y in line]
    return [[round(x * c + y * s, 1), round(y * c - x * s, 1)] for x, y in there]


class CampusMaps:
    def __init__(self, store: OmniSpaceStore, spatial: Any) -> None:
        self.store = store
        self.spatial = spatial

    def read(self, tenant_id: str, role: str, actor_tenant: str, filename: str, data: bytes, long: float = 0.0) -> Dict[str, Any]:
        """What the map shows. Nothing is stored. `long`: how many metres the whole picture is wide, when somebody knows it."""
        self.spatial._may_edit_campus(role, actor_tenant, tenant_id, "add_building")
        if checked_kind(filename, data) != "picture":
            raise ValueError("Send the map as a picture: PNG, JPG or WebP. From a PDF, save the page with the map as a picture first.")
        if long and not 50 <= long <= 20_000:
            raise ValueError("The land on the map is between 50 metres and 20 kilometres wide.")
        [seen] = read_apart("map", data, "backend.plan_files", SECONDS, MEMORY, CORES)
        if not seen["is_map"]:
            raise ValueError("This does not look like the map of a campus: there are too few coloured shapes with names. A floor plan belongs under Plan a building.")
        wide, high = seen["size"]
        metre = wide / long if long else seen["metre"]
        known = {b["name"].strip().casefold(): b["building_id"] for b in self.store.list_by_tenant(self.store.buildings, tenant_id)}
        places = []
        taken = {p["name"].strip().casefold() for p in seen["places"]}
        same: Dict[str, int] = {}
        numbered = False
        for n, p in enumerate(seen["places"][:MOST_PLACES]):
            kind = self._kind(p["kind"], p["name"])
            word = p["name"].strip().casefold()
            if word and word in same:  # four houses may all be called Staff quarters
                while f"{word} {same[word]}" in taken:
                    same[word] += 1
                p["name"] = f"{p['name'].strip()} {same[word]}"
                taken.add(p["name"].casefold())
                numbered = True
            elif word:
                same[word] = 2
            _, _, w, d, _ = _size(p["shape"])
            places.append({
                "n": n, "name": p["name"], "kind": kind, "title": KINDS[kind].title, "kind_name": _OWN_WORD.get(p["kind"], "") if kind == "other" else "", "shape": p["shape"], "colour": p["colour"],
                "w": round(w / metre, 1) if metre else 0, "d": round(d / metre, 1) if metre else 0, "floors": 0 if KINDS[kind].outdoor else _FLOORS.get(p["kind"], 1),
                "sure": round(p["sure"], 2), "there": known.get(p["name"].strip().casefold(), ""),
            })
        notes = ["How many floors a building has is not on the map. The numbers are guesses: correct them."]
        if numbered:
            notes.append("Places with the same name got a number.")
        if long:
            notes.append("The size of everything comes from the width that you gave.")
        elif seen["metre_from"] == "houses":
            notes.append("No sports ground is on the map, so the size of everything is a rough guess. Give the width of the land on the map, if you know it.")
        elif metre:
            notes.append(f"The size of everything comes from {seen['metre_from']}, because these grounds have the same size everywhere.")
        bare = sum(not p["name"] for p in places)
        if bare:
            notes.append(f"{bare} place{'s have' if bare > 1 else ' has'} no name that could be read. Write it in, or leave the place out.")
        return {"size": [wide, high], "metre": round(metre, 4), "metre_from": "you" if long else seen["metre_from"], "places": places, "roads": seen["roads"], "notes": notes}

    @staticmethod
    def _kind(seen: str, name: str) -> str:
        """What the app itself makes of the name comes first: it knows a swimming pool, a library and a health centre."""
        own = next((k for k in asked_kinds(name.lower()) if k not in ("building", "other")), "")
        return own if own and KINDS[own].outdoor == KINDS[_KIND[seen]].outdoor or own in ("swimming_pool", "gym", "health_centre", "cash_machine", "bus_stop") else _KIND[seen]

    def add(
        self, tenant_id: str, role: str, actor_tenant: str, size: Sequence[float], metre: float, places: Sequence[Dict[str, Any]],
        roads: Sequence[Dict[str, Any]] = (), north: float = 0.0,
    ) -> Dict[str, Any]:
        """
        The places that an admin left in the list. All of them or none: a wrong one is named, and nothing is added.
        `north`: where north is on the picture, in degrees from its upper edge to the right. In the 3D campus north is always at the top.
        """
        self.spatial._may_edit_campus(role, actor_tenant, tenant_id, "add_building")
        if not places:
            raise ValueError("No place is ticked.")
        if len(places) > MOST_PLACES:
            raise ValueError(f"At most {MOST_PLACES} places at once.")
        if not 0.005 <= metre <= 500:
            raise ValueError("The size of the map is missing. Give the width of the land in metres and read the map again.")
        names: Dict[str, int] = {}
        for p in places:
            name = str(p["name"]).strip()
            if not name:
                raise ValueError("One of the places has no name. Write it in, or take the tick away.")
            if p["kind"] not in KINDS:
                raise ValueError(f"{name}: this kind of place is not known.")
            if name.casefold() in names:
                raise ValueError(f"Two places are called {name}. Give one of them another name.")
            names[name.casefold()] = 1
            if p.get("there"):
                self.store.get_by_tenant(self.store.buildings, tenant_id, p["there"])
            else:
                self.store.check_building_name_is_free(tenant_id, name)
            if not _is_shape(p["shape"]):
                raise ValueError(f"{name}: its shape on the map is missing. Read the map again.")
        if not all(_is_shape(line) for road in roads for line in (road["line"], *road["holes"])):
            raise ValueError("The roads did not arrive completely. Read the map again.")
        made: List[str] = []
        before = {p["there"]: dict(self.store.buildings[p["there"]]) for p in places if p.get("there")}
        try:
            for p in places:
                if p.get("there"):  # the institution has it already: it keeps everything and only moves to where it is on the map
                    self.store.buildings[p["there"]].update(self.on_the_ground(p["shape"], size, metre, north))
                    continue
                outdoor = KINDS[p["kind"]].outdoor
                own_word = {"kind_name": p.get("kind_name") or "Place"} if p["kind"] == "other" else {}
                new = self.spatial.add_building(role, actor_tenant, tenant_id, str(p["name"]).strip(), 1 if outdoor else int(p.get("floors") or 1), kind=p["kind"], **own_word)
                made.append(new["building"]["building_id"])
                self.store.buildings[made[-1]].update(self.on_the_ground(p["shape"], size, metre, north))
        except Exception:
            for building_id in made:
                self.spatial.delete_building(role, actor_tenant, tenant_id, building_id)
            self.store.buildings.update(before)
            raise
        if roads:
            self.store.campus_roads[tenant_id] = {"roads": [
                {"line": _in_metres(road["line"], size, metre, north), "holes": [_in_metres(hole, size, metre, north) for hole in road["holes"]]} for road in roads
            ]}
        return {"added": len(made), "moved": len(before), "building_ids": made}

    @staticmethod
    def on_the_ground(shape: Sequence[Point], size: Sequence[float], metre: float, north: float = 0.0) -> Dict[str, Any]:
        """Where it stands, how large it is, and its outline."""
        line = _in_metres(shape, size, metre, north)
        x, z, w, d, turn = (round(v, 1) for v in _size(line))
        return {"origin": {"x": x, "z": z}, "ground": {"w": w, "d": d, "turn": turn, "shape": line}}
