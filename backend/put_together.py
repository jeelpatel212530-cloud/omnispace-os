"""
What a question asks for and what two sentences of one document give only together: the camp and the sleeping bag that is rented for it, the days and the
scratch in the lens, one ride with the card for thirty, and whether something falls into the weeks before the exams. A small model answers with one of them.
Each of these gives a sentence for the model, or nothing when it is not sure.
"""

from __future__ import annotations

import re
from typing import List, Sequence

from backend.knowledge import words
from backend.quantities import _minutes, clocks, digits, half_hours, in_digits

_IN_ALL = re.compile(r"\b(?:in\s+all|all\s+in\s+all|altogether|in\s+total|total|all\s+together|everything)\b", re.I)
_SENTENCES = re.compile(r"(?<=[.!?])\s+")
_DAYS = {"day": 1, "week": 7, "month": 30}


def _stems(text: str) -> "set[str]":
    return {w[:6] for w in words(text) if len(w) > 2}


def _a_price(sentence: str) -> List[int]:
    """The one price of a sentence; nothing when it has none or several."""
    found = [int(n) for n in re.findall(r"(?<![\d.,])(\d{1,7})\s*rupees\b", digits(sentence))]
    return found if len(found) == 1 else []


def with_what_is_rented(question: str, passages: Sequence[str]) -> List[str]:
    """ "I need to rent a sleeping bag for the camp. What do I pay in all?", when the camp costs 2,900 rupees and a bag is rented for 130."""
    if not _IN_ALL.search(question) or re.search(r"\b\d+\b|\bwe\b|\bus\b", in_digits(question)) or not re.search(r"\b(?:rent|hire|borrow|lease|buy|need)\w*\b", question, re.I):
        return []
    asks = _stems(question)
    for text in passages:
        said = _SENTENCES.split(text)
        name = _stems(said[0])
        if not name or not name & asks:
            continue
        rented = [s for s in said if re.search(r"\b(?:rent|hire|buy|lent|rented)\b[^.;]*\bfor\s+\d", digits(s), re.I) and _a_price(s) and len((_stems(s) - name) & asks - {"rent", "hire", "need", "buy"}) >= 1]
        whole = [s for s in said if re.match(r"(?:it|the\s+\w+|(?:taking\s+part|participation))\s+costs?\s+\d", digits(s), re.I) and _a_price(s) and not re.search(r"\brupees\s+(?:an?|per|each|every|for\s+each)\b", s, re.I) and s not in rented]
        if len(rented) == len(whole) == 1:
            one, other = _a_price(whole[0])[0], _a_price(rented[0])[0]
            return [f"{one} rupees and {other} rupees are {one + other} rupees."]
    return []


def days_and_a_fee(question: str, passages: Sequence[str]) -> List[str]:
    """ "I have a scratch in the lens and had it for 4 days. What do I pay altogether?", when a day costs 75 rupees and a scratched lens 640."""
    had = re.findall(r"\b(\d{1,3})\s+(day|week|month|night|hour)s?\b", in_digits(question), re.I)
    if not _IN_ALL.search(question) or len(had) != 1 or re.search(r"\blate\b", question, re.I):
        return []
    n, unit, asks = int(had[0][0]), had[0][1].lower(), _stems(question)
    for text in passages:
        said = _SENTENCES.split(text)
        by_time = [int(p) for s in said if not re.search(r"\b(?:late|delay\w*|overdue)\b", s, re.I) for p in re.findall(rf"(\d+)\s*rupees\s+(?:an?|per|each|every)\s+{unit}\b", digits(s), re.I)]
        fees = [s for s in said if _a_price(s) and re.search(r"\b(?:scratch\w*|broken|break\w*|damage\w*|lost|loss|lose|dirty|stain\w*|torn|crack\w*|repair\w*|replac\w*|clean\w*)\b", s, re.I)
                and not re.search(rf"\brupees\s+(?:an?|per|each|every)\s+{unit}\b|\bdeposit\b", s, re.I) and len(_stems(s) & asks) >= 2]
        if len(by_time) == len(fees) == 1:
            one, fee = by_time[0], _a_price(fees[0])[0]
            return [f"{n} {unit}s at {one} rupees each are {n * one} rupees, and with the {fee} rupees together {n * one + fee} rupees."]
    return []


