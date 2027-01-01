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
_WEEK_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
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
    first = re.search(r"\b(first|earliest|last|latest)\s+(?:bus|train|ferry|shuttle|boat)\b", question, re.I)
    if not at and first and _WHEN.search(question) and _ARRIVES.search(question):  # "I take the first bus. When do I arrive?", when it leaves at 5:50 and at 7:35
        for s in sources:
            leaves = re.search(rf"\b(?:leaves?|departs?|goes|starts?)\b[^.;]*?\bat\s+{_A_TIME}(?:(?:,|\s+and)\s+(?:at\s+)?{_A_TIME})+", s, re.I)
            if leaves and re.search(r"\btakes?\b", s, re.I) and not any(re.search(rf"\b{day}", question, re.I) and any(re.search(rf"\b{day}", other, re.I) for other in sources) for day in _WEEK_DAYS):
                times = [60 * int(h) + int(m) for h, m in re.findall(_A_TIME, leaves[0])]
                at = [min(times) if first[1].lower() in ("first", "earliest") else max(times)]
                break
    if not at and _WHEN.search(question) and _ARRIVES.search(question):  # "We set off at 5:40 and reach the works after seven and a half hours"
        for s in sources:
            way = re.search(rf"\b(?:set\s+off|leave|leaves|depart|departs|start|starts|go|goes)\b[^.;]*?\bat\s+{_A_TIME}[^.;]*?\b(?:reach\w*|arrive\w*|get\s+there|are\s+there)\b[^.;]*?\bafter\s+(?:about\s+)?(\d{{1,2}})(\s+and\s+a\s+half)?\s+(hours?|minutes?)\b", in_digits(s), re.I)
            if way and not first:
                begins, takes = 60 * int(way[1]) + int(way[2]), _long(way[3], way[5]) + (30 if way[4] else 0)
                return [f"{_clock(begins)} and {takes // 60} hours{f' and {takes % 60} minutes' if takes % 60 else ''} are {_clock(begins + takes)}."]
    if not at or not _WHEN.search(question) or not _ARRIVES.search(question):
        return []
    there = [s for s in sources if at[0] in {60 * int(h) + int(m) for h, m in re.findall(_A_TIME, s)}]
    took = [_long(n, unit) for s in there for n, unit in re.findall(r"\b(?:takes?|needs?|trip\s+of|ride\s+of)\s+(?:about\s+)?(\d{1,3})\s+(minutes?|hours?)\b", in_digits(s), re.I)]
    return [f"{_clock(at[0])} and {took[0]} minutes are {_clock(at[0] + took[0])}."] if len(set(took)) == 1 else []


def there_before(question: str, sources: Sequence[str]) -> List[str]:
    """ "When do I have to be there if my shift begins at 13:15?", when everybody comes 10 minutes before."""
    at = _minute(question)
    if not at or not _WHEN.search(question) or re.search(r"\b(?:stop|finish\w*|end|ends|over|done|hand\s+in)\b", question, re.I) or not re.search(r"\b(?:be|come|arrive|show\s+up|get|leave|turn\s+up)\b", question, re.I) or not re.search(r"\b(?:begins?|starts?|is|leaves?|opens?)\b", question, re.I):
        return []
    early = [_long(n, unit) for s in sources for n, unit in re.findall(r"\b(?:be|come|arrive|there|ready|present|meet)\b[^.;]{0,30}?\b(\d{1,3})\s+(minutes?|hours?)\s+(?:before|early|earlier|ahead)\b", in_digits(s), re.I)]
    return [f"{early[0]} minutes before {_clock(at[0])} is {_clock(at[0] - early[0])}."] if len(set(early)) == 1 else []


