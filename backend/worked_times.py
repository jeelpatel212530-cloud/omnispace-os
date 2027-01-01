"""
Times, dates and trips that a question asks for and that no document writes down: a small model gets them wrong, or its right answer could not be checked.
Each of these gives a sentence for the model, or nothing when it is not sure.
"""

from __future__ import annotations

import re
from typing import List, Sequence

from backend.price_list import price_list
from backend.quantities import clocks, digits, half_hours, in_digits, years_on

_MONTHS = "january february march april may june july august september october november december".split()
_A_TIME = r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])"
_ARRIVES = re.compile(r"\b(?:arriv\w+|reach\w*|get\s+(?:to|there)|be\s+(?:there|at\s+the|in\s+the|back)|(?:am|are|is)\s+(?:i|we|it|he|she|they|the\s+\w+)\s+(?:there|at\s+the|in\s+the|back))\b", re.I)
_WHEN = re.compile(r"\b(?:when|what\s+time|at\s+what\s+time|how\s+early|by\s+when)\b", re.I)


def _minute(question: str) -> List[int]:
    """The one time of the day in a question, as a minute of the day. Nothing when there are none or two."""
    text = half_hours(in_digits(question))
    found = [60 * ((c.hour % 12) + 12 * (c.half == "pm")) + c.minute for c in clocks(text) if c.half in ("am", "pm")] or [60 * int(h) + int(m) for h, m in re.findall(_A_TIME, text)]
    return found if len(set(found)) == 1 else []


def _clock(minute: int) -> str:
    minute %= 24 * 60
    return f"{minute // 60:02d}:{minute % 60:02d}"


def _long(number: str, unit: str) -> int:
    return int(number) * (60 if unit.lower().startswith("h") else 1)


def arrival(question: str, sources: Sequence[str]) -> List[str]:
    """ "When am I there if I take the bus at 12:40?", when it takes 25 minutes."""
    at = _minute(question)
    if not at or not _WHEN.search(question) or not _ARRIVES.search(question):
        return []
    there = [s for s in sources if at[0] in {60 * int(h) + int(m) for h, m in re.findall(_A_TIME, s)}]
    took = [_long(n, unit) for s in there for n, unit in re.findall(r"\b(?:takes?|needs?|trip\s+of|ride\s+of)\s+(?:about\s+)?(\d{1,3})\s+(minutes?|hours?)\b", in_digits(s), re.I)]
    return [f"{_clock(at[0])} and {took[0]} minutes are {_clock(at[0] + took[0])}."] if len(set(took)) == 1 else []


def there_before(question: str, sources: Sequence[str]) -> List[str]:
    """ "When do I have to be there if my shift begins at 13:15?", when everybody comes 10 minutes before."""
    at = _minute(question)
    if not at or not _WHEN.search(question) or not re.search(r"\b(?:be|come|arrive|show\s+up|get|leave|turn\s+up)\b", question, re.I) or not re.search(r"\b(?:begins?|starts?|is|leaves?|opens?)\b", question, re.I):
        return []
    early = [_long(n, unit) for s in sources for n, unit in re.findall(r"\b(?:be|come|arrive|there|ready|present|meet)\b[^.;]{0,30}?\b(\d{1,3})\s+(minutes?|hours?)\s+(?:before|early|earlier|ahead)\b", in_digits(s), re.I)]
    return [f"{early[0]} minutes before {_clock(at[0])} is {_clock(at[0] - early[0])}."] if len(set(early)) == 1 else []


def still_valid(question: str, now: str, sources: Sequence[str]) -> List[str]:
    """ "I got my certificate in January 2024. Is it still valid?", with a time of two years. `now` as in Monday, 4 January 2027, 10:00."""
    today = re.search(r"\b(?:\d{1,2}\s+)?([A-Z][a-z]+)\s+(20\d\d)\b", now)
    if not today or today[1].lower() not in _MONTHS or not re.search(r"\b(?:still|valid|expired?|run\s+out|renew\w*|good)\b", question, re.I):
        return []
    until = next((m for s in years_on(question, sources) for m in [re.search(r"is\s+(?:\d{1,2}\s+)?(?:([A-Z][a-z]+)\s+)?(20\d\d)\.$", s)] if m), None)
    if not until:
        return []
    ends, this = (int(until[2]), _MONTHS.index(until[1].lower()) if until[1] else -1), (int(today[2]), _MONTHS.index(today[1].lower()))
    if ends[0] == this[0] and (ends[1] < 0 or ends[1] == this[1]):  # in this very month or year: it depends on the day
        return []
    over = ends < this
    name = f"{until[1] + ' ' if until[1] else ''}{until[2]}"
    return [f"It was valid until {name}, and now it is {today[1]} {today[2]}, so that is too late: it is not valid any more." if over else f"It is valid until {name}, and now it is {today[1]} {today[2]}, so it is still valid."]


