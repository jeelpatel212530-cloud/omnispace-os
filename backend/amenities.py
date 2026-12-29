"""
Everything on a campus that is not a teaching building: a playground, parking, a sports complex, hostels, a cafe, a pool ...

Such a place is a building with another `kind`. So it is found, shown on the map and on the campus model, closed for repairs and asked
about like every building, and its courts, fields or halls are rooms that can be booked. What only places have is here: the kinds,
how many people or cars they hold, and when they are open.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

MOST_HELD = 100_000
MOST_UNITS = 60
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
PLACE_DETAILS = ("kind", "kind_name", "holds", "opens", "closes", "open_days")


class Kind(NamedTuple):
    title: str
    words: str = ""  # how people ask for it, as a regular expression, besides the title
    purpose: str = ""  # eat, park, play, sleep, swim: "where can I eat?"
    outdoor: bool = False  # ground, not a house: no floors, and flat on the campus model
    unit: str = ""  # what is in it, one by one
    unit_type: str = ""  # and as which kind of room
    unit_holds: int = 1
    holds: str = "people"  # what is counted
    color: str = "#64748B"
    height: float = 1.0


KINDS: Dict[str, Kind] = {
    "building": Kind("Building"),
    "sports_complex": Kind("Sports complex", r"sports?\s+(?:cent(?:re|er)|hall|building|grounds?)|indoor\s+stadium", "play", False, "Court", "sports_court", 20, "people", "#06B6D4"),
    "playground": Kind("Playground", r"play\s+area|playing\s+fields?|sports?\s+fields?|cricket\s+ground|football\s+(?:ground|pitch)", "play", True, "Field", "playing_field", 40, "people", "#22C55E", 0.4),
    "swimming_pool": Kind("Swimming pool", r"pool", "swim", True, "Pool", "swimming_pool", 30, "people", "#38BDF8", 0.3),
    "gym": Kind("Gym", r"gymnasium|fitness\s+(?:cent(?:re|er)|room)", "train", False, "Training room", "gym", 30, "people", "#0EA5E9"),
    "canteen": Kind("Canteen", r"cafeteria|mess|food\s+court|dining\s+hall", "eat", False, "Dining hall", "canteen", 100, "seats", "#F97316"),
    "cafe": Kind("Cafe", r"café|coffee(?:\s+(?:shop|bar))?|tea\s+stall|snack\s+bar", "eat", False, "Room", "canteen", 30, "seats", "#FB923C"),
    "hostel": Kind("Hostel", r"dorm(?:itory)?|halls?\s+of\s+residence|residence", "sleep", False, "Room", "hostel_room", 2, "beds", "#EC4899"),
    "guest_house": Kind("Guest house", "", "sleep", False, "Guest room", "guest_room", 2, "beds", "#DB2777"),
    "parking": Kind("Parking", r"car\s+park|parking\s+(?:lot|area|space|place|zone)|bike\s+(?:stand|parking)", "park", True, "", "", 1, "parking places", "#64748B", 0.2),
    "library": Kind("Library", "", "read", False, "Reading room", "library", 40, "seats", "#6366F1"),
    "auditorium": Kind("Auditorium", "", "", False, "Hall", "auditorium", 300, "seats", "#A855F7"),
    "open_air_theatre": Kind("Open-air theatre", r"amphitheat(?:re|er)|oat", "", True, "Stage", "open_air_stage", 200, "seats", "#8B5CF6", 1.5),
    "garden": Kind("Garden", r"lawn|park", "", True, "Lawn", "event_lawn", 100, "people", "#16A34A", 0.8),
    "plaza": Kind("Square", r"plaza|courtyard", "", True, "Area", "event_lawn", 100, "people", "#84CC16", 0.3),
    "health_centre": Kind("Health centre", r"health\s+center|clinic|dispensary|sick\s+room|infirmary|doctor", "see a doctor", False, "", "", 1, "people", "#EF4444"),
    "shop": Kind("Shop", r"stationery(?:\s+shop)?|bookshop|xerox|copy\s+shop", "buy something", False, "", "", 1, "people", "#EAB308"),
    "cash_machine": Kind("Cash machine", r"atm|bank", "get cash", False, "", "", 1, "people", "#14B8A6"),
    "bus_stop": Kind("Bus stop", r"bus\s+(?:stand|station)|shuttle", "", True, "", "", 1, "people", "#0F766E", 2.2),
    "prayer_room": Kind("Prayer room", r"temple|mosque|chapel|church|gurdwara|meditation\s+(?:room|hall)", "pray", False, "", "", 1, "people", "#D97706"),
    "other": Kind("Something else"),
}
_PURPOSES = {
    "eat": r"eat|lunch|dinner|breakfast|food|coffee|tea|snacks?|hungry|drink", "park": r"park(?=\W|$)(?!ing)", "play": r"play|sports?|cricket|football|badminton|tennis|basketball|volleyball",
    "swim": r"swim", "train": r"train|work\s*out|exercise|lift\s+weights", "sleep": r"sleep|stay|live", "read": r"study|read", "see a doctor": r"doctor|medicine|first\s+aid",
    "buy something": r"buy|print", "get cash": r"cash|withdraw", "pray": r"pray|meditate",
}
_TO_DO_THERE = re.compile(r"(\bwhere\s+)?\b(?:can|could|do|may|should)\s+(?:i|we|you|people|students?|visitors?|one)\s+(?:go\s+)?(.+)")
_CLOCK = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")


def _said(kind: Kind) -> str:
    return rf"\b(?:{re.escape(kind.title.lower())}|{kind.words or 'x{99}'})s?\b"


def kind_of(building: Dict[str, Any]) -> Kind:
    return KINDS.get(building.get("kind") or "building", KINDS["other"])


def title_of(building: Dict[str, Any]) -> str:
    return building.get("kind_name") or kind_of(building).title


def is_place(building: Dict[str, Any]) -> bool:
    return (building.get("kind") or "building") != "building"


def _time(value: Any, name: str) -> Optional[str]:
    if value is None:
        return None
    m = _CLOCK.fullmatch(str(value))
    if not m:
        raise ValueError(f"Write the {name} time like 08:30.")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def checked(details: Dict[str, Any]) -> Dict[str, Any]:
    """All place details of one building, with what is missing as None. Raises for what cannot be."""
    kind = details.get("kind") or "building"
    if kind not in KINDS:
        raise ValueError("Choose a kind of place from the list, or 'something else' with your own word for it.")
    own = (details.get("kind_name") or "").strip()[:60] or None
    if kind == "other" and not own:
        raise ValueError("Write what kind of place it is.")
    holds = details.get("holds")
    if holds is not None and not 1 <= int(holds) <= MOST_HELD:
        raise ValueError(f"The number it holds must be between 1 and {MOST_HELD:,}.")
    opens, closes = _time(details.get("opens"), "opening"), _time(details.get("closes"), "closing")
    if (opens is None) != (closes is None):
        raise ValueError("Give both times, when it opens and when it closes, or neither.")
    days = details.get("open_days")
    if days is not None:
        if opens is None:
            raise ValueError("Give the times too, when it opens and when it closes.")
        if not days or any(d not in range(7) for d in days):
            raise ValueError("Choose the days on which it is open.")
        days = sorted(set(days)) if len(set(days)) < 7 else None
    return {"kind": kind, "kind_name": own if kind == "other" else None, "holds": holds, "opens": opens, "closes": closes, "open_days": days}


def _around(hours: Dict[str, Any], now: datetime) -> List[Tuple[datetime, datetime]]:
    """The times it is open, from yesterday to in a week."""
    found = []
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    (h1, m1), (h2, m2) = (map(int, hours[k].split(":")) for k in ("opens", "closes"))
    for n in range(-1, 8):
        day = midnight + timedelta(days=n)
        if hours.get("open_days") is None or day.weekday() in hours["open_days"]:
            start, end = day.replace(hour=h1, minute=m1), day.replace(hour=h2, minute=m2)
            end = end if end > start else end + timedelta(days=1)
            found.append((start.astimezone(timezone.utc), end.astimezone(timezone.utc)))  # so that it is right in the nights when the clocks change
    return found


def is_open(hours: Dict[str, Any], now: datetime) -> Optional[bool]:
    """`now` in the time of the campus. None: nobody has entered it."""
    return any(start <= now.astimezone(timezone.utc) < end for start, end in _around(hours, now)) if hours.get("opens") else None


def opens_next(hours: Dict[str, Any], now: datetime) -> Optional[datetime]:
    return next((start.astimezone(now.tzinfo) for start, _ in _around(hours, now) if start > now.astimezone(timezone.utc)), None) if hours.get("opens") else None


def hours_in_words(hours: Dict[str, Any]) -> str:
    if not hours.get("opens"):
        return ""
    days = hours.get("open_days")
    if days is None:
        said = "every day"
    elif len(days) > 2 and days == list(range(days[0], days[-1] + 1)):
        said = f"{DAYS[days[0]]} to {DAYS[days[-1]]}"
    else:
        names = [DAYS[d] for d in days]
        said = " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))
    return f"{said}, day and night" if hours["opens"] == hours["closes"] else f"{said}, {hours['opens']} to {hours['closes']}"


def shown(building: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    """What people read about a place, in words."""
    kind = kind_of(building)
    return {
        "title": title_of(building), "is_place": is_place(building), "outdoor": kind.outdoor, "hours": hours_in_words(building),
        "open_now": is_open(building, now), "holds": f"{building['holds']:,} {kind.holds}" if building.get("holds") else "",
    }


def kinds_shown() -> List[Dict[str, Any]]:
    """The list somebody chooses from."""
    return [{"kind": k, "title": kind.title, "outdoor": kind.outdoor, "unit": kind.unit, "holds": kind.holds} for k, kind in KINDS.items() if k != "building"]


def asked_kinds(text: str) -> List[str]:
    """The kinds a sentence names, by their name or by what somebody wants to do there."""
    m = _TO_DO_THERE.search(text)
    wanted = [purpose for purpose, words in _PURPOSES.items() if m and re.search(rf"\b(?:{words})\b", m.group(2))]
    if m and (m.group(1) or wanted):  # "where can I park?" is not about a park
        by_wish = [k for k, kind in KINDS.items() if kind.purpose and kind.purpose in wanted]
        if by_wish:
            return by_wish
    return [k for k, kind in KINDS.items() if k not in ("building", "other") and re.search(_said(kind), text)]


def a_house_of_prayer(text: str) -> str:
    """'temple', 'mosque' ...: people of one faith ask for theirs, and a prayer room for everybody is not that."""
    found = re.search(r"\b(temple|mosque|chapel|church|gurdwara)(?:e?s)?\b", text.lower())
    return found.group(1) if found else ""


def wants_to_do(text: str) -> bool:
    """'Can I swim now?': whether the place for it is open."""
    m = _TO_DO_THERE.search(text)
    return bool(m and not m.group(1) and any(re.search(rf"\b(?:{words})\b", m.group(2)) for words in _PURPOSES.values()))


def a_name_of_its_own(word: str, name: str) -> bool:
    """Whether this one word of a place's name can stand for the place. In 'Library Cafe', 'library' cannot: that would be a library."""
    words = re.findall(r"[a-z0-9]+", name.lower())
    while len(words) > 1 and words[-1] in ("block", "building", "wing", "tower", "annex", "annexe", "hall", "house"):
        words.pop()
    return word == words[-1] or not any(re.fullmatch(_said(kind), word) for k, kind in KINDS.items() if k not in ("building", "other"))


def kind_for(rooms: List[str]) -> str:
    """What a building with these kinds of rooms is: a hostel if most of them are bedrooms, a sports complex if nobody teaches there."""
    for kind, types in (("hostel", {"hostel_room"}), ("guest_house", {"guest_room"}), ("sports_complex", {"sports_court", "gym", "swimming_pool"}), ("canteen", {"canteen"})):
        if sum(r in types for r in rooms) * 2 > len(rooms):
            return kind
    return "building"