def still_valid(question: str, now: str, sources: Sequence[str]) -> List[str]:
    """ "I got my certificate in January 2024. Is it still valid?", with a time of two years. `now` as in Monday, 4 January 2027, 10:00."""
    today = re.search(r"\b(?:\d{1,2}\s+)?([A-Z][a-z]+)\s+(20\d\d)\b", now)
    later = re.search(r"\b(?:still\s+)?(?:valid|good)\s+(?:in|until|on)\s+(?:\d{1,2}\s+)?([A-Z][a-z]+)\s+(20\d\d)\b", question)  # "Is it still valid in March 2027?"
    if later and later[1].lower() in _MONTHS:
        today, question = later, question[:later.start()] + "still valid?"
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
    return [f"It was valid until {name}, and now it is {today[1]} {today[2]}, so that is too late: it is not valid any more." if over and not later else f"It is valid until {name}, and {today[1]} {today[2]} is after that, so that is too late: it is not valid then." if over else f"It is valid until {name}, and now it is {today[1]} {today[2]}, so it is still valid."]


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
    people = re.search(r"\bfor\s+(\d{1,2})\s+(?:people|persons|friends|adults|visitors|guests|of\s+us)\b|\b(\d{1,2})\s+of\s+us\b|\bwe\s+are\s+(\d{1,2})\b", in_digits(question), re.I)
    many = int(next(filter(None, people.groups()))) if people else 1
    if many > 1:
        return [f"2 trips at {price:g} rupees each are {2 * price:g} rupees, and for {many} people {many} times {2 * price:g} = {many * 2 * price:g} rupees."]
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


def the_next_turn(question: str, sources: Sequence[str]) -> List[str]:
    """ "My run starts at 14:00. When can the next one start?", when one takes 35 minutes and ten minutes are needed to prepare the next one."""
    at = _minute(question)
    if not at or not re.search(r"\bwhen\b[^?]*\bnext\s+(?:one|run|group|turn|lesson|slot|person|team|[a-z]+)\b[^?]*\b(?:start|begin|go|come)", question, re.I):
        return []
    text = in_digits(" ".join(sources))
    long, between = (re.search(rf, text, re.I) for rf in (r"\b(?:takes|lasts)\s+(?:about\s+)?(\d{1,3})\s+(minutes?|hours?)\b", r"\b(\d{1,3})\s+(minutes?)\s+(?:are\s+needed\s+)?(?:to\s+(?:prepare|clean|set\s+up|tidy)|between\s+(?:two|them|the))\b"))
    if not long or not between:
        return []
    first, pause = _long(long[1], long[2]), _long(between[1], between[2])
    return [f"{_clock(at[0])} and {first} minutes are {_clock(at[0] + first)}, and {pause} minutes more are {_clock(at[0] + first + pause)}."]


_MORE_TIME = re.compile(r"\b(?:an?\s+)?(quarter|third|half)\s+(?:more\s+time|longer)\b", re.I)


def with_more_time(question: str, sources: Sequence[str]) -> List[str]:
    """ "My arm is broken. How long may I write in a two-hour exam?", when students with a broken arm get a quarter more time."""
    asks = in_digits(question.replace("-", " ")).lower()
    takes = re.search(r"\b(?:takes|lasts|is|goes\s+on\s+for)\s+(\d{1,3})\s+(hours?|minutes?)\b", asks) or re.search(r"\b(\d{1,3})\s+(hour|minute)s?\s+(?:long\s+)?(?:exam|paper|test)\b", asks)
    words = {w[:5] for w in re.findall(r"[a-z]{4,}", asks)} - {"stude", "time", "more", "exam", "exams", "get", "have", "with", "long", "much"}
    more = _MORE_TIME.search(question) or next((m for s in sources if (m := _MORE_TIME.search(s)) and words & {w[:5] for w in re.findall(r"[a-z]{4,}", s.lower())}), None)
    if not takes or not more or not re.search(r"\b(?:how\s+(?:long|much\s+time)|when|until|what\s+time)\b", asks):
        return []
    long = _long(takes[1], takes[2])
    extra = long / {"quarter": 4, "third": 3, "half": 2}[more[1].lower()]
    if extra != int(extra):
        return []
    whole, at = long + int(extra), _minute(question)
    spoken = f"{whole // 60} hours and {whole % 60} minutes" if whole % 60 else f"{whole // 60} hours"
    return [f"{long} minutes and a {more[1].lower()} more, {int(extra)} minutes, are {whole} minutes, that is {spoken}" + (f", so from {_clock(at[0])} until {_clock(at[0] + whole)}." if at else ".")]