def one_with_the_card(question: str, passages: Sequence[str]) -> List[str]:
    """ "How much cheaper is a ride with the card than a single one?", when a ride costs 15 rupees and a card for 30 rides 360."""
    asked = re.search(r"\b(?:an?|one|each|every|per)\s+(?:single\s+)?([a-z]{3,}?)s?\b(?=[^?]*\b(?:card|pass|pack\w*|booklet|flask|thermos|jug|ticket\s+for)\b)", question, re.I)
    less = bool(re.search(r"\b(?:cheaper|less|save|saves|saved)\b", question, re.I))
    whole = re.search(r"\b(?:save|cheaper|less)\b[^?]*\b(?:card|pass|pack|booklet)\b[^?]*?\b(\d{1,3})\s+([a-z]{3,}?)s\b", in_digits(question), re.I)  # "How much do I save with the card for ten meals?"
    if not whole and (not asked or re.search(r"\b\d+\s+[a-z]{3,}s\b", in_digits(question)) or not less and not re.search(r"\b(?:costs?|pay|price|how\s+much)\b", question, re.I)):
        return []
    called = (whole[2] if whole else asked[1]).lower()  # type: ignore[index]
    thing = re.escape(called[:-2] if called.endswith("ie") else called.removesuffix("y")) + ("(?:y|ie)" if called.endswith(("y", "ie")) else "")
    for text in passages:
        plain = digits(in_digits(text))
        single = re.search(rf"\b(?:an?|one|single|each|1|the(?:\s+[a-z]+'s)?)\s+(?:single\s+|full\s+|whole\s+|normal\s+)?{thing}\s+(?:costs?|is)\s+(\d+)\s*rupees", plain, re.I) or re.search(rf"(?<!\d)(\d+)\s*rupees\s+(?:an?|per|each|1)\s+{thing}\b", plain, re.I)
        many = re.search(rf"\b(?:for|with|of)\s+(\d{{1,3}})\s+(?:full\s+|whole\s+|single\s+|normal\s+)?{thing}(?:e?s)?\b(?:[^.;]{{0,20}}?\b(?:costs?|is|for))?\s+(\d+)\s*rupees", plain, re.I)
        if single and many and int(many[1]) > 1 and int(many[2]) < int(many[1]) * int(single[1]):
            each, apart = round(int(many[2]) / int(many[1]), 2), int(many[1]) * int(single[1])
            if whole:
                return [f"{many[1]} times {single[1]} rupees is {apart} rupees, and the card costs {many[2]} rupees: that saves {apart - int(many[2])} rupees."] if whole[1] == many[1] else []
            if not less:
                return [f"{many[2]} rupees for {many[1]} are {each:g} rupees."]
            return [f"{many[2]} rupees for {many[1]} are {each:g} rupees for one {called}, and that is less than {single[1]} rupees by {round(int(single[1]) - each, 2):g} rupees."]
    return []


def taken_along(question: str, passages: Sequence[str]) -> List[str]:
    """ "What do I pay for one ride with my bicycle?", when a ride costs 15 rupees and bicycles are taken along for 10."""
    asked = re.search(r"\b(?:an?|one|the|each|every|single)\s+(?:single\s+)?([a-z]{3,})\s+(?:together\s+)?with\s+(?:my|a|an|one|our|the)\s+(?:(?:own|big|small|little|large|old|new)\s+)?([a-z]{3,}?)s?\b(?!\s+(?:card|pass|discount|ticket))", question, re.I)
    if not asked or not re.search(r"\b(?:costs?|pay|price|how\s+much|charged?|owe)\b", question, re.I) or re.search(r"\b\d+\b|\bwe\b|\bextra\b|\bmore\b", in_digits(question).replace("1 ", " "), re.I):
        return []
    thing, along = re.escape(asked[1].lower()), re.escape(asked[2].lower())
    for text in passages:
        plain = digits(text)
        base = re.findall(rf"\b(?:an?|one|each|every|the)\s+(?:single\s+)?{thing}\s+costs?\s+(\d+)\s*rupees", plain, re.I)
        extra = re.findall(rf"\b{along}s?\s+(?:is|are|can\s+be|may\s+be|go|goes|comes?|travels?)?\s*(?:taken|brought|carried|taken\s+along|along|extra|allowed|transported)?\s*(?:along|with\s+you|too|in)?\s*(?:for|costs?|at)\s+(\d+)\s*rupees", plain, re.I)
        if len(set(base)) == len(set(extra)) == 1:
            return [f"{base[0]} rupees and {extra[0]} rupees are {int(base[0]) + int(extra[0])} rupees."]
    return []