def there_and_back(question: str, sources: Sequence[str]) -> List[str]:
    """ "What does my sister pay for the bus there and back?", when each trip costs 30 rupees."""
    if not re.search(r"\b(?:there\s+and\s+back|both\s+ways|round\s+trip|return\s+(?:trip|journey|ticket)|(?:go|going)\s+and\s+(?:come|coming)\s+back)\b", question, re.I):
        return []
    if re.search(r"\b(?:i'?m|i\s+am|as|we\s+are)\s+(?:an?\s+)?(?:\w+\s+)?students?\b", question, re.I) and any(re.search(r"\bstudents?\b[^.;]*\bfree\b", s, re.I) for s in sources):
        return []
    each = {p.rupees for s in sources if re.search(r"\b(?:each|per|a|every|one)\s+(?:trip|ride|way|journey)\b|\bone-way\b", s, re.I) and not re.search(r"\b(?:return|both\s+ways|there\s+and\s+back|round)\b", s, re.I) for p in price_list([s])} | {
        float(n) for s in sources for n in re.findall(r"\b(\d+)\s+rupees\s+(?:for\s+|per\s+|an?\s+)?(?:each\s+|every\s+|one\s+)?(?:trip|ride|way|journey)\b", digits(s), re.I)}
    if len(each) != 1:
        return []
    price = each.pop()
    return [f"2 trips at {price:g} rupees each are {2 * price:g} rupees."]


def time_for_each(question: str, sources: Sequence[str]) -> List[str]:
    """ "How much time is there for each task?", when there are 50 minutes and three tasks."""
    asks = re.search(r"\b(?:how\s+(?:much\s+time|long|many\s+minutes))\b[^.?]*?\b(?:each|per|one|a\s+single|every)\s+([a-z]{3,}?)s?\b", question, re.I)
    if not asks:
        return []
    for s in sources:
        text = in_digits(s)
        whole, parts = re.search(r"\b(\d{1,3})\s+(minutes|hours?)\b", text, re.I), re.search(rf"\b(\d{{1,3}})\s+{re.escape(asks[1])}s\b", text, re.I)
        if whole and parts and int(parts[1]) > 1:
            minutes = _long(whole[1], whole[2])
            return [f"{minutes} minutes for {parts[1]} {asks[1].lower()}s are {'' if minutes % int(parts[1]) == 0 else 'about '}{round(minutes / int(parts[1]), 1):g} minutes each."]
    return []


def too_late_from(question: str, sources: Sequence[str]) -> List[str]:
    """ "My cabin is booked from 10:00. Until when do I have to be there?", when it is given away after 15 minutes."""
    at = _minute(question)
    if not at or not re.search(r"\b(?:until\s+when|till\s+when|by\s+when|how\s+long|when|what\s+time|latest|at\s+what\s+time)\b", question, re.I) or not re.search(r"\b(?:booked|booking|reserved|reservation|appointment|slot|begins?|starts?|from)\b", question, re.I):
        return []
    late = [_long(n, unit) for s in sources for n, unit in re.findall(r"\b(\d{1,3})\s+(minutes?|hours?)\s+(?:late|after\s+(?:the\s+)?(?:start|beginning|booked\s+time))\b", in_digits(s), re.I)
            if re.search(r"\b(?:given|goes|lost|lose|expires?|free|cancell?ed|released?|passed|let\s+in|admitted)\b", s, re.I)]
    return [f"{_clock(at[0])} and {late[0]} minutes are {_clock(at[0] + late[0])}."] if len(set(late)) == 1 else []


_OVER = re.compile(r"\b(?:over|ends?|ending|finish\w*|done|last\s+until|go(?:es)?\s+on\s+until|get\s+out|home|until\s+when|till\s+when|how\s+late)\b", re.I)
_LASTS = re.compile(r"\b(?:lasts?|takes?|duration(?:\s+(?:is|of))?|goes\s+on\s+for|runs?\s+for)\s+(?:about\s+)?(?:(\d{1,2})\s+hours?(?:\s+(?:and\s+)?(\d{1,2})\s+minutes?)?|(\d{1,3})\s+minutes?)\b", re.I)


def at_the_end(question: str, passages: Sequence[str]) -> List[str]:
    """ "When is the concert over?", when it begins at 18:30 and lasts 2 hours and 10 minutes. `passages`: each of them about one thing."""
    if not _WHEN.search(question) and not re.search(r"\b(?:until\s+when|how\s+late)\b", question, re.I) or not _OVER.search(question) or _minute(question):
        return []
    asked = {w for w in re.findall(r"[a-z]{4,}", question.lower())} - {"when", "what", "time", "does", "over", "ends", "finish", "until", "home"}
    for text in passages:
        begins = re.findall(rf"\b(?:at|begins?|starts?|from)\s+{_A_TIME}", text, re.I)
        lasts = _LASTS.findall(in_digits(text))
        first = re.split(r"[.\n]", text.strip())[0].lower()
        if len(lasts) == 1 and begins and not re.search(rf"\b(?:to|until|till|ends?\s+at)\s+{_A_TIME}", text, re.I) and asked & set(re.findall(r"[a-z]{4,}", first)):
            start, long = 60 * int(begins[0][0]) + int(begins[0][1]), 60 * int(lasts[0][0] or 0) + int(lasts[0][1] or 0) + int(lasts[0][2] or 0)
            return [f"{_clock(start)} and {f'{long // 60} hours and {long % 60}' if long >= 60 and long % 60 else long // 60 if long >= 60 else long} {'hours' if long >= 60 and not long % 60 else 'minutes'} are {_clock(start + long)}."]
    return []


def worked_times(question: str, now: str, sources: Sequence[str]) -> List[str]:
    """All of it, for a question in English."""
    return arrival(question, sources) or there_before(question, sources) or too_late_from(question, sources) or still_valid(question, now, sources) or there_and_back(question, sources) or time_for_each(question, sources)
