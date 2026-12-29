"""
From a description in words to a list of wishes for a building, and what is missing or does not add up.

read_words() finds floors, rooms, seats, sizes, stairs, lifts and entrances by fixed rules. Only what it cannot read is given to the
language model of the institution, if there is one (backend/building_plans.py); check_spec() accepts nothing from it that is not a
list of wishes. complete() then decides what nobody said, and says so.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from backend.plan_geometry import KINDS, MOST_FLOORS, MOST_ROOMS

NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(), 1)}
ORDINALS = {w: n for n, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth".split(), 1)}
KIND_WORDS = "|".join(f"(?P<{kind}>{k.words})" for kind, k in KINDS.items() if kind != "wet_lab") + f"|(?P<wet_lab>{KINDS['wet_lab'].words})"
LOOKS = r"(?:(?:large|small|big|new|general|modern|smart|accessible|digital|standard|spacious|additional|separate|dedicated|step-free|wide|main|central|passenger|emergency|fire)\s+)*"
MENTION = re.compile(rf"(?:(?P<count>\d+|an?)\s+)?(?:(?P<before>\d+)[- ]?(?:seat(?:er|s)?|person|student)s?\s+)?{LOOKS}\b(?:{KIND_WORDS})\b")
WHERE = re.compile(r"\b(?P<each>(?:on|in|at)?\s*(?:each|every|all)(?: of the)?(?: \d+)? (?:floor|level|store?y|storie)s?|per (?:floor|level|store?y))\b"
                   r"|\b(?:(?:on|in|at) )?(?:the )?(?P<ground>ground) floor\b|\b(?:(?:on|in|at) )?(?:the )?(?P<top>top) floor\b"
                   r"|\b(?:(?:on|in|at) )?(?:the )?(?:floors?|levels?) (?P<list>\d+(?:(?:\s*(?:,|and|to|-)\s*)\d+)*)\b(?!\s*(?:class|lab|office|room))|\b(?:(?:on|in|at) )?(?:the )?(?P<nth>\d+)(?:st|nd|rd|th) floor\b")
SEATS = re.compile(r"\b(?:(?:each )?(?:for|with|of|holding|seating|having)(?: a)?(?: capacity(?: of)?)?(?: up to)?\s+(\d+)\s*(?:students?|seats?|people|persons?|places|desks|computers)?(?: each)?)\b(?!\s*(?:m\b|x|by|metre|meter|floor|\.\d))")
METRES = re.compile(r"(\d+(?:\.\d+)?)\s*(?:m|metres?|meters?)?\s*(?:x|by|×)\s*(\d+(?:\.\d+)?)\s*(?:m|metres?|meters?)\b")
NEAR = re.compile(rf"\b(?:next to|near|beside|close to|adjacent to|by)\s+(?:the\s+|an?\s+)?(?:(?P<stairs>stair(?:case|s|way)?s?)|(?P<lift>lifts?|elevators?)|(?P<entrance>(?:main )?entrance)|(?:{KIND_WORDS}))")
TOTAL = re.compile(r"\b(?:(?:with|and|for)\s+)?(?:an?\s+)?(?:(?:total|overall|whole|combined|maximum)\s+)?(?:student\s+|seating\s+)?capacity\s*(?:of|for|:|is)?\s*(\d+)(?:\s*(?:students?|people|seats?))?"
                   r"|\b(?:for|holds?|holding)\s+(?:a total of\s+)?(\d+)\s+students?\s+(?:in total|altogether|in all)|\b(\d+)\s+students?\s+(?:in total|altogether|in all)")


def _numbers(text: str) -> str:
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text.lower())
    text = re.sub(r"\b(" + "|".join(NUMBERS) + r")\b", lambda m: str(NUMBERS[m[1]]), text)
    text = re.sub(r"\b(" + "|".join(ORDINALS) + r")(?= (?:floor|level|store?y))", lambda m: f"{ORDINALS[m[1]]}th", text)
    return re.sub(r"[ \t]+", " ", text)


def _place(found: Optional[re.Match[str]], floors: int) -> Any:
    if not found:
        return None
    if found["each"]:
        return "each"
    if found["ground"]:
        return [1]
    if found["top"]:
        return [floors]
    if found["nth"]:
        return [int(found["nth"])]
    some: List[int] = []
    for a, b in re.findall(r"(\d+)(?:\s*(?:to|-)\s*(\d+))?", found["list"]):
        some += range(int(a), int(b or a) + 1)
    return sorted(set(some[:MOST_FLOORS]))


def _kind(found: re.Match[str]) -> str:
    return next((kind for kind in KINDS if found[kind]), "")


def only_said(spec: Dict[str, Any], text: str) -> Dict[str, Any]:
    """The wishes a language model read, without the sizes that are not in the text: it likes to add usual ones, and they need not fit its seats."""
    there = {float(n.replace(",", ".")) for n in re.findall(r"\d+(?:[.,]\d+)?", _numbers(text))}
    for room in spec["rooms"]:
        if room["w"] not in there or room["d"] not in there:
            room["w"] = room["d"] = 0.0
    return spec


def read_words(text: str) -> Tuple[Dict[str, Any], List[str]]:
    """The wishes in this text, and the pieces with a number in them that were not understood."""
    name = re.search(r"\b(?:called|named|name:)\s+[\"“']?([A-Z0-9][\w&.' -]{0,60}?)[\"”']?(?=\s+(?:with|for|of|on|that|which|has|having)\b|[,.;\n\"”]|:|$)", text)
    if name:
        text = text[:name.start()] + " " + text[name.end():]
    left = _numbers(text)
    spec: Dict[str, Any] = {"name": name[1].strip() if name else "", "rooms": []}

    def take(pattern: "str | re.Pattern[str]") -> Optional[re.Match[str]]:
        """Find it and take it out, so that nothing reads it a second time."""
        nonlocal left
        found = re.search(pattern, left)
        if found:
            left = f"{left[:found.start()]} ¦ {left[found.end():]}"  # nothing reads across this mark
        return found

    ground_plus = take(r"\bg\s*\+\s*(\d+)\b")
    floors = None if ground_plus else take(r"\b(\d+)[- ](?:floor(?:s|ed)?|store?ys?|stories|storied|storeyed|levels?)\b")
    if ground_plus or floors:
        spec["floors"] = int(ground_plus[1]) + 1 if ground_plus else int(floors[1])  # type: ignore[index]
    total = take(TOTAL)
    if total:
        spec["capacity"] = int(total[1] or total[2] or total[3])
    site = take(r"\b(?:site|plot|land|area) (?:of|is|:|measuring)?\s*(\d+(?:\.\d+)?)\s*(?:m|metres?|meters?)?\s*(?:x|by|×)\s*(\d+(?:\.\d+)?)\s*(?:m|metres?|meters?)?\b")
    if site:
        spec["site"] = [float(site[1]), float(site[2])]
    wide = take(r"\bcorridors? (?:of |with |is |are )?(\d+(?:\.\d+)?) ?(?:m|metres?|meters?)(?: wide)?|\b(\d+(?:\.\d+)?) ?(?:m|metres?|meters?) wide corridors?")
    if wide:
        spec["corridor"] = float(wide[1] or wide[2])
    # Near something is about a room, so stairs and lifts that are only a landmark are not counted below.
    marks = [(m.start(), m.end()) for m in NEAR.finditer(left)]
    for key, words in (("stairs", r"stair(?:case|way)?s?(?: cases?)?"), ("lifts", r"(?:lift|elevator)s?"), ("entrances", r"(?:entrance|entry|entrie)s?(?: and exits?)?")):
        for m in re.finditer(rf"(?:(?P<n>\d+|an?|no|without(?: an?)?)\s+)?(?P<looks>{LOOKS}){words}\b", left):
            if any(a <= m.start() < b or a < m.end() <= b for a, b in marks):
                continue
            said = m["n"] or ""
            spec[key] = 0 if said.startswith(("no", "without")) else 1 if said in ("a", "an") else int(said) if said else -2 if m[0].rstrip().endswith("s") else 1
            if re.search(r"accessible|step-free", m["looks"]) and spec[key]:
                spec["accessible"] = True
            left = left[:m.start()] + "¦" * (m.end() - m.start()) + left[m.end():]
            break
    if re.search(r"\b(?:accessible|step-free|wheelchairs?|barrier-free)\b", left):
        spec["accessible"] = True
    if take(r"\b(?:no|without) (?:washrooms?|toilets?|restrooms?)\b"):
        spec["washrooms"] = False
    else:
        take(r"\b(?:\d+ |an? )?(?:washrooms?|toilets?|restrooms?)(?: (?:on|per) (?:each |every )?floor)?\b")

    unread: List[str] = []
    for sentence in re.split(r"[.;\n](?!\d)", left):
        found = [m for m in MENTION.finditer(sentence) if not any(n.start() < m.end() <= n.end() for n in NEAR.finditer(sentence))]
        first = WHERE.search(sentence[:found[0].start()]) if found else None
        head = _place(first, spec.get("floors") or 1)
        rooms: List[Dict[str, Any]] = []
        used = [(first.start(), first.end())] if first else []
        for n, m in enumerate(found):
            end = found[n + 1].start() if n + 1 < len(found) else len(sentence)
            tail = sentence[m.end():end]
            where, metres = WHERE.search(tail), METRES.search(tail)
            seats = SEATS.search(METRES.sub(lambda x: " " * len(x[0]), tail))
            near = NEAR.search(tail)
            for hit in (where, seats, metres, near):
                if hit:
                    used.append((m.end() + hit.start(), m.end() + hit.end()))
            used.append((m.start(), m.end()))
            plural = m[0].rstrip().endswith("s")
            rooms.append({
                "kind": _kind(m), "count": 1 if m["count"] in ("a", "an") else int(m["count"]) if m["count"] else 0 if plural else 1, "on": _place(where, spec.get("floors") or 1) or head,
                "seats": int(m["before"] or (seats[1] if seats else 0)), "w": float(metres[1]) if metres else 0, "d": float(metres[2]) if metres else 0,
                "near": next((k for k in ("stairs", "lift", "entrance") if near[k]), "") or _kind(near) if near else "",
                "_joined": bool(re.fullmatch(r"\s*(?:,|and|,\s*and|&)?\s*", "".join(" " if any(h and h.start() <= i < h.end() for h in (seats, metres, near)) else c for i, c in enumerate(tail))))})
        for a, b in zip(reversed(rooms[:-1]), reversed(rooms[1:]), strict=False):
            if a.pop("_joined") and a["on"] is None and b["on"]:
                a["on"] = b["on"]  # "8 classrooms and 2 labs on each floor"
        spec["rooms"] += [{k: v for k, v in r.items() if k != "_joined"} for r in rooms]
        rest = list(sentence)
        for a, b in used:
            rest[a:b] = "¦" * (b - a)
        unread += [" ".join(m[0].split()) for m in re.finditer(r"\d+(?:\.\d+)?(?: [a-z-]+){1,3}", "".join(rest))]
    if not spec["name"]:
        what = re.search(r"\b((?:[a-z]+ )?(?:building|block|wing|tower|hostel))\b", _numbers(text))
        spec["name"] = re.sub(r"^(?:the|a|an|this|new|storey|floor|story) ", "", what[1]).capitalize() if what else ""
    return spec, unread


def check_spec(said: Any) -> Dict[str, Any]:
    """The wishes a language model or a file gave, or a ValueError. Nothing that is not known here comes through."""
    def number(value: Any, least: float, most: float, what: str) -> Any:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not least <= value <= most:
            raise ValueError(f"{what}: give a number from {least:g} to {most:g}.")
        return value

    if not isinstance(said, dict) or not isinstance(said.get("rooms"), list) or len(said["rooms"]) > 200:
        raise ValueError("This is not a list of rooms.")
    spec: Dict[str, Any] = {"name": str(said.get("name") or "").strip()[:100], "rooms": []}
    for key, least, most in (("floors", 1, MOST_FLOORS), ("capacity", 0, 100_000), ("stairs", -2, 4), ("lifts", -2, 6), ("entrances", -2, 6)):
        if said.get(key) is not None:
            spec[key] = int(number(said[key], least, most, f"Number of {key}" if key != "capacity" else "Students in all"))
    for key, low, high in (("corridor", 1.2, 10), ("storey", 2.2, 12)):
        if said.get(key):
            spec[key] = float(number(said[key], low, high, "Width of the corridor" if key == "corridor" else "Height of a floor"))
    if said.get("site"):
        if not isinstance(said["site"], (list, tuple)) or len(said["site"]) != 2:
            raise ValueError("Give the length and the width of the site.")
        spec["site"] = [float(number(v, 5, 2000, "Size of the site")) for v in said["site"]]
    spec["accessible"] = bool(said.get("accessible"))
    spec["washrooms"] = said.get("washrooms") is not False
    for room in said["rooms"]:
        if not isinstance(room, dict) or room.get("kind") not in KINDS:
            raise ValueError(f"'{room.get('kind') if isinstance(room, dict) else room}' is not a kind of room.")
        title, on = KINDS[room["kind"]].title, room.get("on")
        if isinstance(on, list):
            on = sorted({int(number(f, 1, MOST_FLOORS, f"{title}, floor")) for f in on}) or None
        elif on not in ("each", None):
            on = None
        near = room.get("near") or ""
        spec["rooms"].append({
            "kind": room["kind"], "count": int(number(room.get("count") or 0, 0, MOST_ROOMS, f"{title}, how many")), "on": on, "seats": int(number(room.get("seats") or 0, 0, 5000, f"{title}, seats")),
            "w": float(number(room.get("w") or 0, 0, 100, f"{title}, width")), "d": float(number(room.get("d") or 0, 0, 100, f"{title}, depth")),
            "near": near if near in KINDS or near in ("stairs", "lift", "entrance") else ""})
    return spec


def complete(spec: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """
    The wishes with everything decided that nobody said, and what somebody should know: {"kind": "assumed" or "conflict", "text"}.
    """
    notes: List[Dict[str, Any]] = []

    def assume(text: str) -> None:
        notes.append({"kind": "assumed", "text": text})

    if not spec["rooms"]:
        if not spec.get("floors") and not spec.get("capacity"):
            raise ValueError("Say which rooms the building should have, for example: 8 classrooms on each floor and 2 laboratories.")
        count = min(20, max(1, math.ceil((spec.get("capacity") or 300 * spec.get("floors", 1)) / KINDS["classroom"].seats / spec.get("floors", 1))))
        spec = {**spec, "rooms": [{"kind": "classroom", "count": count, "on": "each", "seats": 0, "w": 0, "d": 0, "near": ""}]}
        assume(f"No rooms were described. Taken: {count} classrooms on each floor. Change that below.")
    new = {**spec, "name": spec.get("name") or "New building", "washrooms": spec.get("washrooms", True), "accessible": bool(spec.get("accessible")), "capacity": spec.get("capacity") or 0}
    rooms = [dict(r) for r in spec["rooms"]]
    highest = max((f for r in rooms if isinstance(r["on"], list) for f in r["on"]), default=1)
    if not spec.get("floors"):
        new["floors"] = highest
        assume(f"The number of floors was not said. Taken: {highest}.")
    elif highest > spec["floors"]:
        notes.append({"kind": "conflict", "text": f"There should be rooms on floor {highest}, but the building has {spec['floors']} floor{'s' if spec['floors'] != 1 else ''}. They are on the top floor now."})
        for r in rooms:
            if isinstance(r["on"], list):
                r["on"] = sorted({min(f, spec["floors"]) for f in r["on"]})
    if new["floors"] > MOST_FLOORS:
        raise ValueError(f"A building can have {MOST_FLOORS} floors at most.")
    for r in rooms:
        title = KINDS[r["kind"]].title.lower()
        if r["count"] <= 0:
            r["count"] = 2
            assume(f"It was not said how many rooms of the kind {title} there are. Taken: 2.")
        if r["on"] is None:
            r["on"] = "each" if new["floors"] == 1 else None
            if new["floors"] > 1 and r["count"] > 1:
                assume(f"{r['count']} rooms of the kind {title} in the whole building, not on each floor.")
    if new["floors"] == 1:
        new["stairs"] = new["lifts"] = 0
    else:
        if spec.get("stairs", -1) <= 0:
            new["stairs"] = 2
            assume("Two staircases, one at each end." if spec.get("stairs", -1) else "A building with several floors needs stairs. Two were added.")
        elif spec["stairs"] == 1:
            assume("Only one staircase. A second way out is usual in larger buildings; ask your architect.")
        lifts = spec.get("lifts", -1)
        if lifts < 0:
            new["lifts"] = 2 if lifts == -2 else 1
            assume(f"The number of lifts was not said. Taken: {new['lifts']}.")
        elif not lifts and new["accessible"]:
            notes.append({"kind": "conflict", "text": "The building should be accessible, but without a lift nobody gets to the other floors without steps."})
    if spec.get("entrances", -1) <= 0:
        new["entrances"] = 2
        assume("Two entrances, one at each end of the corridor.")
    if new["stairs"] > 4 or new["lifts"] > 6 or new["entrances"] > 6:
        notes.append({"kind": "conflict", "text": "At most 4 staircases, 6 lifts and 6 entrances can be placed by themselves. Add more by hand."})
        new.update(stairs=min(4, new["stairs"]), lifts=min(6, new["lifts"]), entrances=min(6, new["entrances"]))

    times = [r["count"] * (new["floors"] if r["on"] == "each" else len(r["on"]) if r["on"] else 1) for r in rooms]
    if sum(times) > MOST_ROOMS:
        raise ValueError(f"These are {sum(times)} rooms. A plan can have {MOST_ROOMS} at most.")
    teaching = [(r, n) for r, n in zip(rooms, times, strict=True) if KINDS[r["kind"]].teaches]
    known: int = sum(r["seats"] * n for r, n in teaching)
    open_rooms = [(r, n) for r, n in teaching if not r["seats"]]
    if new["capacity"] and known > new["capacity"] or new["capacity"] and not open_rooms and known < new["capacity"]:
        notes.append({"kind": "conflict", "text": f"The rooms that were described hold {known} students, but {new['capacity']} were asked for."})
    factor = 1.0
    if new["capacity"] and open_rooms and known < new["capacity"]:
        usual = sum(KINDS[r["kind"]].seats * n for r, n in open_rooms)
        factor = (new["capacity"] - known) / usual
        if not 0.4 <= factor <= 2:
            each = math.ceil((new["capacity"] - known) / sum(n for _, n in open_rooms))
            notes.append({"kind": "conflict", "text": f"{new['capacity']} students in these rooms would be about {each} in each. " + ("Add rooms or floors." if factor > 1 else "Fewer rooms would be enough.")})
            factor = min(2.0, max(0.4, factor))
    for r in rooms:
        if not r["seats"]:
            r["seats"] = math.ceil(KINDS[r["kind"]].seats * (factor if KINDS[r["kind"]].teaches else 1) - 1e-9)
            if r["w"] and r["d"] and KINDS[r["kind"]].per_seat:
                r["seats"] = max(1, min(r["seats"], int(r["w"] * r["d"] / KINDS[r["kind"]].per_seat)))
            if KINDS[r["kind"]].per_seat:
                assume(f"{KINDS[r['kind']].title}: {r['seats']} seats each.")
        k = KINDS[r["kind"]]
        if k.per_seat and r["w"] and r["d"] and not r.get("given") and r["seats"] > (most := max(1, int(r["w"] * r["d"] / k.per_seat + 1e-6))):  # both were said, and a plan like that could not be published
            notes.append({"kind": "conflict", "text": f"{k.title}: {r['w']:g} by {r['d']:g} m is not enough for {r['seats']}. Taken: {most} seats. Make the rooms larger if more should fit."})
            r["seats"] = most
    new["rooms"] = rooms
    return new, notes