def in_the_time_before(question: str, passages: Sequence[str]) -> List[str]:
    """ "The exams begin in ten days. Is there still help?", when there is none in the two weeks before the exams."""
    for until in re.finditer(r"\b([a-z]{4,})\b[^.?!]{0,30}?\b(?:in|only)\s+(\d{1,2})\s+(day|week|month)s?\b(?!\s+ago)", in_digits(question), re.I):
        left = int(until[2]) * _DAYS[until[3].lower()]
        for text in passages:
            for s in _SENTENCES.split(text):
                rule = re.search(r"\b(?:in|during|within)\s+the\s+(?:last\s+|final\s+)?(?:(\d{1,2})\s+)?(day|week|month)s?\s+before\b([^.;]*)", in_digits(s), re.I)
                if not rule or not re.search(r"\b(?:no|not|never|nobody|closed|without|cannot)\b|n't\b", s, re.I) or until[1].lower()[:5] not in rule[3].lower():
                    continue
                most = int(rule[1] or 1) * _DAYS[rule[2].lower()]
                before = f"{rule[1] or 1} {rule[2].lower()}{'s' if int(rule[1] or 1) > 1 else ''}"
                if left <= most:
                    return [f"{until[2]} {until[3].lower()}s before is within the {before} before, so it is not possible then."]
                return [f"{until[2]} {until[3].lower()}s before is earlier than the {before} before."]
    return []


_WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_A_DAY = "(" + "|".join(_WEEK) + ")s?"
_HOURS = re.compile(r"\b(?:from|between)\s+(\d{1,2}):(\d\d)\s+(?:to|until|till|and)\s+(\d{1,2}):(\d\d)(?![\d:])", re.I)
IS_IT_THEN = re.compile(r"^\W*(?:(?:is|are)\b[^?]*\b(?:open|there|staffed|available)\b|(?:can|could|may)\s+(?:i|we)\b[^?]*\b(?:pick\s+(?:it\s+|them\s+)?up|collect|fetch|return|bring|come|go|visit|get|hand|swim|see)\b)", re.I)


def _on_days(text: str) -> "set[str]":
    """Monday to Friday are five days."""
    found = {d.lower() for d in re.findall(rf"\b{_A_DAY}\b", text, re.I)}
    for first, last in re.findall(rf"\b{_A_DAY}\s*(?:to|until|till|through|-|–)\s*{_A_DAY}\b", text, re.I):
        a, b = _WEEK.index(first.lower()), _WEEK.index(last.lower())
        found |= {_WEEK[(a + n) % 7] for n in range((b - a) % 7 + 1)}
    if re.search(r"\b(?:weekdays|working\s+days)\b", text, re.I):
        found |= set(_WEEK[:5])
    return found | set(_WEEK) if re.search(r"\b(?:daily|every\s+day)\b", text, re.I) else found