def too_late_from(question: str, sources: Sequence[str]) -> List[str]:
    """ "My cabin is booked from 10:00. Until when do I have to be there?", when it is given away after 15 minutes."""
    at = _minute(question)
    if not at or re.search(r"\b(?:stop|finish\w*|over|done|hand\s+in|more\s+time)\b", question, re.I) or not re.search(r"\b(?:until\s+when|till\s+when|by\s+when|how\s+long|when|what\s+time|latest|at\s+what\s+time)\b", question, re.I) or not re.search(r"\b(?:booked|booking|reserved|reservation|appointment|slot|begins?|starts?|from)\b", question, re.I):
        return []
    late = [_long(n, unit) for s in sources for n, unit in re.findall(r"\b(\d{1,3})\s+(minutes?|hours?)\s+(?:late|after\s+(?:the\s+)?(?:start|beginning|booked\s+time))\b", in_digits(s), re.I)
            if re.search(r"\b(?:given|goes|lost|lose|expires?|free|cancell?ed|released?|passed|let\s+in|admitted)\b", s, re.I)]
    return [f"{_clock(at[0])} and {late[0]} minutes are {_clock(at[0] + late[0])}."] if len(set(late)) == 1 else []


_OVER = re.compile(r"\b(?:over|ends?|ending|finish\w*|done|last\s+until|go(?:es)?\s+on\s+until|get\s+out|home|until\s+when|till\s+when|how\s+late)\b", re.I)
_LASTS = re.compile(r"\b(?:lasts?|takes?|(?:fires?|bakes?|cooks?|burns?|dries|goes|works?|plays?)\s+for|duration(?:\s+(?:is|of))?|goes\s+on\s+for|runs?\s+for)\s+(?:about\s+)?(?:(\d{1,2})\s+hours?(?:\s+(?:and\s+)?(\d{1,2})\s+minutes?)?|(\d{1,3})\s+minutes?)\b", re.I)


_SO_LONG = r"(\d{1,2})(\s+and\s+a\s+half)?(?:\s+(hours?|minutes?))?(\s+and\s+a\s+half)?"


def up_and_down(question: str, passages: Sequence[str]) -> List[str]:
    """ "How long is the walk up to the hut and back down?", when it takes four hours, and back down two and a half."""
    if not re.search(r"\bhow\s+(?:long|many\s+(?:hours|minutes))\b", question, re.I) or not re.search(r"\b(?:and|there)\s+(?:[a-z]+\s+){0,2}?back\b|\bboth\s+ways\b|\breturn\s+trip\b", question, re.I):
        return []
    asked = {w for w in re.findall(r"[a-z]{4,}", question.lower())} - {"long", "back", "down", "many", "hours", "minutes", "both", "ways", "take", "takes", "does"}
    for text in passages:
        for s in re.split(r"(?<=[.!?;])\s+", in_digits(text)):
            two = re.search(rf"\btakes?\s+(?:about\s+)?{_SO_LONG}\b[^.;\d]*?\bback\b[^.;\d]*?{_SO_LONG}", s, re.I)
            if two and (two[3] or two[7]) and len(asked & set(re.findall(r"[a-z]{4,}", s.lower()))) >= min(2, len(asked)):
                unit = (two[3] or two[7]).rstrip("s").lower(), (two[7] or two[3]).rstrip("s").lower()
                up, down = (int(n) * (60 if u == "hour" else 1) + (30 if half and u == "hour" else 0) for n, half, u in ((two[1], two[2] or two[4], unit[0]), (two[5], two[6] or two[8], unit[1])))
                both = up + down
                return [f"There and back is {up} and {down} minutes, together {both} minutes" + (f", that is {both // 60} hours" + (f" and {both % 60} minutes" if both % 60 else "") if both >= 60 else "") + "."]
    return []


