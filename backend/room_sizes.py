"""Which rooms have more or fewer seats than a number or than another room, whether any is large enough, and how many buildings there are (for backend/assistant.py)."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Sequence

from backend.assistant_reading import read_people

Room = Dict[str, Any]
_ROOMS = r"(?:rooms?|halls?|classrooms?|lecture\s+halls?|spaces?)"
_SEATS = r"(?:\s+(?:seats?|places|chairs|people|students|persons))?"
_MORE = re.compile(rf"\b(?:more\s+than|over|above|bigger\s+than|larger\s+than)\s+(\d{{1,4}}){_SEATS}\b")
_FEWER = re.compile(rf"\b(?:fewer\s+than|less\s+than|under|below|smaller\s+than)\s+(\d{{1,4}}){_SEATS}\b")
_AT_LEAST = re.compile(rf"\b(?:at\s+least|no\s+fewer\s+than|(\d{{1,4}})\s+or\s+more)\s*(\d{{1,4}})?{_SEATS}\b")
_AT_MOST = re.compile(rf"\b(?:at\s+most|up\s+to|no\s+more\s+than)\s+(\d{{1,4}}){_SEATS}\b")
_BETWEEN = re.compile(rf"\b(?:between|from)\s+(\d{{1,4}})\s+(?:and|to)\s+(\d{{1,4}})(?:\s+(?:seats?|places|chairs|people|students|persons))\b")
_ASKS = re.compile(rf"\b(?:how\s+many|which|what|list|show|are\s+there|is\s+there|do\s+(?:we|you)\s+have|give\s+me)\b[^?]*\b{_ROOMS}\b")
_ANOTHER = re.compile(r"\b(smaller|bigger|larger|roomier)\b")
_TOO = re.compile(r"\b(?:is|are|was|would\s+be|seems)\s+(?:much\s+|far\s+|a\s+bit\s+)?too\s+(small|big|large|tiny)\b")
_ANY = re.compile(rf"\b(?:do\s+(?:we|you)\s+have|have\s+(?:we|you)\s+got|is\s+there|are\s+there|does\s+the\s+(?:college|campus|school|university)\s+have)\b[^?]*\b(?:{_ROOMS}|anything|somewhere)\b")
_CAN_TAKE = re.compile(rf"\b(?:which|what)\s+{_ROOMS}\s+(?:can|could|would|will)?\s*(?:takes?|holds?|seats?|fits?|accommodates?|(?:is|are)\s+(?:big|large)\s+enough)\b")
_TOGETHER = re.compile(r"\b(?:together|altogether|combined|in\s+total|all\s+together)\b")
_APART = re.compile(r"\b(?:difference|how\s+(?:many|much)\s+(?:more|fewer|less)|how\s+much\s+(?:bigger|larger|smaller))\b")
_WHOLE = re.compile(r"\b(?:whole|entire|all\s+of\s+the)\s+(?:college|campus|school|university|institute)\b|\b(?:college|campus|school|university|institute)\s+(?:as\s+a\s+whole|all\s+together|altogether|in\s+total)\b")
_SEAT_WORDS = re.compile(r"\bhow\s+many\s+(?:seats|people|students|chairs|places|persons)\b|\bcapacity\b")
_WHICH_HOUSE = re.compile(r"\b(?:which|what)\s+(?:building|house|block|hall)\s+(?:has|offers|holds|seats)\s+(?:the\s+)?(more|most|fewer|fewest)\s+(rooms|seats|people|places|chairs)\b")
_ROOMS_OF = re.compile(rf"\bhow\s+many\s+{_ROOMS}\b")
_HOUSES = re.compile(r"\bhow\s+many\s+(?:buildings|houses|blocks)\b(?!\s+(?:are|is)\s+(?:open|closed))")


def about_sizes(text: str, rooms: Sequence[Room], named: Sequence[Room], houses: Dict[str, Sequence[Room]], inside: Sequence[str], listed: Callable[[List[Room]], str]) -> str:
    """The answer to one of these questions, or "". `rooms`: those that count; `named`: the ones in the sentence; `inside`: the building it names."""
    if _HOUSES.search(text) and not inside and len(houses) > 1:
        return f"There are {len(houses)} buildings: {', '.join(sorted(houses))}."
    if which := _WHICH_HOUSE.search(text):
        of_rooms, count = which[2] == "rooms", {name: sum(1 if which[2] == "rooms" else r["capacity"] for r in theirs) for name, theirs in houses.items() if theirs}
        if len(count) > 1:
            order = sorted(count, key=lambda name: (count[name] if which[1].startswith("few") else -count[name], name))
            what = "rooms" if of_rooms else "seats"
            first = [name for name in order if count[name] == count[order[0]]]
            if len(first) > 1:
                return f"{' and '.join([', '.join(first[:-1]), first[-1]])} have the {'fewest' if which[1].startswith('few') else 'most'} {what}, {count[order[0]]} each." + "".join(f" {name}: {count[name]}." for name in order[len(first):6])
            return f"{order[0]} has the {'fewest' if which[1].startswith('few') else 'most'} {what}, {count[order[0]]}. " + ", ".join(f"{name}: {count[name]}" for name in order[1:6]) + "."
    place = f" in {inside[0]}" if len(inside) == 1 else ""
    people = read_people(text)[0]
    if len(named) == 1:
        here = named[0]
        if re.match(r"(?:so\s+|and\s+)?(?:does|has|is|are)\b", text) and not re.search(r"\bthan\s+(?:the\b|any\b|in\b|all\b)", text):  # "Does K15 have more than 40 seats?"
            for form, right in ((_MORE, lambda c, n: c > n), (_FEWER, lambda c, n: c < n), (_AT_MOST, lambda c, n: c <= n), (_AT_LEAST, lambda c, n: c >= n)):
                found = form.search(text)
                if number := next((g for g in found.groups() if g), None) if found else None:
                    return f"{'Yes' if right(here['capacity'], int(number)) else 'No'}, {here['code']} has {here['capacity']} seats."
        if (most := re.search(r"\bis\s+[\w-]+\s+(?:really\s+)?(?:the|our|your)\s+(biggest|largest|smallest)\b(?:\s+(?:room|hall|classroom|one)\b|\W*$)", text)
                or re.search(r"\b(bigger|larger|smaller)\s+than\s+(?:the\s+|all\s+(?:the\s+)?|any\s+|every\s+)?others?\b", text)) and rooms:  # "Is K15 the largest room?"
            most = "smallest" if most[1].startswith("small") else "biggest" if most[1].startswith("big") else "largest"
            size = (min if most == "smallest" else max)(r["capacity"] for r in rooms)
            first = [r for r in rooms if r["capacity"] == size]
            return f"{'Yes' if here['capacity'] == size else 'No'}, the {most} {'one is' if len(first) == 1 else 'ones are'} {listed(first)}{'' if here['capacity'] == size else f', and {here['code']} has {here['capacity']}'}."
        seats = f"{here['code']} ({here['capacity']} seats)"
        others = [r for r in rooms if r["space_id"] != here["space_id"]]
        if (too := _TOO.search(text)) and re.search(r"\b(?:else|other|another|instead|alternatives?|which|where)\b", text):
            small = too[1] in ("small", "tiny")
            least = max(people or 0, here["capacity"] + 1) if small else people or 0
            fit = sorted((r for r in others if (r["capacity"] >= least if small else least <= r["capacity"] < here["capacity"])), key=lambda r: r["capacity"])
            if fit:
                return f"{'Larger' if small else 'Smaller'} than {seats}: {listed(fit)}."
            return f"No room is {'larger' if small else 'smaller'} than {seats}{f' and has {people} seats' if people else ''}."
        if (kind := _ANOTHER.search(text)) and re.search(r"\bthan\b", text) and re.match(r"(?:is|are)\s+there|(?:which|what|any|do\s+(?:we|you)\s+have|how\s+many|show|list)\b", text):
            small = kind[1] == "smaller"
            fit = sorted((r for r in others if (r["capacity"] < here["capacity"] if small else r["capacity"] > here["capacity"])), key=lambda r: r["capacity"])
            return f"{'Smaller' if small else 'Larger'} than {seats}: {listed(fit)}." if fit else f"No room is {'smaller' if small else 'larger'} than {seats}."
        return ""
    if len(named) in (2, 3) and re.search(r"\bseats?\b|\bpeople\b|\bstudents\b|\bcapacity\b|\bbigger\b|\blarger\b|\bsmaller\b", text):
        each = ", ".join(f"{r['code']}: {r['capacity']} seats" for r in named)
        if _TOGETHER.search(text):
            return f"Together {sum(r['capacity'] for r in named)} seats ({each})."
        if len(named) == 2 and _APART.search(text):
            small, large = sorted(named, key=lambda r: r["capacity"])
            return f"{large['code']} has {large['capacity'] - small['capacity']} seats more than {small['code']} ({each})."
    if named:
        return ""
    if _WHOLE.search(text) and _SEAT_WORDS.search(text) and rooms:
        return f"All {len(rooms)} rooms together have {sum(r['capacity'] for r in rooms)} seats."
    if place and _ROOMS_OF.search(text) and not re.search(r"\d|\b(?:booked|used|open|closed|clean|projector)\b", text):
        return f"{inside[0]} has {len(rooms)} room{'' if len(rooms) == 1 else 's'}: {listed(list(rooms))}." if rooms else ""
    if (span := _BETWEEN.search(text)) and _ASKS.search(text):
        low, high = sorted((int(span[1]), int(span[2])))
        fit = sorted((r for r in rooms if low <= r["capacity"] <= high), key=lambda r: r["capacity"])
        return f"{len(fit)} room{'' if len(fit) == 1 else 's'}{place} with {low} to {high} seats: {listed(fit)}." if fit else f"There is no room{place} with {low} to {high} seats."
    if people and re.search(rf"\b{_ROOMS}\b", text) and re.search(rf"\bwith\s+(?:about\s+|around\s+)?{people}\s+(?:seats|places|chairs)\b", text) and re.match(r"(?:is|are|do)\b", text):  # "Is there a room with 90 seats?"
        fit = sorted((r for r in rooms if r["capacity"] >= people), key=lambda r: r["capacity"])
        return f"Yes, {len(fit)} room{'' if len(fit) == 1 else 's'}{place} with at least {people} seats: {listed(fit)}." if fit else f"No, there is no room{place} with {people} seats. The largest one is {listed([max(rooms, key=lambda r: r['capacity'])])}." if rooms else ""
    if people and _CAN_TAKE.search(text):
        fit = sorted((r for r in rooms if r["capacity"] >= people), key=lambda r: r["capacity"])
        if fit:
            return f"{len(fit)} room{'' if len(fit) == 1 else 's'}{place} with at least {people} seats: {listed(fit)}."
    if (more := _MORE.search(text)) and (fewer := _FEWER.search(text)) and _ASKS.search(text):  # "more than 20 and fewer than 60 seats"
        fit = sorted((r for r in rooms if int(more[1]) < r["capacity"] < int(fewer[1])), key=lambda r: r["capacity"])
        words = f"more than {more[1]} and fewer than {fewer[1]} seats"
        return f"{len(fit)} room{'' if len(fit) == 1 else 's'}{place} with {words}: {listed(fit)}." if fit else f"There is no room{place} with {words}."
    for form, words, right in ((_MORE, "more than", lambda c, n: c > n), (_FEWER, "fewer than", lambda c, n: c < n), (_AT_MOST, "at most", lambda c, n: c <= n), (_AT_LEAST, "at least", lambda c, n: c >= n)):
        found = form.search(text)
        number = next((g for g in found.groups() if g), None) if found else None
        if number and _ASKS.search(text):
            n = int(number)
            fit = sorted((r for r in rooms if right(r["capacity"], n)), key=lambda r: r["capacity"])
            return f"{len(fit)} room{'' if len(fit) == 1 else 's'}{place} with {words} {n} seats: {listed(fit)}." if fit else f"There is no room{place} with {words} {n} seats."
    if people and _ANY.search(text) and rooms and all(r["capacity"] < people for r in rooms):
        largest = max(rooms, key=lambda r: r["capacity"])
        return f"No, there is no room{place} for {people} people. The largest one is {listed([largest])}."
    return ""