_UNTIL_ON = re.compile(r"\bfrom\s+(\d{1,2}:\d\d)\s+to\s+(\d{1,2}:\d\d)\s+on\s+([a-z]+(?:\s+to\s+[a-z]+)?)\s*(?:,\s*|\s+and\s+|,\s*and\s+|\s+but\s+)(?:only\s+)?until\s+(\d{1,2}:\d\d)\s+on\s+([a-z]+days?)\b", re.I)
_THEN_UNTIL = re.compile(r"\bfrom\s+(\d{1,2}:\d\d)\s+to\s+(\d{1,2}:\d\d)\s*(?:,\s*(?:and\s+|but\s+)?|\s+and\s+|\s+but\s+)on\s+([a-z]+days?)\s+(?:only\s+)?until\s+(\d{1,2}:\d\d)", re.I)
_CLOSES_AT = re.compile(r"([^.;]*?)\b(?:closes|is\s+(?:closed|locked|shut)|shuts)\s+at\s+(\d{1,2}:\d\d),\s*(?:but\s+|and\s+)?on\s+([a-z]+days?(?:\s+(?:and|to)\s+[a-z]+days?)?)\s+(?:only\s+|already\s+)?at\s+(\d{1,2}:\d\d)", re.I)
_ONLY_FROM = re.compile(r"\b(?:every\s+day|daily)\s+from\s+(\d{1,2}:\d\d)\s+to\s+(\d{1,2}:\d\d),\s*(?:but\s+|and\s+)?on\s+([a-z]+days?)\s+(?:only\s+)?from\s+(\d{1,2}:\d\d)(?!\s+(?:to|until|till))", re.I)
_CLOSES_EARLIER = re.compile(r"\bopens\s+at\s+(\d{1,2}:\d\d)\s+and\s+closes\s+at\s+(\d{1,2}:\d\d),\s*(?:but\s+|and\s+)?on\s+([a-z]+days?)\s+(?:already\s+|only\s+)?at\s+(\d{1,2}:\d\d)", re.I)