def at_the_end(question: str, passages: Sequence[str]) -> List[str]:
    """ "When is the concert over?", when it begins at 18:30 and lasts 2 hours and 10 minutes. `passages`: each of them about one thing."""
    if not _WHEN.search(question) and not re.search(r"\b(?:until\s+when|how\s+late)\b", question, re.I) or not _OVER.search(question) or _minute(question):
        return []
    if re.search(r"\b(?:season|semester|term|year|holidays?|vacation|exhibition|programme|registration)\b", question, re.I):  # that ends on a day, and not at a time
        return []
    passages = [re.sub(r"\ban\s+hour\s+and\s+a\s+(quarter|half)\b", lambda m: "75 minutes" if m[1].lower() == "quarter" else "90 minutes", re.sub(r"\bthree\s+quarters\s+of\s+an\s+hour\b", "45 minutes", text, flags=re.I), flags=re.I) for text in passages]
    passages = [text for text in passages if not re.search(r"\b(?:the\s+)?(?:drive|ride|journey|trip)\s+(?:is|takes|lasts)\b|\bafter\s+(?:we|you)\s+arrive\b", text, re.I)]  # the time of leaving is not the one at which it begins
    asked = {w for w in re.findall(r"[a-z]{4,}", question.lower())} - {"when", "what", "time", "does", "over", "ends", "finish", "until", "home"}
    for text in passages:
        begins = re.findall(rf"\b(?:at|begins?|starts?|from)\s+{_A_TIME}", text, re.I)
        lasts = _LASTS.findall(in_digits(text))
        parts = re.findall(r"\b(\d{1,2})\s+(?:parts|papers|rounds|halves|lessons|sessions|sets|acts)\s+of\s+(\d{1,3})\s+minutes\b(?:[^.;]*?\band\s+(?:an?|1)\s+(?:break|pause|interval)\s+of\s+(\d{1,3})\s+minutes)?", in_digits(text), re.I)
        if not lasts and len(parts) == 1:  # "four parts of 35 minutes each and a break of 15 minutes"
            lasts = [("0", str(int(parts[0][0]) * int(parts[0][1]) + int(parts[0][2] or 0)), "0")]
        named = re.findall(r"\b(?:part|paper|half|round|session)\s+of\s+(\d{1,3})\s+minutes\b", in_digits(text), re.I)
        between = re.findall(r"\b(\d{1,3})\s+minutes\s+(?:in\s+)?between\b|\b(?:break|pause|interval)\s+of\s+(\d{1,3})\s+minutes\b", in_digits(text), re.I)
        if not lasts and len(named) == 2 and len(between) < 2:  # "a written part of 40 minutes and a practical part of 75 minutes, with 20 minutes in between"
            lasts = [("0", str(sum(map(int, named)) + sum(int(a or b) for a, b in between)), "0")]
        first = re.split(r"[.\n]", text.strip())[0].lower()
        if len(lasts) == 1 and begins and not re.search(rf"\b(?:to|until|till|ends?\s+at)\s+{_A_TIME}", text, re.I) and asked & set(re.findall(r"[a-z]{4,}", first)):
            start, long = 60 * int(begins[0][0]) + int(begins[0][1]), 60 * int(lasts[0][0] or 0) + int(lasts[0][1] or 0) + int(lasts[0][2] or 0)
            return [f"{_clock(start)} and {f'{long // 60} hours and {long % 60}' if long >= 60 and long % 60 else long // 60 if long >= 60 else long} {'hours' if long >= 60 and not long % 60 else 'minutes'} are {_clock(start + long)}."]
    for text in passages:  # "Beginners have an introduction of 45 minutes on Tuesdays at 17:30", among other things in the same document
        for sentence in re.split(r"(?<=[.!?;])\s+", in_digits(text)):
            one = re.search(rf"\b([a-z]{{4,}})\s+of\s+(\d{{1,3}})\s+minutes\b(?:(?!\b(?:before|after|until|to)\b)[^.;\d])*?\bat\s+{_A_TIME}", sentence, re.I)
            if one and one[1].lower() in asked and len(re.findall(_A_TIME, sentence)) == 1:
                start = 60 * int(one[3]) + int(one[4])
                return [f"{_clock(start)} and {one[2]} minutes are {_clock(start + int(one[2]))}."]
        for sentence in re.split(r"(?<=[.!?])\s+", in_digits(text)):  # "everybody takes a course of two and a half hours; it is held every Wednesday at 13:30"
            one = re.search(rf"\b([a-z]{{4,}})\s+of\s+(\d{{1,3}})(\s+and\s+a\s+half)?\s+(hours?|minutes?)\b[^.;]*;\s*(?:it|this)\s+(?:is|begins|starts|takes\s+place)\b[^.]*?\bat\s+{_A_TIME}", sentence, re.I)
            if one and one[1].lower() in asked and len(re.findall(_A_TIME, sentence)) == 1:
                start, long = 60 * int(one[5]) + int(one[6]), _long(one[2], one[4]) + (30 if one[3] else 0)
                return [f"{_clock(start)} and {long} minutes are {_clock(start + long)}."]
    return []


