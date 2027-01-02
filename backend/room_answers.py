"""
A yes or a no to what somebody asks about rooms: whether a group fits, which of two is larger, whether a room is in a building or on a floor, and what is not known
about rooms at all (for backend/assistant.py). Before, such a question got the facts of the room, and the person had to compare them.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from backend.source_reader import floor_of

Room = Dict[str, Any]
_FITS = re.compile(r"\b(?:fits?|sits?|holds?|accommodate|seat|takes?|enough|too\s+(?:small|tiny|big|large)|(?:big|large)\s+enough|room\s+for|space\s+for|squeeze)\b")
_WHETHER = re.compile(r"^(?:(?:so|and|ok(?:ay)?|but|hey|hi)\b[\s,]*)*(?:is|are|can|could|would|will|does|do|did|may|has|have)\b|[,.;]\s*(?:so\s+|and\s+)?(?:is|are|can|could|would|will|does|do)\b|\bwhether\b|\bor\s+(?:is\s+(?:it|that)|not)\b")
_LARGER, _SMALLER = re.compile(r"\b(?:bigger|larger|roomier|more\s+(?:seats|chairs|places|space|room|people))\b"), re.compile(r"\b(?:smaller|fewer\s+(?:seats|chairs|places|people)|less\s+(?:space|room))\b")
_BETTER = re.compile(r"\b(?:which|what)\b.*\b(?:better|best|right|suits?|suitable|take|use|choose|pick|recommend)\b|\bshould\s+(?:i|we)\s+(?:take|use|choose|pick)\b")
_WHO = re.compile(r"\bwho(?:\s+(?:has|have))?\s+(?:booked|reserved|teaches|gives|holds|is\s+(?:teaching|giving|holding)|organi[sz]es)\b|\b(?:which|what)\s+(?:students|people|teacher|lecturer|professor|group)\b(?!\s+(?:size|of\s+\d))")
_COUNTED = ("two", "three", "four", "five", "six")
_SAME_HOUSE = re.compile(r"\b(?:same|one)\s+(?:building|house|block)\b")
_BIGGER_THAN = re.compile(r"\b(bigger|larger|roomier|more\s+space|smaller)\b[^?]*\bthan\b")
_SAME_FLOOR = re.compile(r"\b(?:same|one)\s+floor\b")
_IS_ON = re.compile(r"\b(?:on|at)\s+(?:the\s+)?(ground|first|second|third|fourth|fifth|sixth|\d+(?:st|nd|rd|th)?)\s+floor\b|\bon\s+floor\s+(\d+)\b")
_WHAT_IS_IN_IT = (r"white\s?boards?|black\s?boards?|smart\s?boards?|air\s?con\w*|a/?c|fans?|heaters?|heating|sockets?|plugs?|power\s+points?|computers?|pcs?|screens?|speakers?|microphones?|mics?|sound\s+system|printers?|wi-?fi|windows?"
                  r"|curtains?|blinds|sinks?|pianos?|lifts?|ramps?|wheelchair\w*|cameras?|toilets?|carpets?|lockers?|clocks?|tv|television|internet")
_HAS_IT = re.compile(rf"\b(?:has|have|got|with|is\s+there|are\s+there|any)\b[^?]*?\b({_WHAT_IS_IN_IT})\b")
_IS_KNOWN_NOWHERE = re.compile(
    r"\b(?:who|when|how\s+often|what\s+time)\b.*\b(?:cleans?|cleaned|swept|painted|built|renovated|named|locks?|unlocks?|owns?|in\s+charge|responsible|looks?\s+after)\b|\b(?:temperature|humidity|password|phone\s+number|colou?r|square\s+(?:met\w+|feet))\b"
    r"|\bhow\s+(?:often|warm|hot|cold|clean|old|tall|long\s+is\s+the\s+room|high|wide|noisy|quiet)\b|\bnext\s+(?:to|door)\b|\b(?:nearest|closest|near|opposite|beside)\b|\bwho\s+(?:has|keeps)\s+the\s+keys?\b"
    # "What is the code of K15?", "How do I open B11?", "Who guards B20 at night?": for the people who may know it, a document says it
    r"|\b(?:what|which|tell|give|know)\b[^?]*\b(?:codes?|pin|combination|keys?)\b|\bhow\s+(?:do|can|could)\s+(?:i|we)\s+(?:open|unlock|get\s+into)\b|\bwhere\s+(?:is|are)\s+the\s+keys?\b"
    r"|^(?:and\s+|so\s+)?who\s+(?:checks?|guards?|watches|inspects?|repairs?|runs?|manages?|switches|turns?|opens?|closes?|designed|paid|pays|uses\s+it\s+most)\b"
    r"|\b(?:is|are|was|were)\s+(?:the\s+)?(?:ac|a/c|air\s?con\w*|lights?|heating|fans?|doors?|windows?)\b[^?]*\b(?:on|off|open|closed|locked|shut|running)\b")


def _count(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


def a_class_of(text: str) -> Optional[int]:
    """ "Could a class of 110 sit in A101?" """
    found = re.search(r"\b(?:class|group|team|party|bunch|crowd|course|batch)(?:es|s)?\s+of\s+(\d{1,4})\b", text)
    return int(found[1]) if found else None


def in_groups(text: str) -> Optional[int]:
    """ "Will 2 groups of 15 fit into K03?": 30 people."""
    found = re.search(rf"\b(\d{{1,2}}|{'|'.join(_COUNTED)})\s+(?:\w+\s+)?(?:groups|classes|teams|parties)\s+(?:of|with)\s+(\d{{1,3}})\b", text)
    return (int(found[1]) if found[1].isdigit() else _COUNTED.index(found[1]) + 2) * int(found[2]) if found else None


def seats_left(text: str, rooms: Sequence[Room]) -> str:
    """ "If 40 people are in B20, how many seats are left?", "Is there room for 20 more in B20 if 40 are there already?" """
    if len(rooms) != 1:
        return ""
    seats, code = rooms[0]["capacity"], rooms[0]["code"]
    numbers = [int(n) for n in re.findall(r"(?<![\w:.-])\d{1,4}(?![\w:.-]|\s*(?:am|pm)\b)", text)]
    if len(numbers) == 1 and re.search(r"\bhow\s+many\b[^?]*\b(?:left|empty|spare|remain\w*|over|unused)\b", text):
        return f"{code} has {seats} seats, so {seats - numbers[0]} are left with {numbers[0]} people." if numbers[0] <= seats else f"None: {code} has {seats} seats, {numbers[0] - seats} too few for {numbers[0]} people."
    if len(numbers) == 2 and _WHETHER.search(text) and re.search(r"\b(?:more|another|further|extra|additional)\b", text) and re.search(r"\b(?:already|there|inside|if|when)\b", text):
        n = sum(numbers)
        return f"{'Yes' if n <= seats else 'No'}, {code} has {seats} seats, {'enough' if n <= seats else f'{n - seats} too few'} for {n} people."
    return ""


def does_it_fit(text: str, rooms: Sequence[Room], people: Optional[int]) -> str:
    """ "We are 50, is K15 enough?": "No, K15 has 48 seats, 2 too few for 50 people." """
    if not people or len(rooms) != 1 or not _FITS.search(text) or not _WHETHER.search(text):
        return ""
    seats, code = rooms[0]["capacity"], rooms[0]["code"]
    asks_too_small = re.search(r"\btoo\s+(?:small|tiny)\b", text) and not re.search(r"\b(?:fits?|sits?|holds?|enough|big|large)\b", text)
    fits = seats >= people
    return f"{'Yes' if fits != bool(asks_too_small) else 'No'}, {code} has {_count(seats, 'seat')}, {'enough' if fits else f'{people - seats} too few'} for {people} people."


def which_of_two(text: str, rooms: Sequence[Room], people: Optional[int]) -> str:
    """ "Is B20 bigger than K15?", "Does K03 or B11 have more chairs?", "Which is better for 30 people, K15 or K03?" """
    if len(rooms) != 2 or re.search(r"\b(?:how\s+(?:many|much)|difference|together|altogether|(?:which|what)\s+(?:floor|building|level)|where|when|what's\s+on)\b", text):
        return ""
    (one, other), larger, smaller = rooms, _LARGER.search(text), _SMALLER.search(text)
    each = f"{one['code']} has {_count(one['capacity'], 'seat')} and {other['code']} {other['capacity']}"
    if (larger or smaller) and re.search(r"\bthan\b", text) and _WHETHER.search(text):
        if one["capacity"] == other["capacity"]:
            return f"No, they are the same size: {each}."
        return f"{'Yes' if (one['capacity'] > other['capacity']) == bool(larger) else 'No'}, {each}."
    if (larger or smaller) and re.search(r"\b(?:or|which|and)\b", text):
        if one["capacity"] == other["capacity"]:
            return f"They are the same size: {each}."
        found = max(rooms, key=lambda r: r["capacity"]) if larger else min(rooms, key=lambda r: r["capacity"])
        return f"{found['code']} is the {'larger' if larger else 'smaller'} one: {each}."
    if people and (_BETTER.search(text) or re.search(r"\bor\b.*\b(?:better|best|right|suits?|suitable)\b", text) or re.search(r"\b(?:which|or)\b", text) and _FITS.search(text)):
        fit = sorted((r for r in rooms if r["capacity"] >= people), key=lambda r: r["capacity"])
        if not fit:
            return f"Neither is large enough for {people} people: {each}."
        if len(fit) == 1:
            return f"{fit[0]['code']}, because the other one is too small for {people} people: {each}."
        return f"Both are large enough for {people} people: {each}."
    if re.search(r"\bsame\s+size\b", text):
        return f"{'Yes' if one['capacity'] == other['capacity'] else 'No'}, {each}."
    return ""


def where_it_is(text: str, rooms: Sequence[Room], houses_named: Sequence[str], place: Callable[[Room], Tuple[str, str]]) -> str:
    """ "Is K03 in the Barn House?", "Are K03 and K15 on the same floor?", "Is B11 on the ground floor?" """
    if not _WHETHER.search(text):
        return ""
    if len(rooms) == 2 and (_SAME_HOUSE.search(text) or _SAME_FLOOR.search(text)):
        (house, floor), (other, above) = place(rooms[0]), place(rooms[1])
        same = house == other and (floor == above or not _SAME_FLOOR.search(text))
        where = " and ".join(f"{r['code']} is in {', '.join(p for p in at if p)}" for r, at in zip(rooms, (place(rooms[0]), place(rooms[1])), strict=True))
        return f"{'Yes' if same else 'No'}, {where}."
    if len(rooms) != 1:
        return ""
    house, floor = place(rooms[0])
    here = f"{rooms[0]['code']} is in {', '.join(p for p in (house, floor) if p)}."
    asked = _IS_ON.search(text)
    if asked and floor and (level := floor_of(floor)) is not None and re.match(r"(?:so\s+|and\s+)?(?:is|isn't)\b", text):
        return f"{'Yes' if level == floor_of(asked[1] or asked[2]) and (not houses_named or house in houses_named) else 'No'}, {here}"
    if len(houses_named) == 1 and re.match(rf"(?:so\s+|and\s+)?(?:is|isn't)\s+(?:the\s+)?(?:room\s+)?{re.escape(rooms[0]['code'].lower())}\s+(?:also\s+|really\s+)?(?:in|inside|at|part\s+of)\b", text):
        return f"{'Yes' if house == houses_named[0] else 'No'}, {here}"
    return ""


def what_is_in_it(text: str, rooms: Sequence[Room]) -> str:
    """ "Is there a projector in B11?" is known, a whiteboard is not. What a document says about it is looked for before (see `thing_in_a_room`)."""
    if not rooms or len(rooms) > 3:
        return ""
    if re.search(r"\b(?:is\s+there|does|has|have|do)\b[^?]*\bprojectors?\b", text) and _WHETHER.search(text) and not re.search(r"\b(?:work\w*|broken|free|available|repair\w*|fix\w*|seats?|how\s+(?:many|big|large)|and|or|where|need)\b", text):
        return " ".join(f"{'Yes' if r.get('has_projector') else 'No'}, {r['code']} has {'a' if r.get('has_projector') else 'no'} projector." for r in rooms)
    if (thing := thing_in_a_room(text)) and _WHETHER.search(text):
        thing = "access with a wheelchair" if "wheelchair" in thing else thing
        return f"I do not know about {thing} in {rooms[0]['code']}: nobody has entered that. It has {'a' if rooms[0].get('has_projector') else 'no'} projector."
    return ""


def thing_in_a_room(text: str) -> str:
    """The equipment somebody asks about that is not kept for a room, in their word."""
    found = _HAS_IT.search(text)
    return found[1] if found and not re.search(r"\b(?:broken|repair\w*|fix\w*|work(?:s|ing)?|projectors?)\b", text) else ""


def than_this_one(text: str) -> str:
    """ "Is there a bigger room than K15 free tomorrow at 10?": "larger" or "smaller"."""
    found = _BIGGER_THAN.search(text)
    if not found or not re.search(r"\b(?:is\s+there|are\s+there|which|what|any|need|find|show|have)\b", text) or not re.search(r"\b(?:rooms?|halls?|anything|something|somewhere|one)\b", text):
        return ""
    return "smaller" if found[1] == "smaller" else "larger"


def who_it_is(text: str) -> bool:
    """ "Who booked B20 tomorrow?", "Which students are in K03 now?": only what is on is told, not who it is."""
    return bool(_WHO.search(text))


_LOST = r"\b(?:i|we|my\s+\w+|somebody|someone)\s+(?:have\s+|has\s+|'ve\s+|must\s+have\s+|may\s+have\s+|think\s+i\s+)*(?:lost|left\s+(?:my|our|his|her|their|an?)|forgot\w*\s+(?:my|our|his|her|their|an?)|misplaced|dropped\s+my)\b"
_IN_NO_LIST = re.compile(
    _LOST +
    r"|\b(?:need|have|get|got)\s+(?:an?|the|my)\s+(?:\w+\s+)?(?:key|card|badge|permit|licen[cs]e|ticket)\b"
    r"|\b(?:furthest|farthest|nearest|closest|quietest|loudest|warmest|coldest|coolest|brightest|darkest|newest|oldest|cleanest|nicest|busiest|best|most\s+(?:popular|used|comfortable|beautiful|modern))\b"
    r"|\bused\s+(?:the\s+)?(?:most|least)\b|\bclass(?:es)?\b[^?]*\bmost\s+(?:people|students)\b"
    r"|\b(?:white|black|smart)\s?boards?\b|\bwindows?\b|\bwheel\s?chairs?\b|\bstep[\s-]?free\b|\bnow\s+but\s+(?:booked|taken|in\s+use)\b|\bair[\s-]?condition\w*\b|\bsockets?\b|\b(?:piano|microphones?|kitchen|sink|carpet|heating)\b"
)


_TWICE = re.compile(
    r"\bat\s+\d{1,2}(?:[:.]\d\d)?(?:\s*[ap]m)?\s+(?:or|and)\s+(?:also\s+)?at\s+\d"
    r"|\b(?:which|what)\s+(?:floor|building|level)\b.*\band\s+(?:is|are|does|which|how)\b"
    r"|\b(?:largest|biggest)\b[^?]*\band\s+(?:also\s+)?(?:is\s+)?the\s+smallest\b|\bsmallest\b[^?]*\band\s+(?:also\s+)?(?:is\s+)?the\s+(?:largest|biggest)\b"
    r"|\b(?:largest|biggest|smallest)\s+(?:room|hall|classroom)\b[^?]*\bor\b"
    r"|\bwhat\s+time\s+(?:is|does)\b.*\band\s+is\s+(?:the|that)\s+room\b|\bnow\s*\?\s*(?:and|or)\s+(?:what\s+about\s+)?(?:tomorrow|today|tonight|later|on|at|this|next)\b"
)


def two_in_one(text: str) -> bool:
    """ "Is E17 free at 8 pm or at 9 pm?", "Free rooms now? And tomorrow at 9?": one list of rooms answers only half of it."""
    return bool(_TWICE.search(text))


def something_lost(text: str) -> bool:
    """ "I left my bag in E17", "We lost an umbrella"."""
    return bool(re.search(_LOST, text))


def no_list_says_it(text: str) -> bool:
    """ "Do I need a key for the lab?", "Which room is used the most?": no list of rooms and no timetable tells that, so none is shown."""
    return bool(_IN_NO_LIST.search(text))


def the_floors(text: str, rooms: Sequence[Room], floor_name: Callable[[Room], str]) -> str:
    """ "Are all rooms on the same floor?", "Which floor has the most rooms?", "How many seats are there altogether?" """
    if re.search(r"\b(?:how\s+many\s+(?:seats|places)|capacity)\b", text) and re.search(r"\b(?:together|altogether|combined|in\s+total|in\s+all|total)\b", text) and rooms and not re.search(r"\d", text):
        return f"All {len(rooms)} rooms together have {sum(r['capacity'] for r in rooms)} seats." if len(rooms) > 1 else ""
    by_floor: Dict[str, List[Room]] = {}
    for r in rooms:
        by_floor.setdefault(floor_name(r), []).append(r)
    if "" in by_floor or not by_floor:
        return ""
    each = ", ".join(f"{name}: {_count(len(some), 'room')}" for name, some in sorted(by_floor.items(), key=lambda x: (floor_of(x[0]) is None, floor_of(x[0]) or 0, x[0])))
    if re.search(r"\b(?:same|one|single)\s+(?:floor|level|storey)\b", text) and re.match(r"(?:are|is)\b.*\b(?:all|every|everything|rooms)\b", text):
        return f"Yes, all {len(rooms)} rooms are on one floor: {next(iter(by_floor))}." if len(by_floor) == 1 else f"No. {each}."
    if which := re.search(r"\b(?:which|what)\s+(?:floor|level|storey)\s+(?:has|have|holds)\s+(?:the\s+)?(most|fewest|least)\s+rooms\b", text):
        if len(by_floor) == 1:
            return f"All {len(rooms)} rooms are on one floor: {next(iter(by_floor))}."
        count = (max if which[1] == "most" else min)(map(len, by_floor.values()))
        names = [name for name, some in by_floor.items() if len(some) == count]
        return f"{' and '.join(names)} {'has' if len(names) == 1 else 'have'} the {'most' if which[1] == 'most' else 'fewest'} rooms. {each}."
    return ""


def nothing_is_known(text: str) -> bool:
    """ "Who cleans B20?", "How warm is it in K03?", "Which room is next to K03?": nobody enters that anywhere."""
    return bool(_IS_KNOWN_NOWHERE.search(text))


def floors_of(text: str, house: str, floors: Sequence[str]) -> str:
    """ "How many floors does the Barn House have?" """
    if not floors or not re.search(r"\bhow\s+many\s+(?:floors?|levels?|stor(?:eys?|ies))\b", text):
        return ""
    return f"{house} has {_count(len(floors), 'floor')}{' here' if len(floors) == 1 else ''}: {', '.join(sorted(floors, key=lambda f: (floor_of(f) is None, floor_of(f) or 0, f)))}."


def of_exactly(text: str, rooms: Sequence[Room], listed: Callable[[List[Room]], str]) -> str:
    """ "Is there a room with exactly 48 seats?" """
    found = re.search(r"\bexactly\s+(\d{1,4})\b|\b(\d{1,4})\s+(?:seats?|people)\s+exactly\b", text)
    if not found or not re.search(r"\b(?:rooms?|halls?|classrooms?)\b", text):
        return ""
    n = int(found[1] or found[2])
    fit = [r for r in rooms if r["capacity"] == n]
    yes = "Yes, " if fit and re.match(r"(?:is|are|do|have)\b", text) else ""
    return f"{yes}{_count(len(fit), 'room')} with exactly {n} seats: {listed(fit)}." if fit else f"No room has exactly {n} seats."


def without_projector(text: str, rooms: Sequence[Room], listed: Callable[[List[Room]], str]) -> str:
    """ "Which rooms have no projector?" """
    if not re.search(r"\b(?:no|without(?:\s+an?)?|lacks?|(?:do|does)\s*(?:not|n't)\s+have(?:\s+an?)?|missing(?:\s+an?)?)\s+projectors?\b", text) or not re.search(r"\b(?:which|what|rooms|list|show|any|all|how\s+many|every)\b", text) or re.search(r"\b(?:free|available|empty|need)\b", text):
        return ""
    fit = sorted((r for r in rooms if not r.get("has_projector")), key=lambda r: r["code"])
    return f"{_count(len(fit), 'room')} without a projector: {listed(fit)}." if fit else "Every room has a projector."


def with_projector(text: str, rooms: Sequence[Room], listed: Callable[[List[Room]], str]) -> str:
    """ "How many rooms have a projector?" """
    if not re.search(r"\b(?:how\s+many|do\s+all|does\s+every|have\s+all)\b[^?]*\brooms?\b[^?]*\bprojectors?\b", text) or re.search(r"\b(?:no|not|without|lacks?|free|available|empty|need|broken|work\w*|\d+)\b", text):
        return ""
    fit = sorted((r for r in rooms if r.get("has_projector")), key=lambda r: r["code"])
    if not re.search(r"\bhow\s+many\b", text):
        return "Yes, every room has a projector." if len(fit) == len(rooms) else f"No, {len(fit)} of {len(rooms)} rooms have a projector."
    return f"{len(fit)} of {_count(len(rooms), 'room')} have a projector: {listed(fit)}." if fit else "No room has a projector."


def on_a_floor(text: str, rooms: Sequence[Room], floor_name: Callable[[Room], str], listed: Callable[[List[Room]], str]) -> str:
    """ "Which rooms are on the first floor?" """
    found = _IS_ON.search(text)
    if not found or not re.search(r"\b(?:which|what|how\s+many|list|show|is\s+there|are\s+there)\b[^?]*\brooms?\b", text):
        return ""
    level = floor_of(found[1] or found[2])
    fit = [r for r in rooms if floor_of(floor_name(r)) == level]
    where = f"floor {level}" if level else "the ground floor"
    return f"{_count(len(fit), 'room')} on {where}: {listed(fit)}." if fit else f"There is no room on {where}."