def _minutes_of(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def fits_before_closing(question: str, passages: Sequence[str]) -> List[str]:
    """ "I want the studio for two hours on Friday from 17:00. Does that work?", when it is open until 18:15."""
    asks = half_hours(in_digits(question))
    long = re.search(r"\bfor\s+(\d{1,2})\s+(hours?|minutes?)\b", asks, re.I)
    asked = [c for c in clocks(asks) if c.half or re.search(rf"(?<!\d){c.hour:02d}:{c.minute:02d}(?!\d)", asks)]
    if not long or len(asked) != 1 or not re.search(r"\b(?:work|possible|ok|okay|all\s+right|fine|can|could|may|enough)\b", question, re.I) or re.search(r"\b(?:costs?|pay|price|how\s+much)\b", question, re.I):
        return []
    begins, span = _minutes(asked[0]), int(long[1]) * (60 if long[2].lower().startswith("h") else 1)
    stems = _stems(re.sub(rf"\b{_A_DAY}\b", " ", question, flags=re.I))
    theirs = [text for text in passages if _HOURS.search(text) and stems & _stems(re.split(r"[.\n]", text)[0])]
    if len(theirs) != 1:
        return []
    days, hours = _on_days(question), [(found, _on_days(part)) for s in _SENTENCES.split(theirs[0]) for part in re.split(r"[,;]\s*(?:and\s+)?(?=on\b)|\s+and\s+(?=on\b)", s) for found in _HOURS.findall(part)]
    hours = [(h, on) for h, on in hours if not on or not days or days <= on]
    if len(hours) != 1:
        return []
    opens, closes = int(hours[0][0][0]) * 60 + int(hours[0][0][1]), int(hours[0][0][2]) * 60 + int(hours[0][0][3])
    if closes <= opens or not opens <= begins < closes:
        return []
    ends = begins + span
    said = f"{begins // 60:02d}:{begins % 60:02d} and {long[1]} {long[2].lower()} are {ends // 60:02d}:{ends % 60:02d}, and it closes at {closes // 60:02d}:{closes % 60:02d}"
    return [said + (", so that is too late." if ends > closes else ", so that is still in time.")]


def _in_one_of_two(question: str, passages: Sequence[str]) -> List[str]:
    """ "Is the store open at 1 pm?", when it is staffed on weekdays, 8:50 to 12:30 and 14:00 to 17:20."""
    asks = half_hours(in_digits(question))
    asked, days = [c for c in clocks(asks) if c.half or re.search(rf"(?<!\d){c.hour:02d}:{c.minute:02d}(?!\d)", asks)], _on_days(question)
    if len(asked) != 1 or len(days) > 1 or not re.search(r"\b(?:open|staffed|there|buy|get|go|come|collect|bring|fetch|pick)\b", question, re.I) or not re.search(r"\b(?:is|are|can|could|may)\b", question, re.I):
        return []
    found = []
    for text in passages:
        for s in _SENTENCES.split(text):
            two = re.search(r"\b(\d{1,2}:\d\d)\s+(?:to|until|till)\s+(\d{1,2}:\d\d)\s+and\s+(?:again\s+)?(?:from\s+)?(\d{1,2}:\d\d)\s+(?:to|until|till)\s+(\d{1,2}:\d\d)", s, re.I)
            if two and _stems(question) & _stems(s + " " + re.split(r"[.\n]", text)[0]) - {"open", "can", "the"}:
                found.append((two, _on_days(s)))
    if len(found) != 1 or days and found[0][1] and not days <= found[0][1]:
        return []
    at, (first, until, again, closes) = _minutes(asked[0]), (_minutes_of(found[0][0][k]) for k in (1, 2, 3, 4))
    then = f"{at // 60:02d}:{at % 60:02d}"
    for a, b in ((first, until), (again, closes)):
        if a <= at < b:
            return [f"{then} is still between {a // 60:02d}:{a % 60:02d} and {b // 60:02d}:{b % 60:02d}."]
    return [f"{then} is between {until // 60:02d}:{until % 60:02d} and {again // 60:02d}:{again % 60:02d}, when it is closed, so that is not possible then."] if until <= at < again else [f"{then} is {'before ' + found[0][0][1] if at < first else 'after ' + found[0][0][4]}, so that is too {'early' if at < first else 'late'}."]


def within_the_hours(question: str, passages: Sequence[str]) -> List[str]:
    """ "Is the library open on Saturday at 2 pm?", when it is open on weekdays until 19:15 and on Saturdays from 9:30 to 13:45."""
    passages = [re.sub(r"\b((?:mon|tues|wednes|thurs|fri|satur|sun)days?),?\s+(\d{1,2}:\d\d)\s+to\s+(\d{1,2}:\d\d)", r"\1 from \2 to \3", text, flags=re.I) for text in passages]  # "from Tuesday to Friday, 10:30 to 18:15"
    if any(re.search(rf"\b{day}s?\s+only\s+in\s+the\s+(?:morning|afternoon)", text, re.I) for day in _on_days(question) for text in passages):
        return []
    if fits := fits_before_closing(question, passages) or _in_one_of_two(question, passages):
        return fits
    asked, days = [c for c in clocks(half_hours(in_digits(question))) if c.half or re.search(rf"(?<!\d){c.hour:02d}:{c.minute:02d}(?!\d)", half_hours(in_digits(question)))], _on_days(question)
    if len(asked) != 1 or len(days) > 1 or not IS_IT_THEN.search(re.split(r"(?<=[.!])\s+", question.strip())[-1]) or re.search(r"\b(?:today|tomorrow|tonight|holidays?)\b", question, re.I):
        return []
    at, asks = _minutes(asked[0]), _stems(re.sub(rf"\b{_A_DAY}\b", " ", question, flags=re.I)) - {"open", "mornin", "aftern", "evenin", "half", "past", "pick", "return", "quarte", "to", "at", "can", "come", *(w[:6] for w in ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "collect", "fetch", "bring", "back"))}
    if closes := [m for text in passages for m in _CLOSES_AT.finditer(text) if not re.search(r"\bopen", m[1], re.I)]:  # "the gate closes at 22:30, on Fridays and Saturdays at 23:30"
        shut = closes[0]
        if len(closes) != 1 or not days or not re.search(r"\b(?:still|back|open|closed|locked|get\s+in|come|return)\b", question, re.I) or not _stems(question) & _stems(shut[1]):
            return []
        last = _minutes_of(shut[4] if days <= _on_days(shut[3]) else shut[2])
        then, end, late = _minutes(asked[0]), f"{last // 60:02d}:{last % 60:02d}", _minutes(asked[0]) >= last
        return [f"{then // 60:02d}:{then % 60:02d} on {next(iter(days)).title()} is {'after' if late else 'before'} {end}, when it closes{', so that is too late' if late else ', so it is still open then'}."]
    passages = [_UNTIL_ON.sub(r"from \1 to \2 on \3, and on \5 from \1 to \4", text) for text in passages]  # "from 8:30 to 21:00 on weekdays and until 16:00 on Saturdays"
    passages = [_THEN_UNTIL.sub(r"from \1 to \2, and on \3 from \1 to \4", text) for text in passages]  # "from 8:10 to 20:30, on Fridays until 17:00"
    passages = [_ONLY_FROM.sub(r"every day from \1 to \2, and on \3 from \4 to \2", text) for text in passages]  # "every day from 7:45 to 22:30, on Sundays from 11:00"
    passages = [_CLOSES_EARLIER.sub(r"from \1 to \2, and on \3 from \1 to \4", text) for text in passages]  # "opens at 9:40 and closes at 17:20, on Wednesdays already at 13:00"
    theirs = [(len(asks & _stems(text)), text) for text in passages if _HOURS.search(text)]
    best = max((n for n, _ in theirs), default=0)
    if not best or sum(n == best for n, _ in theirs) != 1:
        return []
    lines = _SENTENCES.split(next(text for n, text in theirs if n == best))
    if any(_HOURS.search(s) and re.search(r"\b(?:emergenc\w*|closed|breaks?|except|only\s+(?:for|with))\b", s, re.I) for s in lines):  # hours with a condition
        return []
    parts = [(found, _on_days(part)) for s in lines for part in re.split(r"[,;]\s*(?:and\s+)?(?=on\b)|\s+and\s+(?=on\b)", s) for found in _HOURS.findall(part)]
    hours = [h for h, on in parts if days <= on] if days else [h for h, _ in parts]
    if len(hours) == 2 and days:  # every day, and another time on this one
        hours = [h for h, on in parts if on == days] or hours
    if len(hours) != 1 or days and len(parts) > 1 and not all(on for _, on in parts) and not (len(parts) == 2 and not parts[0][1] and parts[0][0][:2] == parts[1][0][:2]):
        return []
    opens, closes = int(hours[0][0]) * 60 + int(hours[0][1]), int(hours[0][2]) * 60 + int(hours[0][3])
    if closes <= opens:  # past midnight: backend/quantities.py knows more about that
        return []
    then, first, last = (f"{t // 60:02d}:{t % 60:02d}" for t in (at, opens, closes))
    on = f" on {next(iter(days)).title()}" if days else ""
    if opens <= at < closes:
        return [f"{then}{on} is still between {first} and {last}."]
    return [f"{then}{on} is {'before' if at < opens else 'after'} {first if at < opens else last}, so that is too {'early' if at < opens else 'late'}."]