def after_it_has_run(question: str, sources: Sequence[str]) -> List[str]:
    """ "When has the kiln finished firing?", when it is loaded at 16:00, fires for eleven hours and has to cool for 24 hours."""
    done = re.search(r"\b(?:finish\w*|done|over|ends?)\b", question, re.I)
    ready = re.search(r"\b(?:open\w*|ready|collect\w*|pick\w*|taken?\s+out|fetch\w*|cold|cool)\b", question, re.I)
    if not _WHEN.search(question) or not done and not ready:
        return []
    for s in map(in_digits, sources):
        run = re.search(rf"\bat\s+{_A_TIME},?\s+(?:and\s+|it\s+)?(?:\w+\s+)?(?:fires?|bakes?|burns?|runs?|cooks?|dries|washes)\s+for\s+(\d{{1,2}})\s+hours\b", s, re.I)
        if not run or any(t not in (run[1] + ":" + run[2], f"{int(run[1])}:{run[2]}") for t in re.findall(r"\b\d{1,2}:\d\d\b", question)):
            continue
        what = {w[:4] for w in re.findall(r"[a-z]{4,}", question.lower())} & {w[:4] for w in re.findall(r"[a-z]{4,}", s.lower())} - {"open", "when", "that", "cool", "what", "time"}
        if not what:
            continue
        cools = re.search(r"\b(?:cools?|rests?|dry|wait|stand)\s+(?:down\s+)?for\s+(\d{1,2})\s+hours\b", s[run.end():], re.I)
        begins, runs = 60 * int(run[1]) + int(run[2]), 60 * int(run[3])
        day = next((d for d in _WEEK_DAYS if re.search(rf"\b{d}", question, re.I)), None) or next((d for d in _WEEK_DAYS if re.search(rf"\b{d}", s[:run.start()], re.I)), None)

        def on(minute: int) -> str:
            later = minute // 1440
            name = _WEEK_DAYS[(_WEEK_DAYS.index(day) + later) % 7].title() if day else ("the next day" if later == 1 else f"{later} days later")
            return _clock(minute) + (f" on {name}" if day else f" {name}" if later else "")
        says = [f"{_clock(begins)} and {run[3]} hours are {on(begins + runs)}"]
        if ready and not done:
            if not cools:
                return []
            says.append(f"and {cools[1]} hours later it is {on(begins + runs + 60 * int(cools[1]))}")
        return [", ".join(says) + "."]
    return []


