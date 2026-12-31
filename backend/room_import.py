"""
A list of rooms becomes rooms and buildings (docs/connect_your_data.md). New ones are added and what is different is changed;
rooms that are not in the list stay as they are. Two rooms with the same number in two buildings are two rooms.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from backend.core import HARD_EXCLUDED_SPACE_TYPES, MAX_CAPACITY, OmniSpaceStore
from backend.room_names import Building, Room, RoomNames, building_called, is_a_number, some
from backend.source_reader import plain_code, room_type
from backend.spatial_ai import SpatialAIEngine, resolve_floor_level

A_WHOLE_BUILDING = 3  # so many equal codes in a building that the list does not mention are not corrections, they are other rooms



def _which_lab(name: str) -> str:
    """The kind of lab that its name says: "wet_lab" as soon as there may be chemicals or machines, "computer_lab", or "lab" if the name does not say it either."""
    kinds = {room_type(word) for word in re.findall(r"wet lab|language lab|\w+", name.lower())}
    return "wet_lab" if "wet_lab" in kinds else "computer_lab" if "computer_lab" in kinds else "lab"


@dataclass
class _Line:
    said: Dict[str, Any]
    code: str
    home: Optional[Building]
    old: Optional[Room] = None  # the room here that it is about
    unclear: List[Room] = field(default_factory=list)  # it can be each of these
    elsewhere: List[Room] = field(default_factory=list)  # rooms with this number, only in other buildings


class RoomImport:
    def __init__(self, store: OmniSpaceStore, campus: SpatialAIEngine, tenant_id: str) -> None:
        store._assert_tenant(tenant_id)
        self.store, self.campus, self.tenant_id = store, campus, tenant_id
        self.names = RoomNames(store, tenant_id)
        self.homes: List[Building] = list(self.names.buildings)  # and the new ones, which have no real id until they are made
        self.flagged: List[Dict[str, Any]] = []

    def run(self, lines: List[Dict[str, Any]], apply: bool, same_number: Optional[str] = None) -> Dict[str, Any]:
        """
        `same_number`: what it means when the list has a known number in another building. OTHER: that is another room.
        MOVED: the room is there now. Without an answer the more likely one is taken, and the preview says which.
        """
        read = [self._understood(said) for said in lines]
        meant = {r.old["space_id"] for r in read if r.old}
        for r in read:  # a room that the list also has in its own place did not move
            r.elsewhere = [room for room in r.elsewhere if room["space_id"] not in meant]
        moving = [r for r in read if len(r.elsewhere) == 1 and is_a_number(r.elsewhere[0]["code"]) == is_a_number(r.code)]
        as_what = (same_number or self._more_likely(moving, read)) if moving else None
        if as_what == "MOVED":
            for r in moving:
                r.old = r.elsewhere[0]

        good = self._good(read)
        moved = [r for r in good if r.old and r.home and r.home["building_id"] != r.old["building_id"]]
        added = [r for r in good if not r.old]
        new_buildings = [h for h in self.homes[len(self.names.buildings):] if any(r.home is h for r in good)]
        new = [(r.home, r.code) for r in added if r.home]  # a line without a building is only about a room that is here
        codes, renamed = self.names.codes(new, self.homes, {r.old["space_id"]: r.home for r in moved if r.old and r.home})
        for text in self.names.told(new, codes, renamed, done=apply):
            self._flag({}, text, left_out=False)
        if moved:
            ways = [f"{r.old['code']} from {self.names.home(r.old)} to {r.home['name']}" for r in moved if r.old and r.home]
            self._flag({}, f"The building changes for {some(ways)}.", left_out=False)
        if apply:
            for home in new_buildings:
                home["building_id"] = self.campus.add_building("CENTRAL_ADMIN", self.tenant_id, self.tenant_id, home["name"], 1)["building"]["building_id"]
            for room, code in renamed:
                self._edit(room, {"code": code, "number": self.names.door(room)})
        not_said = [r.code for r in added if r.said.get("type") == "lab" and _which_lab(r.said["name"]) == "lab"]
        if not_said:
            one = len(not_said) == 1
            self._flag({}, f"The list does not say what kind of lab {some(not_said)} {'is' if one else 'are'}. To be careful {'it is' if one else 'they are'} protected and not offered as {'a free room' if one else 'free rooms'}. "
                           f"If {'it is a computer lab' if one else 'one is a computer lab'}, change its kind by hand.", left_out=False)
        changed = 0
        for r in good:
            if r.old:
                change = self._difference(r, r.old)
                changed += bool(change)
                if change and apply:
                    self._edit(r.old, change)
        for r, (home, _), code in zip(added, new, codes, strict=True) if apply else ():
            self._add(r, home, code)
        return {
            "rows_processed": len(lines), "anomalies_flagged": sorted(self.flagged, key=lambda f: bool(f["line"])), "applied": apply,
            "rooms_to_add": len(added), "rooms_to_change": changed, "already_there": len(good) - len(added) - changed,
            "buildings_to_add": len(new_buildings), "new_buildings": [h["name"] for h in new_buildings][:50],
            "elsewhere": {"count": len(moving), "as": as_what} if moving else None,
        }

    # -- what the list says --------------------------------------------------
    def _flag(self, said: Dict[str, Any], detail: str, left_out: bool = True) -> None:
        sheet = f"{said['sheet']}: " if said.get("sheet") else ""
        self.flagged.append({"line": said.get("line", 0), "type": "ROOM", "detail": f"{sheet}{detail}", "left_out": left_out})

    def _understood(self, said: Dict[str, Any]) -> _Line:
        code, building = said["code"].strip().upper(), " ".join((said["building"] or "").split())
        home = building_called(building, self.homes) if building else None
        if building and home is None and code:
            home = {"name": building, "building_id": f"new:{building}"}
            self.homes.append(home)
        if not building and len(self.names.buildings) == 1:
            home = self.names.buildings[0]
        r = _Line(said, code, home)
        found = self.names.find(code, home["name"] if home else "") if code else []
        if home:
            here = [room for room in found if room["building_id"] == home["building_id"]]
            r.elsewhere = [] if here else self.names.find(code)
            found = here
        r.old = found[0] if len(found) == 1 else None
        r.unclear = found if len(found) > 1 else []
        return r

    @staticmethod
    def _more_likely(moving: List[_Line], read: List[_Line]) -> str:
        """
        A list that also has the building where the room was, but no longer with this room, corrects it. A list of only
        another building has rooms of its own: surely when they are called 101, and also when there are several of them.
        """
        listed = {r.home["building_id"] for r in read if r.home}
        of_others = [r for r in moving if r.elsewhere[0]["building_id"] not in listed]
        return "OTHER" if any(is_a_number(r.code) for r in of_others) or len(of_others) >= A_WHOLE_BUILDING else "MOVED"

    def _good(self, read: List[_Line]) -> List[_Line]:
        """The lines that can be used. All others are named."""
        good, seen = [], set()
        for r in read:
            said, old = r.said, r.old
            if r.unclear:
                can_be = self.names.which(r.code, r.unclear) if len({x["building_id"] for x in r.unclear}) == 1 else f"{r.code} is in more than one building ({self.names.where(r.unclear[:5])})"
                self._flag(said, f"{can_be.rstrip('.')}, and the list does not say which one is meant.")
                continue
            if not r.code or not (r.home or old):
                self._flag(said, "It has no code." if not r.code else f"It does not say in which building {r.code} is.")
                continue
            if old and r.code not in (old["code"].upper(), self.names.number(old)):
                self._flag(said, f"'{said['code']}' was taken for room {old['code']}, which is already here.", left_out=False)
            code = old["code"].upper() if old else r.code
            key = old["space_id"] if old else (r.home or {}).get("building_id"), plain_code(code)
            if key in seen:
                self._flag(said, f"{code} is already on another line.")
                continue
            seats, level = said["capacity"], said["floor"]
            if seats is None and not old:
                self._flag(said, f"{code}: the number of seats is missing or is not a number.")
                continue
            if seats is not None and not 1 <= seats <= MAX_CAPACITY:
                self._flag(said, f"{code}: it cannot have {seats} seats. The number must be between 1 and {MAX_CAPACITY}.")
                continue
            if level is not None and level > self.campus.MOST_FLOORS:
                self._flag(said, f"{code}: there is no floor {level}. The highest is {self.campus.MOST_FLOORS}.")
                continue
            if said.get("floor_text"):
                self._flag(said, f"{code}: the floor '{said['floor_text']}' is not clear, so {'it stays on the floor where it is' if old else 'it was put on the first floor'}.", left_out=False)
            seen.add(key)
            good.append(r)
        return good

    # -- making it so ------------------------------------------------------------
    def _difference(self, r: _Line, old: Room) -> Dict[str, Any]:
        """Only what the list says, and only where it is different."""
        kind = r.said.get("type")
        if kind == "lab":
            by_name = _which_lab(r.said["name"] or old["name"])
            kind = None if old["type"].endswith("lab") and (old["type"], by_name) != ("wet_lab", "computer_lab") else {"lab": "wet_lab"}.get(by_name, by_name)
        if kind and old["type"] in HARD_EXCLUDED_SPACE_TYPES and kind not in HARD_EXCLUDED_SPACE_TYPES:
            self._flag(r.said, f"{old['code']} is protected here ({old['type'].replace('_', ' ')}), and the list calls it a {kind.replace('_', ' ')}. "
                                       "That was not taken over. If the list is right, change it by hand.", left_out=False)
            kind = None
        here = {
            "name": old["name"], "capacity": old["capacity"], "building_id": old["building_id"], "space_type": old["type"],
            "floor_number": resolve_floor_level(self.store.floors.get(old["floor_id"], {})),
        }
        said = {
            "name": r.said["name"] or None, "capacity": r.said["capacity"], "building_id": r.home["building_id"] if r.home else None,
            "space_type": kind, "floor_number": r.said["floor"],
        }
        return {k: v for k, v in said.items() if v is not None and v != here[k]}

    def _edit(self, room: Room, change: Dict[str, Any]) -> None:
        self.campus.edit_unit("CENTRAL_ADMIN", self.tenant_id, self.tenant_id, room["space_id"], change)

    def _add(self, r: _Line, home: Building, code: str) -> None:
        kind, level = _which_lab(r.said["name"]) if r.said.get("type") == "lab" else r.said.get("type"), r.said["floor"]
        self.campus.add_architectural_unit(
            "CENTRAL_ADMIN", self.tenant_id, self.tenant_id, home["building_id"], 1 if level is None else level, code, r.said["name"] or code,
            space_type={None: "classroom", "lab": "wet_lab"}.get(kind, kind),  # an unknown lab is protected, to be careful
            capacity=r.said["capacity"], number=r.code if code != r.code else "")