_NTH = {"second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twentieth": 20}


def cheaper_from_then_on(question: str, passages: Sequence[str]) -> List[str]:
    """ "What do 7 posters cost?", when one costs 240 rupees and from the fifth on 180."""
    asked = re.search(r"\b(\d{1,3})\s+(?:\w+\s+)?([a-z]{3,}?)s\b", in_digits(question), re.I)
    if not asked or not re.search(r"\b(?:costs?|pay|price|how\s+much|charged?|owe)\b", question, re.I):
        return []
    n, thing = int(asked[1]), re.escape(asked[2].lower())
    for text in passages:
        for s in _SENTENCES.split(digits(text)):
            tier = re.search(rf"\b{thing}s?\b[^.;]*?\b(\d+)\s*rupees\b[^.;]*?\bfrom\s+the\s+(?:(\d{{1,2}})(?:st|nd|rd|th)|({'|'.join(_NTH)}))\s+(?:\w+\s+)?(?:on|onwards?)\b[^.;\d]{{0,30}}(\d+)\s*rupees", s, re.I)
            if tier:
                k, full, less = int(tier[2] or _NTH[tier[3].lower()]), int(tier[1]), int(tier[4])
                if n < k:
                    return [f"{n} times {full} rupees is {n * full} rupees."]
                return [f"{k - 1} at {full} rupees are {(k - 1) * full} rupees, the other {n - k + 1} at {less} rupees are {(n - k + 1) * less} rupees, together {(k - 1) * full + (n - k + 1) * less} rupees."]
    return []