def over_at(question: str, sources: Sequence[str]) -> List[str]:
    """ "The guided tour begins at 11:00. When is it over?", when a tour takes 50 minutes."""
    begins = re.findall(rf"\b(?:begins?|starts?|from|at)\s+(?:at\s+)?{_A_TIME}", question, re.I)
    if len(begins) != 1 or len(re.findall(_A_TIME, question)) != 1 or not _WHEN.search(question) or not re.search(r"\b(?:over|ends?|finish\w*|done)\b", question, re.I):
        return []
    asked = {w[:5] for w in re.findall(r"[a-z]{4,}", question.lower())} - {"when", "begin", "start", "over", "what", "time", "finis", "does", "from"}
    found = set()
    for s in map(in_digits, sources):
        for part in re.split(r";\s*|,\s+(?:and\s+)?(?=[a-z]+\s+(?:takes?|lasts?)\b)", s):
            long = re.search(r"\b(?:takes?|lasts?)\s+(?:about\s+)?(\d{1,3})\s+(minutes?|hours?)(?!\s+(?:and|by|to|on\s+foot))\b", part, re.I)
            if long and asked & {w[:5] for w in re.findall(r"[a-z]{4,}", part.lower())}:
                found.add((_long(long[1], long[2]), f"{long[1]} {long[2].lower()}"))
    if len(found) != 1:
        return []
    minutes, said = found.pop()
    start = 60 * int(begins[0][0]) + int(begins[0][1])
    return [f"{_clock(start)} and {said} are {_clock(start + minutes)}."]


def until_tomorrow(question: str, now: str, sources: Sequence[str]) -> List[str]:
    """ "My run is tomorrow at 9. Can I still cancel it this afternoon?", when that is free until 24 hours before."""
    at, clock = _minute(re.sub(r"\bat\s+(\d{1,2})(?=\s*(?:[.,?!]|$))", r"at \1:00", question)), re.search(r"\b(\d{1,2}):(\d\d)\b", now)
    if not at or not clock or not re.search(r"\btomorrow\b", question, re.I) or not re.search(r"\b(?:cancel\w*|call\s+(?:it\s+)?off|change|move|put\s+off)\b", question, re.I) or re.search(r"\b(?:yesterday|tonight|this\s+morning|this\s+evening)\b", question, re.I):
        return []
    for s in sources:
        early = re.search(r"\b(\d{1,3})\s+hours\s+(?:before|ahead|in\s+advance|earlier)\b", in_digits(s), re.I)
        if early and re.search(r"\bcancel\w*|\bchang\w*|\bcall\w*\s+off\b", s, re.I):
            left = (24 * 60 + at[0] - 60 * int(clock[1]) - int(clock[2])) / 60
            enough = left >= int(early[1])
            return [f"From now, {clock[0]} today, until {_clock(at[0])} tomorrow are {left:.0f} hours, and that is {'not less' if enough else 'less'} than {early[1]} hours, so that is {'in time' if enough else 'too late'}."]
    return []


_ONCE = {"once": 1, "twice": 2, "one time": 1, "1 time": 1, "1 times": 1}


