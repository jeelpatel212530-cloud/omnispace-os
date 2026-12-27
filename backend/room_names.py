"""
Which room is meant. A room code is unique in an institution, but many campuses number the rooms of every building from
101. Then the building stands in front (C-101) and what is on the door is kept as `number`. A timetable, a calendar or a
machine may name such a room in any usual way: C-101, Block C 101, 101 (Block C), or 101 and the building in its own column.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from backend.source_reader import plain_code

Room = Dict[str, Any]
Building = Dict[str, Any]
_GENERAL = frozenset("BLOCK BLK BUILDING BLDG WING TOWER THE OF AND".split())
_A_BUILDING = _GENERAL - {"THE", "OF", "AND"}
_ABOUT_A_LIST = re.compile(r"(?:rooms?|list|of|the|in|all|details?|data|master|final|new|copy|seats?|capacity|\d{4}|-)", re.I)
_GENERAL_WORD = re.compile(rf"\b(?:{'|'.join(sorted(_GENERAL))})\b")
_ROOM_WORD = re.compile(r"\b(?:CLASS\s*ROOM|ROOM|RM)\b\W*(?:NO\b\W*)?")


def _words(text: str) -> List[str]:
    return re.findall(r"[^\W_]+", text.upper())


def _own(words: Iterable[str]) -> List[str]:
    """What only this building is called: C of 'Block C'."""
    return [w for w in words if w not in _GENERAL]


def building_called(text: str, buildings: Iterable[Building], loosely: bool = False) -> Optional[Building]:
    """
    'Block C', 'C Block' and 'C' are one building. 'Building C' can be another one, unless `loosely`: where nothing new is made
    from it, it is Block C if there is no other C. None if no building fits, or more than one.
    """
    words = _words(text)
    own, general = sorted(_own(words)), sorted(set(words) & _GENERAL)
    similar = []
    for building in buildings:
        its = _words(building["name"])
        if sorted(its) == sorted(words):
            return building
        others = sorted(set(its) & _GENERAL)
        if own and sorted(_own(its)) == own and (loosely or not general or not others):
            similar.append(building)
    return similar[0] if len(similar) == 1 else None


def in_front(names: Iterable[str]) -> Dict[str, str]:
    """What stands in front of the numbers of each building: C for Block C or Academic Block C, SCIENCE for Science Block; more of the name where that could be two."""
    can_be = {}
    for name in names:
        words = _words(name)
        own = _own(words)
        letters = [w for w in own if len(w) <= 2]
        short = (letters[0] if len(letters) == 1 else "", " ".join(own[:1]), " ".join(own), " ".join(words))
        can_be[name] = [s for s in dict.fromkeys(short) if re.search(r"[^\W\d]", s)] or [" ".join(name.upper().split())]
    times = Counter(s for found in can_be.values() for s in found)
    return {name: next((s for s in found if times[s] == 1), found[-1]) for name, found in can_be.items()}


def building_of_a_list(names: Iterable[str], buildings: Sequence[Building]) -> str:
    """The building that a sheet or a file is called after: 'Block F' of Block_F_rooms.xlsx. Empty if its name does not say one."""
    for name in names:
        text = " ".join(w for w in re.split(r"[\s_]+", re.sub(r"\.\w{2,4}$", "", name)) if w and not _ABOUT_A_LIST.fullmatch(w))
        known = building_called(text, buildings, loosely=True)
        if known or _own(_words(text)) and set(_words(text)) & _A_BUILDING:
            return str(known["name"]) if known else text
    return ""


def is_a_number(code: str) -> bool:
    """101 or 12A: every building can have it. A code like LH-204 mostly stands for one room."""
    return code.strip()[:1].isdigit()


class RoomNames:
    def __init__(self, store: Any, tenant_id: str) -> None:
        self.rooms: List[Room] = [s for s in store.spaces.values() if s["tenant_id"] == tenant_id]
        self.buildings: List[Building] = [b for b in store.buildings.values() if b["tenant_id"] == tenant_id]
        self._building = {b["building_id"]: b["name"] for b in self.buildings}
        self._front = in_front(self._building.values())
        self._exact: Dict[str, List[Room]] = {}
        ways: List[Dict[str, List[Room]]] = [defaultdict(list) for _ in range(5)]
        self._similar, self._whole, self._short, self._door, self._number = ways
        for room in self.rooms:
            name, number = self.home(room), self.number(room)
            self._exact[room["code"].upper()] = [room]
            self._similar[plain_code(room["code"])].append(room)
            self._door[plain_code(self.door(room))].append(room)
            self._number[plain_code(number)].append(room)
            for way, called in ((self._whole, {" ".join(_words(name))}), (self._short, {" ".join(_own(_words(name))), self._front.get(name, "")})):
                for key in {plain_code(f"{c} {number}") for c in called if c} | {plain_code(f"{number} {c}") for c in called if c}:
                    way[key].append(room)

    def home(self, room: Room) -> str:
        """The name of its building."""
        return str(self._building.get(room["building_id"], ""))

    @staticmethod
    def door(room: Room) -> str:
        """What is on the door: 101 of C-101, but A101 of a room that is called A101."""
        return str(room.get("number") or room["code"]).upper()

    def number(self, room: Room) -> str:
        """What somebody may call it who also says the building: 101 for C-101 in Block C, and for A101 in Block A."""
        code, front = room["code"].upper(), self._front.get(self.home(room), "")
        own = re.fullmatch(rf"{re.escape(front)}[\W_]*(\d.*)", code) if front else None
        return str(room.get("number") or (own[1] if own else code)).upper()

    def find(self, written: str, building: str = "") -> List[Room]:
        """The room that is meant. Empty: there is none. Several: only the building can tell, and nobody has said it."""
        home = building_called(building, self.buildings, loosely=True) if building.strip() else None
        found = self._found(written, home)
        return found if found or home is None or is_a_number(written) else self._found(written)  # LH-204 says by itself which room it is

    def _found(self, written: str, home: Optional[Building] = None) -> List[Room]:
        text = written.strip().upper()
        without = _ROOM_WORD.sub(" ", text)
        keys = (
            (self._exact, text), (self._similar, plain_code(text)), (self._whole, plain_code(without)),
            (self._short, plain_code(_GENERAL_WORD.sub(" ", without))), (self._door, plain_code(without)), (self._number, plain_code(without)),
        )
        for way, key in keys:
            found = [r for r in way.get(key, []) if home is None or r["building_id"] == home["building_id"]] if key else []
            if found:
                return found
        return []

    def where(self, rooms: Iterable[Room]) -> str:
        return ", ".join(f"{r['code']} in {self.home(r)}" for r in rooms)

    def which(self, written: str, found: List[Room]) -> str:
        """Why it cannot be told which of these rooms is meant."""
        if len({r["building_id"] for r in found}) > 1:
            return f"{written.strip()} is in more than one building: {self.where(found[:5])}{' and others' if len(found) > 5 else ''}."
        return f"'{written.strip()}' can be {' or '.join(r['code'] for r in found[:5])}."

    def spellings(self) -> List[str]:
        """All that can stand for a room in the cell of a timetable."""
        found = {r["code"]: None for r in self.rooms}
        for room in self.rooms:
            number, name = self.number(room), self.home(room)
            if is_a_number(number) and name:
                ways = (f"{self._front[name]}-{number}", f"{name} {number}", f"{number} {name}", f"{number} ({name})", *([number] if room.get("number") else []))
                found.update(dict.fromkeys(ways))
        return list(found)

    # -- the same number in several buildings ----------------------------------
    def codes(self, new: Sequence[Tuple[Building, str]], homes: Iterable[Building], moved: Dict[str, Building]) -> Tuple[List[str], List[Tuple[Room, str]]]:
        """
        The code of each new room (its building and its number), and the known rooms that get another code: when a number is in
        several buildings, the building stands in front of all of them. `homes`: all buildings, also those that are only planned.
        `moved`: known rooms that go to another building, by their id.
        """
        place = {h["building_id"]: h for h in homes}
        front = in_front(h["name"] for h in place.values())
        taken = {plain_code(room["code"]) for room in self.rooms}
        known: Dict[str, List[Tuple[Room, Building]]] = defaultdict(list)
        for room in self.rooms:
            if room["building_id"] in place:
                known[plain_code(self.door(room))].append((room, moved.get(room["space_id"]) or place[room["building_id"]]))
        where: Dict[str, set[str]] = defaultdict(set)
        for number, rooms in known.items():
            where[number].update(home["building_id"] for _, home in rooms)
        for home, written in new:
            where[plain_code(written)].add(home["building_id"])
        taken |= {plain_code(written) for _, written in new if len(where[plain_code(written)]) == 1}  # the list itself has a C-101

        def with_building(home: Building, number: str) -> str:
            whole = f"{' '.join(home['name'].upper().split())}-{number}"
            ways = [f"{front[home['name']]}-{number}", whole, *(f"{whole}-{n}" for n in range(2, len(self.rooms) + 4))]
            code = next(w for w in ways if plain_code(w) not in taken)
            taken.add(plain_code(code))
            return code

        found: List[str] = []
        renamed: Dict[str, Tuple[Room, str]] = {}
        for home, written in new:
            number = plain_code(written)
            if len(where[number]) == 1:
                found.append(written)
                continue
            for room, its_home in known[number]:
                if plain_code(room["code"]) == number and room["space_id"] not in renamed:
                    renamed[room["space_id"]] = room, with_building(its_home, self.door(room))
            found.append(with_building(home, written))
        for room in self.rooms:  # C-101 is not a good name for a room in Block D
            if room["space_id"] in moved and room.get("number") and room["space_id"] not in renamed:
                renamed[room["space_id"]] = room, with_building(moved[room["space_id"]], room["number"])
        return found, list(renamed.values())

    def told(self, new: Sequence[Tuple[Building, str]], codes: Sequence[str], renamed: Sequence[Tuple[Room, str]], done: bool) -> List[str]:
        """What `codes` found, for people."""
        several = [(plain_code(written), code) for (_, written), code in zip(new, codes, strict=True) if code != written]
        texts = []
        if several:
            count = len({number for number, _ in several})
            texts.append(f"{count} room number{' is' if count == 1 else 's are'} in more than one building, so the building stands in front: {some([code for _, code in several])}.")
        if renamed:
            texts.append(some([f"{room['code']} in {self.home(room)} {'is now' if done else 'will be'} called {code}" for room, code in renamed]) + ".")
        return texts


def some(texts: Sequence[str], shown: int = 5) -> str:
    return ", ".join(texts[:shown]) + (f" and {len(texts) - shown} more" if len(texts) > shown else "")