def each_of_a_group(question: str, passages: Sequence[str]) -> List[str]:
    """ "What does a ticket cost for each of us if 25 visitors come?", when groups of 20 and more get a fifth off."""
    text = in_digits(question)
    many = re.search(r"\b(\d{1,3})\s+(?:\w+\s+)?(?:visitors|people|guests|adults|students|persons|tourists|parents|friends|of\s+us)\b|\bwe\s+are\s+(\d{1,3})\b|\bgroup\s+of\s+(\d{1,3})\b", text, re.I)
    if not many or not re.search(r"\b(?:costs?|pay|price|how\s+much|charged?|owe)\b", question, re.I):
        return []
    n, each = int(next(g for g in many.groups() if g)), re.search(r"\b(?:each|apiece|per\s+(?:person|head)|a\s+head|everyone|every\s+one)\b", question, re.I)
    for passage in passages:
        said = digits(in_digits(passage))
        less = re.search(r"\bgroups?\s+(?:of\s+|from\s+|over\s+)?(?:at\s+least\s+)?(\d{1,3})\b[^.;]{0,40}?\b(?:get|gets|have|has|pay|pays|receive)\b[^.;]{0,12}?(?:(\d{1,2})\s*(?:percent|%)|(?:an?|one|1)\s+(half|third|quarter|fifth|tenth))\s+(?:off|less|discount|cheaper)", said, re.I)
        prices = re.findall(r"\b(?:an?|one|1)\s+(?:ticket|visit|entry|tour|place|seat|person|visitor)\s+costs?\s+(\d+)\s*rupees", said, re.I)
        theirs = re.search(r"\brupees\b[^.;\d]{0,30}?\b(?:for\s+)?students?\b[^.;,\d]{0,20}?(\d+)\s*rupees", said, re.I)
        if not less or len(set(prices)) != 1:
            continue
        study = bool(re.search(r"\bstudents\b", many[0], re.I))
        full = int(theirs[1]) if theirs and study else int(prices[0])
        if n < int(less[1]):
            return [f"{n} times {full} rupees is {n * full} rupees."] if not each else [f"{n} is less than {less[1]}, so each pays {full} rupees."]
        part = int(less[2]) / 100 if less[2] else {"half": 1 / 2, "third": 1 / 3, "quarter": 1 / 4, "fifth": 1 / 5, "tenth": 1 / 10}[less[3].lower()]
        one = round(full * (1 - part), 2)
        off = f"{less[2]} percent" if less[2] else f"a {less[3].lower()}"
        return [f"{full} rupees with {off} off are {one:g} rupees for each."] if each else [f"{full} rupees with {off} off are {one:g} rupees, and {n} times {one:g} rupees is {round(n * one, 2):g} rupees."]
    return []


def put_together(question: str, passages: Sequence[str]) -> List[str]:
    """What is paid in all, for a question in English."""
    return each_of_a_group(question, passages) or cheaper_from_then_on(question, passages) or with_what_is_rented(question, passages) or days_and_a_fee(question, passages) or one_with_the_card(question, passages) or taken_along(question, passages)


_CLOSES = re.compile(r"\b(?:clos(?:e|es|ed|ing)|shuts?|ends?|until\s+(?:when|what\s+time)|how\s+long\b[^?]*\bopen)\b", re.I)
_OPENS = re.compile(r"\b(?:open(?:s|ed|ing)?|starts?|begins?|from\s+(?:when|what\s+time))\b", re.I)


def right_end(answer: str, question: str, sentence: str) -> str:
    """ "On Saturday it closes at 9:30", when it is open from 9:30 to 13:45: the answer has the other end of the same hours."""
    closes, opens = bool(_CLOSES.search(question)), bool(_OPENS.search(question))
    said = re.findall(r"(?<![\d:])\d{1,2}:\d\d(?![\d:])", answer)
    if closes == opens or len(said) != 1 or len(clocks(answer)) > 1:
        return answer
    hours = [(a, b) for a, b in re.findall(r"(?<![\d:])(\d{1,2}:\d\d)\s*(?:to|until|till|-|–)\s*(\d{1,2}:\d\d)(?![\d:])", sentence)]
    wrong = [b for a, b in hours if a == said[0]] if closes else [a for a, b in hours if b == said[0]]
    right = any(said[0] == (b if closes else a) for a, b in hours)
    return answer.replace(said[0], wrong[0]) if len(wrong) == 1 and not right else answer