def with_renewals(question: str, sources: Sequence[str]) -> List[str]:
    """ "For how many days can I have it at most if I renew it?", when it is lent for 9 days and can be renewed once."""
    if not re.search(r"\b(?:renew\w*|extend\w*|prolong\w*|altogether|in\s+all|in\s+total|at\s+(?:the\s+)?most|longest|maximum)\b", question, re.I) or not re.search(r"\b(?:how\s+(?:long|many\s+(?:days|weeks))|until\s+when|longest|maximum)\b", question, re.I):
        return []
    asked = {w.rstrip("s") for w in re.findall(r"[a-z]{4,}", question.lower())}
    sentences = [in_digits(s) for s in dict.fromkeys(s.split(": ", 1)[-1] for s in sources)]
    for n, s in enumerate(sentences):
        parts = [(part, int(m[1]), m[2].lower()) for part in re.split(r"[,;]|\band\b(?!\s+can)", s) if (m := re.search(r"\b(?:for|up\s+to)\s+(?:up\s+to\s+)?(\d{1,3})\s+(day|week|month)s?\b", part, re.I))]
        if not parts or not re.search(r"\b(?:lent|borrow\w*|loan\w*|kept|keep|have)\b", s, re.I):
            continue
        named = [p for p in parts if ({w.rstrip("s") for w in re.findall(r"[a-z]{4,}", p[0].lower())} & asked) - {"lent", "day", "week", "most", "have", "keep"}]
        if len(named) != 1 and len(parts) != 1:
            continue
        _, long, unit = (named or parts)[0]
        again = next((m for other in [s, *sentences[n + 1:n + 6]] if (m := re.search(r"\b(?:renewed|extended|prolonged)\s+(?:up\s+to\s+|only\s+|at\s+most\s+)?(once|twice|\d+\s+times?)\b(?:,?\s+(?:each\s+time\s+)?(?:for|by)\s+(?:another\s+|\d+\s+more\s+)?(?:(\d{1,3})\s+)?(day|week|month)s?\b)?", other, re.I))), None)
        if again:
            times = _ONCE.get(again[1].lower()) or int(again[1].split()[0])
            if again[2] or again[3]:  # "renewed twice for 14 days each"
                each = int(again[2] or 1)
                if again[3].lower() != unit:
                    return []
                return [f"{long} {unit}s and {times} more time{'s' if times > 1 else ''} {each} {unit}{'s' if each > 1 else ''} are {long + each * times} {unit}s."]
            return [f"{long} {unit}s and {times} more time{'s' if times > 1 else ''} {long} {unit}s are {long * (times + 1)} {unit}s."]
    return []


def between_two_days(question: str, sources: Sequence[str]) -> List[str]:
    """ "How many weeks are there between handing in the title and the report?", when one is due by 22 January and the other by 16 April."""
    asks = re.search(r"\bhow\s+(?:many\s+(days|weeks)|(?:much\s+time|long))\b[^.?]*\b(?:between|from)\b", question, re.I)
    if not asks:
        return []
    asked = set(re.findall(r"[a-z]{4,}", question.lower()))
    for s in sources:
        days = [(int(d), _MONTHS.index(m.lower())) for d, m in re.findall(rf"\b(\d{{1,2}})\s+({'|'.join(_MONTHS)})\b", s, re.I)]
        if len(set(days)) != 2 or len(asked & set(re.findall(r"[a-z]{4,}", s.lower()))) < 2:
            continue
        length = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
        (one, first), (two, second) = days[0], days[-1]
        apart = (sum(length[:second]) + two - sum(length[:first]) - one) % 365
        weeks = f", which is {apart // 7} weeks" + (f" and {apart % 7} days" if apart % 7 else "") if apart >= 7 else ""
        return [f"From {one} {_MONTHS[first].title()} to {two} {_MONTHS[second].title()} are {apart} days{weeks}."]
    return []


def worked_times(question: str, now: str, sources: Sequence[str]) -> List[str]:
    """All of it, for a question in English."""
    return until_tomorrow(question, now, sources) or after_it_has_run(question, sources) or over_at(question, sources) or with_more_time(question, sources) or the_next_turn(question, sources) or arrival(question, sources) or there_before(question, sources) or too_late_from(question, sources) or still_valid(question, now, sources) or there_and_back(question, sources) or time_for_each(question, sources) or with_renewals(question, sources) or between_two_days(question, sources)
