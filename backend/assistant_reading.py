"""
Reading a typed or spoken sentence: when, for how many people, and whether it asks for a change at all.

Nothing here knows an institution. Rooms and buildings are matched in backend/assistant.py.
All functions take the sentence in lower case, as `plain()` returns it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import List, Optional, Sequence, Tuple

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
}
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
PARTS_OF_DAY = {"morning": (8, 12), "afternoon": (12, 17), "evening": (17, 21), "night": (18, 22)}

PEOPLE = r"(?:people|persons?|students?|seats?|seater|attendees?|participants?|guests?|kids|children|learners|pax|ppl|visitors?)"
_SMALL = "|".join(w for w, n in NUMBER_WORDS.items() if n <= 12)
_COUNT = rf"\d{{1,4}}|{'|'.join(NUMBER_WORDS)}"
# 3, 3 pm, 3:30, 3.30 pm, three o'clock
_CLOCK = rf"(?<![\w.:/-])(\d{{1,2}}|{_SMALL})(?:[:.]([0-5]\d))?(?:\s*(am|pm))?(?:\s*o\s?'?\s?clock)?(?![\w:/%])(?!\.\d)(?!-\d)(?!\s*{PEOPLE}\b)"
_CLOCK_RANGE = re.compile(
    _CLOCK.replace(r"(?!-\d)", "").replace(rf"(?!\s*{PEOPLE}\b)", "") + r"\s*(to|till|until|and|-|–|—)\s*" + _CLOCK.replace(r"(?<![\w.:/-])", "")
)
_RANGE_START = re.compile(r"\b(?:from|between|at)\s*$")
_ONE_CLOCK = re.compile(_CLOCK)
_CLOCK_BEFORE = re.compile(r"\b(at|by|around|from|after|since|before|until|till|starting)\s*$")
_UNIT = r"(hours?|hrs?|minutes?|mins?)"
_LENGTH = rf"(half\s+an|an|a|\d+(?:\.\d+)?|{_SMALL}|fifteen|twenty|thirty|forty|sixty|ninety)(\s+and\s+a\s+half)?\s*{_UNIT}"
_DURATION = re.compile(rf"\bfor\s+(?:the\s+)?(?:next\s+|about\s+)?{_LENGTH}\b(?:\s*(?:and\s+)?(\d+)\s*(?:minutes?|mins?)\b)?")
_SO_LONG = re.compile(rf"(?:(?<=\d)|(?<=[ap]m)|(?<=noon)|(?<=clock))(?:\s*[,;?.]\s*|\s+)(?:(?:it|we)\s+(?:takes?|lasts?|need)\s+|lasting\s+)?{_LENGTH}\b(?:\s*(?:and\s+)?(\d+)\s*(?:minutes?|mins?)\b)?(?!\s+(?:ago|before|earlier|later|after|from|until|till))")  # "at 2 pm, two hours"
_IN_A_WHILE = re.compile(rf"\bin\s+(?:about\s+)?{_LENGTH}\b(?:\s+time\b)?")
_LEADING = r"(?:\b(?:on|for|by)\s+)?(?:\bthe\s+)?"
_DAY_PATTERNS = (
    ("iso", re.compile(_LEADING + r"\b(\d{4})-(\d{1,2})-(\d{1,2})(?:t(?=\d))?\b")),
    ("day_month", re.compile(_LEADING + rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({'|'.join(MONTHS)})[a-z]*\.?(?:,?\s+(\d{{4}}))?\b")),
    ("month_day", re.compile(_LEADING + rf"\b({'|'.join(MONTHS)})[a-z]*\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\b(?!\s*(?::|am\b|pm\b|to\b))")),
    ("slashed", re.compile(_LEADING + r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?\b")),
    ("ordinal", re.compile(_LEADING + r"\b(\d{1,2})(?:st|nd|rd|th)\b(?!\s*(?:floor|block|year|sem|std|standard|class))")),
    ("after_tomorrow", re.compile(r"\b(?:the\s+)?day\s+after\s+tomorrow\b")),
    ("tomorrow", re.compile(r"\b(?:tomorrow|tomorow|tommorow|tommorrow|tmrw|tmr)(?:'s)?\b")),
    ("before_yesterday", re.compile(r"\b(?:the\s+)?day\s+before\s+yesterday\b")),
    ("yesterday", re.compile(r"\byesterday(?:'s)?\b")),
    ("today", re.compile(r"\btoday(?:'s)?\b|\bthis\s+(?=morning|afternoon|evening)|\bto(?=night\b)")),
    ("weekday", re.compile(rf"\b(?:on\s+)?(next\s+|this\s+|coming\s+|last\s+|past\s+)?({'|'.join(WEEKDAYS)})\b,?")),
)
_WEEKDAY = _DAY_PATTERNS[-1][1]
_WEEK = re.compile(r"\b(?:in\s+|all\s+(?:of\s+)?|the\s+whole\s+(?:of\s+)?)?(this|next|coming|last|past|previous)\s+week\b|\b(?:all|the\s+(?:whole|entire|rest\s+of\s+the))\s+(week)\b(?!\s+(?:before|after|of)\b)")
_PART_OF_DAY = re.compile(r"(?<!\bgood )\b(?:in\s+the\s+|at\s+)?(morning|afternoon|evening|night)\b")
_NOW = re.compile(r"\b(?:right\s+now|just\s+now|now|currently|at\s+the\s+moment|at\s+present|this\s+(?:moment|minute))\b")


@dataclass
class When:
    """A time somebody named, in campus time. `end` is None when no end was named."""

    start: datetime
    end: Optional[datetime] = None
    whole_day: bool = False  # only a day was named, no time
    now: bool = False
    notes: List[str] = field(default_factory=list)  # what had to be guessed, in words


def plain(text: str) -> str:
    """Lower case, straight quotes, single spaces, and am/pm without dots."""
    s = re.sub(r"[’‘ʼ`′]", "'", str(text or "")).strip().lower()
    s = re.sub(r"\b([ap])\s?\.?\s?m\b\.?(?!\w)", r"\1m", s)
    s = re.sub(r"\b(?:pls|plz|plss)\b\.?", "please", s)
    s = re.sub(r"(?<!\S)w/\s?(?=[a-z\d])", "with ", s)  # "a canteen w/ 2 floors"
    s = re.sub(r"\b(can|could|will|would|do|are|if)\s+u\b", r"\1 you", s)
    return re.sub(r"[ \t]+", " ", s)


def _number(word: str) -> int:
    return int(word) if word.isdigit() else NUMBER_WORDS[word]


def _length(m: re.Match) -> timedelta:
    amount, and_a_half, unit = m.group(1), m.group(2), m.group(3)
    if amount.startswith("half"):
        n = 0.5
    elif amount in ("a", "an"):
        n = 1.0
    else:
        n = float(amount) if amount[0].isdigit() else float(NUMBER_WORDS[amount])
    n += 0.5 if and_a_half else 0
    return timedelta(minutes=round(n * 60 if unit.startswith("h") else n))


def _every_day_like(word: str) -> str:
    return rf"\b(?:on\s+|at\s+|during\s+)?(?:(?:every|each)\s+(?:{word})|(?:the\s+)?(?:{word})s)\b"


def days_of_every_week(text: str) -> List[int]:
    """The weekdays that are meant in general: 'on Sundays', 'every Friday', 'at weekends'. Not 'on Sunday', which is one day."""
    found = {n for n, day in enumerate(WEEKDAYS) if re.search(_every_day_like(day), text)}
    if re.search(r"\bweek\s?-?ends?\b", text) and not re.search(r"\b(?:this|next|last)\s+week\s?-?end\b", text):
        found |= {5, 6}
    if re.search(_every_day_like(r"week\s?-?day|working\s+day"), text):
        found |= set(range(5))
    return sorted(found)


def one_of_them(text: str, days: Sequence[int]) -> str:
    """The sentence as if it were about the first of these days, so that a time in it can be read."""
    for word in (*WEEKDAYS, r"week\s?-?day", r"working\s+day"):
        text = re.sub(_every_day_like(word), " ", text)
    return f"{re.sub(r'(?:on |at )?(?:the )?week ?-?ends?', ' ', text)} on {WEEKDAYS[days[0]]}"


def every(days: Sequence[int]) -> str:
    if list(days) == list(range(7)):
        return "every day"
    if list(days) == list(range(5)):
        return "weekdays"
    names = [f"{WEEKDAYS[d].capitalize()}s" for d in days]
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def _read_day(text: str, today: date) -> Tuple[Optional[date], str]:
    for kind, pattern in _DAY_PATTERNS:
        m = pattern.search(text)
        if not m:
            continue
        rest = f"{text[:m.start()]} {text[m.end():]}"
        if kind in ("after_tomorrow", "tomorrow", "before_yesterday", "yesterday", "today"):
            return today + timedelta(days={"after_tomorrow": 2, "tomorrow": 1, "before_yesterday": -2, "yesterday": -1, "today": 0}[kind]), rest
        if kind == "weekday":
            ahead = (WEEKDAYS.index(m.group(2)) - today.weekday()) % 7
            if (m.group(1) or "").startswith("next"):
                ahead = ahead or 7
            elif (m.group(1) or "").startswith(("last", "past")):
                ahead -= 7
            return today + timedelta(days=ahead), rest
        rest = _WEEKDAY.sub(" ", rest, count=1)  # 'friday, 27 december'
        if kind == "ordinal":
            year, month, day = 0, today.month, int(m.group(1))
            if day < today.day:
                year, month = (today.year + 1, 1) if month == 12 else (today.year, month + 1)
        elif kind == "iso":
            year, month, day = (int(g) for g in m.groups())
        elif kind == "month_day":
            month, day, year = MONTHS.index(m.group(1)) + 1, int(m.group(2)), int(m.group(3) or 0)
        else:  # the day comes first
            month = MONTHS.index(m.group(2)) + 1 if kind == "day_month" else int(m.group(2))
            day, year = int(m.group(1)), int(m.group(3) or 0)
        try:
            found = date(year + 2000 if 0 < year < 100 else year or today.year, month, day)
            if not year and found < today - timedelta(days=60):  # 5 january, said in december
                found = found.replace(year=today.year + 1)
        except ValueError:
            raise ValueError(f"There is no such day: {m.group(0).strip()}.") from None
        return found, rest
    return None, text


def _clock_words(text: str) -> str:
    """'half past 3' and 'noon' as clock times."""
    def shift(m: re.Match) -> str:
        hour = _number(m.group(2))
        minutes = {"half past": 30, "quarter past": 15, "quarter to": 45}[re.sub(r"\s+", " ", m.group(1))]
        if minutes == 45:
            hour = 12 if hour == 1 else hour - 1
        return f"{hour}:{minutes}"

    text = re.sub(rf"\b(?:a\s+)?(half\s+past|quarter\s+past|quarter\s+to)\s+(\d{{1,2}}|{_SMALL})\b", shift, text)
    text = re.sub(r"\b([01]\d|2[0-3])([0-5]\d)\s*(?:hours|hrs|h)\b", r"\1:\2", text)
    text = re.sub(r"\b(from|at|to|until|till|between|and|-|–)(\s*)(\d|1\d|2[0-3])\s?h(?:([0-5]\d))?\b", lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}:{m.group(4) or '00'}", text)  # "at 9h30"
    text = re.sub(r"(?<![\w:.])(\d|1\d|2[0-3])\s?h([0-5]\d)?(?=\s*(?:-|–|to|till|until)\s*\d)", lambda m: f"{m.group(1)}:{m.group(2) or '00'}", text)
    # "an hour and a half" and "one and a half hours" are the same
    text = re.sub(rf"\b(an|one|\d+|{_SMALL})\s+(hours?|hrs?)\s+and\s+(?:a\s+half|half\s+an\s+hour|30\s+min\w*|thirty\s+min\w*)\b", r"\1 and a half \2", text)
    text = re.sub(r"\b(?:three\s+quarters|3/4)\s+of\s+an\s+hour\b", "45 minutes", text)
    text = re.sub(r"\b(?:a\s+)?quarter\s+of\s+an\s+hour\b", "15 minutes", text)
    text = re.sub(r"(?<![\w:.])(?<!from )(?<!at )(?<!to )(?<!until )(?<!till )(?<!between )(?<!and )(\d)\s?h\s?([0-5]\d)\b(?:\s?min\w*)?", r"\1 hours \2 minutes", text)
    text = re.sub(r"(?<![\w:.])(?<!from )(?<!at )(?<!to )(?<!until )(?<!till )(?<!between )(?<!and )([1-9](?:\.\d+)?)\s?h\b(?!\s?(?:\d|to\b|till\b|until\b|-|–))", r"\1 hours", text)
    # twelve at night is not noon
    text = re.sub(r"\b(?:12|twelve)\s+at\s+night\b", "midnight", text)
    if re.search(r"\b(?:tonight|night)\b", text):
        text = re.sub(r"\b(at|to|till|until|-)\s*(?:12|twelve)(?:[:.]00)?\b(?!\s*(?:[:.]\d|am\b|pm\b|noon))", r"\1 midnight", text)
    text = re.sub(r"\b(?:12\s+)?(?:noon|midday)\b", "12:00 pm", text)
    return re.sub(r"\b(?:12\s+)?midnight\b", "11:59 pm", text)


def _hour_of_day(hour: int, half: Optional[str]) -> int:
    if half == "pm" and hour < 12:
        return hour + 12
    return 0 if half == "am" and hour == 12 else hour


def read_time(text: str, now: datetime, day: Optional[date] = None) -> Tuple[Optional[When], str]:
    """
    The time named in a sentence, and the sentence without it. `now` is campus time; `day` is the day
    to use when the sentence names none (from an earlier message).
    """
    if re.search(r"\b(?:for\s+)?the\s+rest\s+of\s+(?:the\s+day|today)\b", text) and now.hour < 22:  # "Which rooms are empty for the rest of the day?"
        end = now.replace(hour=18 if now.hour < 17 else 22, minute=0, second=0, microsecond=0)
        return When(now, end, notes=[f"I took the rest of the day as until {end:%H:%M}."]), re.sub(r"\b(?:for\s+)?the\s+rest\s+of\s+(?:the\s+day|today)\b", " ", text)
    named_day, rest = _read_day(_clock_words(text), now.date())
    week = _WEEK.search(rest)
    if week:
        rest = f"{rest[:week.start()]} {rest[week.end():]}"
        this_monday = now.date() - timedelta(days=now.weekday())
        weeks = -1 if week.group(1) in ("last", "past", "previous") else 1
        this = week.group(1) in ("this", None)
        if named_day and not this:
            named_day = this_monday + timedelta(days=weeks * 7 + named_day.weekday())
        elif not named_day:
            first = now.date() if this else this_monday + timedelta(days=weeks * 7)
            midnight = datetime.combine(first, time(), now.tzinfo)
            return When(midnight, midnight + timedelta(days=7 - first.weekday()), whole_day=True), rest
    part_match = _PART_OF_DAY.search(rest)
    part = part_match.group(1) if part_match else None
    if part_match:
        rest = f"{rest[:part_match.start()]} {rest[part_match.end():]}"
    if part == "night" and named_day is None:
        part = None if "tonight" not in text else part
    notes: List[str] = []
    on = named_day or day or now.date()

    def at(hour: int, minute: str | None) -> datetime:
        return datetime.combine(on, time(hour, int(minute or 0)), now.tzinfo)

    def guess(hour: int, minute: str | None) -> int:
        """The hour of the day for a clock time without am or pm. Colleges work by day."""
        if hour > 12 or hour == 0:
            return hour
        if part:
            return _hour_of_day(hour, "am" if part == "morning" else "pm")
        found = hour + 12 if hour < 7 else hour
        if found <= 10 and on == now.date() and at(found, minute) < now <= at(found + 12, minute):
            found += 12  # at 5 in the afternoon, 'at 8' is this evening
        if found != hour:
            notes.append(f"I read {hour}{':' + minute if minute else ''} as {found:02d}:{minute or '00'}.")
        return found

    length: Optional[timedelta] = None
    m = _DURATION.search(rest) or _SO_LONG.search(rest)
    if m:
        length = _length(m) + timedelta(minutes=int(m.group(4) or 0))
        rest = f"{rest[:m.start()]} {rest[m.end():]}"

    for m in _CLOCK_RANGE.finditer(rest):
        first, first_min, first_half, word, last, last_min, last_half = m.groups()
        h1, h2 = _number(first), _number(last)
        lead = _RANGE_START.search(rest[:m.start()])
        if h1 > 24 or h2 > 24 or (word == "and" and not (lead and "between" in lead.group(0))):
            continue
        if last_half and not first_half:
            start_hour = _hour_of_day(h1, last_half)
            if start_hour * 60 + int(first_min or 0) >= _hour_of_day(h2, last_half) * 60 + int(last_min or 0):
                start_hour = _hour_of_day(h1, "am")
        else:
            start_hour = _hour_of_day(h1, first_half) if first_half else guess(h1, first_min)
        start = at(start_hour % 24, first_min)
        if last_half or h2 > 12 or h2 == 0:
            end = at(_hour_of_day(h2, last_half) % 24, last_min)
            if end <= start and (h2 == 24 or (first_half or last_half, last_half) == ("pm", "am")):
                end += timedelta(days=1)
        else:
            end = at(h2 % 24, last_min)
            if end <= start:
                end += timedelta(hours=12)
        begin = lead.start() if lead else m.start()
        return When(start, end, notes=notes), f"{rest[:begin]} {rest[m.end():]}"

    m = _IN_A_WHILE.search(rest)
    if m:
        start = (now + _length(m)).replace(second=0, microsecond=0)
        return When(start, start + length if length else None), f"{rest[:m.start()]} {rest[m.end():]}"

    for m in _ONE_CLOCK.finditer(rest):
        hour, minute, half = _number(m.group(1)), m.group(2), m.group(3)
        lead = _CLOCK_BEFORE.search(rest[:m.start()])
        clearly = half or "clock" in m.group(0) or (minute and ":" in m.group(0))
        if hour > 24 or not (lead or clearly):
            continue
        found = at((_hour_of_day(hour, half) if half else guess(hour, minute)) % 24, minute)
        rest = f"{rest[:lead.start() if lead else m.start()]} {rest[m.end():]}"
        if lead and lead.group(1) in ("until", "till", "before", "by") and on == now.date():
            return When(now, found, now=True, notes=notes), _NOW.sub(" ", re.sub(r"\bfrom\s+(?=now\b)", "", rest))
        return When(found, found + length if length else None, notes=notes), rest

    if part:
        first_hour, last_hour = PARTS_OF_DAY[part]
        start, end = at(first_hour, None), at(last_hour, None)
        if start < now < end:
            start = now
        return When(start, end, notes=[f"I took the {part} as {start:%H:%M} to {end:%H:%M}."]), rest
    if named_day and not (length or _NOW.search(rest)):
        midnight = at(0, None)
        return When(midnight, midnight + timedelta(days=1), whole_day=True), rest
    m = _NOW.search(rest)
    if m or length:
        rest = _NOW.sub(" ", rest)
        return When(now, now + length if length else None, now=True), rest
    if day:
        midnight = at(0, None)
        return When(midnight, midnight + timedelta(days=1), whole_day=True), rest
    return None, rest


def without_what_is_said_again(before: str, said: str, now: datetime) -> str:
    """
    A question without the time that a shorter one after it gives anew. "And on Friday?" keeps the hour of the question before, and
    "What about at 3 pm?" keeps its day.
    """
    when, _ = read_time(said, now)
    day, rest = _read_day(_clock_words(before), now.date())
    if when is None or when.now or _WEEK.search(before) or _WEEK.search(said):
        return read_time(before, now)[1]
    if _read_day(_clock_words(said), now.date())[0] is None:  # only an hour
        return read_time(before, now)[1] + (f" on {day.isoformat()}" if day else "")
    return _NOW.sub(" ", rest) if when.whole_day else read_time(before, now)[1]


_PEOPLE_COUNT = re.compile(rf"(?:\b(?:for|with|of)\s+)?(?:\b(?:at\s+least|about|around|up\s+to|more\s+than|minimum(?:\s+of)?)\s+)?\b(?:\d{{1,4}}\s*(?:to|-)\s*)?({_COUNT})\s*\+?\s*-?\s*{PEOPLE}\b")
_FOR_COUNT = re.compile(r"\b(?:for|capacity(?:\s+of)?|seats?|at\s+least|(?:class|group|team|party|course|batch)\s+of(?!\s+20\d\d))\s+(\d{1,4})\b(?!\s*(?::|\.\d|am\b|pm\b|o'?\s?clock|hours?|hrs?|min))")


# "We are 199. Which room do we fit in?" and "there are 60 of us", but not "we are 10 minutes late"
_WE_ARE = re.compile(rf"\b(?:we(?:\s+are|'re|\s+will\s+be)|there(?:\s+are|'re|\s+will\s+be))\s+(?:only\s+|about\s+|around\s+|just\s+)?({_COUNT})(?:\s+of\s+us\b|\s*(?=[.,;!?]|$|and\b|but\b|in\s+(?:all|total)\b))|\b({_COUNT})\s+of\s+us\b"
                     # "about 120 will sing"
                     rf"|(?:,|\band)\s+(?:about\s+|around\s+|up\s+to\s+)?({_COUNT})\s+(?:will|are\s+going\s+to)\s+(?:be\s+)?[a-z]+(?:\s+there)?\b(?!\s+\d)")


_AND_ME = re.compile(rf"\b(?:with|(?:me|myself|i)\s+and|and)\s+(?:my\s+)?({_COUNT})\s+(?:\w+\s+)?(?:friends?|others?|colleagues?|classmates?|more\s+people)\b")


def read_people(text: str) -> Tuple[Optional[int], str]:
    """For how many people, and the sentence without that."""
    if others := _AND_ME.search(text):  # "with 6 friends", "me and 6 others": one more than that
        return _number(others[1]) + 1, f"{text[:others.start()]} {text[others.end():]}"
    m = _PEOPLE_COUNT.search(text) or _FOR_COUNT.search(text) or _WE_ARE.search(text)
    if not m:
        return None, text
    return _number(next(g for g in m.groups() if g)), f"{text[:m.start()]} {text[m.end():]}"


# ----------------------------------------------------------------------
# Room codes as they are spoken and typed
# ----------------------------------------------------------------------
_DIGIT_WORDS = {
    "zero": "0", "oh": "0", "o": "0", "one": "1", "won": "1", "two": "2", "to": "2", "too": "2", "three": "3",
    "four": "4", "for": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}
_ONES = "|".join(w for w, n in NUMBER_WORDS.items() if n < 10)
_TEENS = {
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_TENS = "|".join(w for w, n in NUMBER_WORDS.items() if 20 <= n < 100)
_HUNDREDS = re.compile(rf"\b({_ONES})\s+hundred(?:(?:\s+and)?\s+(?:({'|'.join(_TEENS)})|({_TENS})(?:[\s-]+({_ONES}))?|({_ONES})))?\b")
_THREE_DIGITS = re.compile(r"\b({0})\s+({0})\s+({0})\b".format("|".join(_DIGIT_WORDS)))


def spoken_codes(text: str) -> str:
    """Room codes as speech recognition writes them: 's.h. 203' -> 'sh 203', 's h two oh one' -> 'sh 201', 'two hundred four' -> '204'."""
    s = re.sub(r"\b([a-z])\s*\.\s*([a-z])\s*\.?(?=\s|\d|-|$)", r"\1\2", text)
    s = re.sub(r"\bno\.\s*(\d)", r"no \1", s)
    for spelled, code in (("(?:l|el|ell)\\s+h", "lh"), ("(?:s|es)\\s+h", "sh"), ("w\\s+h", "wh"), ("c\\s+r", "cr"), ("l\\s+a\\s+b", "lab")):
        s = re.sub(rf"\b{spelled}\b", code, s)

    def hundreds(m: re.Match) -> str:
        rest = _TEENS[m.group(2)] if m.group(2) else NUMBER_WORDS.get(m.group(3), 0) + NUMBER_WORDS.get(m.group(4) or m.group(5), 0)
        return str(NUMBER_WORDS[m.group(1)] * 100 + rest)

    s = _HUNDREDS.sub(hundreds, s)
    s = _THREE_DIGITS.sub(lambda m: "".join(_DIGIT_WORDS[w] for w in m.groups()), s)
    return re.sub(r"\b(lh|sh|lab|wet|srv|wh|cr|ap|room|hall|to|for|at|number|no)\s+([1-9])\s+(\d)\s+(\d)\b", r"\1 \2\3\4", s)


def rooms_like_times(text: str, codes: Sequence[str]) -> str:
    """'is 3-17 free' -> 'is 317 free', where 3-17 is a room of this campus. 'Book A101 9-17' and 'from 9-17' stay times."""
    for code in codes:
        for m in reversed(list(re.finditer(rf"(?<![\w.:-])(?:(?P<room>room|no\.?|number|hall|lab|in|release|book|reserve)\s+)?(?P<code>{re.escape(code)})(?![\w:]|-\d|\s*(?:am|pm|h|hrs?|hours?|o'?clock)\b)", text))):
            before, first, second = text[:m.start()], *(int(re.sub(r"\D", "", n)) for n in code.split("-"))
            hours = first < 24 and second <= 24 and not re.search(r"-0", code)
            if hours and not m["room"] and (re.search(r"\b(?:from|between|open|today|tomorrow|day|hours|at)\s+$", before) or re.search(r"\b[a-z]{1,4}-?\d{2,4}\b", before)):
                continue
            text = text[:m.start("code")] + code.replace("-", "") + text[m.end("code"):]
    return text


_WITH_UNIT = re.compile(
    r"\b\d{1,2}:\d{2}\b|\b\d{1,4}\s*(?:minutes?|mins?|hours?|hrs?|seconds?|secs?|seats?|people|persons?|students?|capacity|am|pm|%|percent"
    r"|degrees?|kwh|kw|metres?|meters?|ft|feet|floors?)\b"
)
_NOT_A_CODE = frozenset("fits fit seats seat holds hold takes size age year page part week day nr test team bus bed bike lane line row door gate step unit to in at for room hall lab no num of and or the on by are is am was were be we us you they there of about around only just used need pay paid cost costs took take have has had got get with plus over under than till until after before from since per each every my your last next these those some all more less rs inr usd eur".split()) | frozenset(MONTHS)


def counts(spoken: str) -> List[Tuple[int, int]]:
    """Where a number counts something, as in 'for 40 students', from and to. Not in 'does room 40 seat'."""
    return [m.span() for m in _WITH_UNIT.finditer(spoken) if not re.search(r"\b(?:room|hall|lab|no|number|in|does|can|is)\s+$", spoken[:m.start()])]


def room_numbers(spoken: str) -> List[str]:
    """Numbers of two to four digits that could be room numbers."""
    return [n for n in re.findall(r"\d+", _WITH_UNIT.sub(" ", spoken)) if 2 <= len(n) <= 4]


def code_like(spoken: str) -> List[str]:
    """Words that look like a room code, whether or not there is such a room: 'zz-999', 'a1011'."""
    found = re.finditer(r"\b([a-z]{1,5})(-?)(\d{1,4}[a-z]?)\b|\b([a-z]{1,4})[-\s]+(\d{2,4})\b", _WITH_UNIT.sub(" ", spoken))
    return list(dict.fromkeys(
        f"{m.group(1) or m.group(4)}-{m.group(3) or m.group(5)}" for m in found if m.group(1) or m.group(4) not in _NOT_A_CODE
    ))


THIS_ROOM = re.compile(r"\b(?:this\s+room|this\s+space|selected\s+room|current\s+room|the\s+room|here)\b")


# ----------------------------------------------------------------------
# What a sentence is: an instruction, a question, a remark, a "do not"
# ----------------------------------------------------------------------
NEGATION = re.compile(
    r"\b(?:do\s+not|don'?t|did\s+not|didn'?t|will\s+not|won'?t|would\s+not|wouldn'?t|should\s+not|shouldn'?t|could\s+not|couldn'?t"
    r"|must\s+not|mustn'?t|cannot|can'?t|never\s*mind|never|stop|cancel|abort|undo|forget|scratch|disregard|hold\s+(?:on|off)|belay"
    r"|skip(?:\s+that)?|avoid|wait|nope|nah)\b"
    r"|\bnot\b(?!\s+(?:working|functioning|responding|turning|booting|cooling|heating|connecting|displaying|showing|available|occupied|empty|free)\b)"
    r"|\bno\b(?!\s*-?\s*shows?\b|\.?\s*\d)"
)
SECOND_THOUGHT = re.compile(r"\b(?:actually|i\s+mean|i\s+meant|sorry|oops|instead|rather|make\s+that|change\s+that|correction)\b")
_YES = (r"yes|yeah|yep|yup|ya|ok|okay|sure|correct|right|confirm(?:ed)?|save|do\s+(?:it|that)|go\s+ahead|please\s+do|that'?s\s+(?:right|correct|it)|haan?|ji|theek(?:\s+hai)?"
        r"|absolutely|definitely|of\s+course")
# All of the sentence has to say yes. Whoever adds something ("ok wait", "yes, only if it rains", "yes later") wants something else.
CLEAR_YES = re.compile(rf"^\s*(?:{_YES})(?:[\s,.!]+(?:{_YES}|please|thanks|thank\s+you|now|sir|madam|ma'?am|(?:cancel|release|save|free)\s+(?:it|that|them)))*[\s,.!]*$")
ONLY_STOP = re.compile(
    r"^\s*(?:please\s+)?(?:(?:cancel|abort|stop|undo|forget|scratch|disregard)(?:\s+(?:that|it|this))?|never\s*mind|hold\s+(?:on|off)"
    r"|belay(?:\s+that)?|skip(?:\s+that)?|wait|nope|nah|no|not|don'?t|do\s+not)[.!?,\s]*$"
)
CONDITION = re.compile(
    r"\b(?:if|unless|whenever|in\s+case|provided|as\s+soon\s+as)\b|^\s*(?:when|once|after)\b"
    r"|\b(?:when|once|after)\s+(?:the\s+|my\s+|their\s+)?(?:class|lecture|exam|meeting|session|everyone|everybody|nobody|people|students|they|it|he|she|i|we|room)\b"
)
QUESTION = re.compile(
    r"^(?:is|are|was|were|am|does|do|did|has|have|had|can|could|would|will|shall|should|may|might|what|which|when|where|why|who|whose|how|any)\b(?!'|\s*not\b)|\?\s*$"
)
_POLITE = re.compile(
    r"^(?:(?:please|pls|plz|kindly|hey|hi|hello|ok|okay|now|then|just|also|and|so|well|um|uh|go\s+ahead\s+and|let'?s|let\s+us|help\s+me"
    r"|(?:i|we)(?:'d|\s+would)?\s+(?:want|need|like)\s+(?:you\s+)?to|i'?m|i\s+am|the\s+app\s+should)\b[\s,.:!-]*)+"
)

_WORKS = r"(?:work|function|respond|turn|switch|start|cool|heat|boot|connect|display|show|open|close|lock|flush|charge|power)(?:s|es|ing|d|ed)?"
FAULT = re.compile(
    r"\b(?:no|without|lost)\s+(?:power|electricity|current|lights?|water|signal|sound|audio|network|internet|wi-?fi|cooling|heating|air\s?con\w*|ac)\b"
    rf"|\b(?:(?<!do )not|(?:is|does|has|did|are|wo|ca|was)n'?t|cannot|never|(?<!please )(?<!just )(?<=\w )(?:don'?t|do\s+not))\s+(?:\w+\s+){{0,2}}?{_WORKS}\b"
    r"|\b(?:send|call|get|need)\s+(?:an?\s+|the\s+|some\s+)?(?:technician|electrician|plumber|cleaners?|handyman)\b"  # "Please send a technician to B20"
    r"|\b(?:heating|heaters?|lights?|lamps?|power|electricity|ac|a/c|air\s?con\w*|fans?|cooling|internet|wi-?fi)\b(?:\s+(?!and\b|or\b|is\b|are\b)[\w-]+){0,4}?\s+(?:is|are|has\s+gone|have\s+gone|went)\s+(?:off|out|down)\b"  # "The heating in G09 is off"
    r"|\b(?:nobody|no\s+one|none\s+of\s+us)\s+(?:can|could|is\s+able\s+to|manage[sd]?\s+to)\s+(?:switch|turn|open|close|shut|lock|unlock|start|stop)\b|\brefus(?:es|ed|ing)\s+to\s+(?:\w+\s+){0,2}?(?:work|open|close|shut|lock|start|stop|switch|turn|go|come)\b"  # "nobody can switch off the light"
    r"|\b(?:broken|faults?|faulty|damaged?|out\s+of\s+order|leak\w*|stuck|dead|jammed|flicker\w*|burnt|burning|smok(?:e|ing)|on\s+fire|spark(?:s|ing)"
    r"|crack(?:ed|s)?|torn|overheat\w*|(?:power|electricity)\s+(?:failure|cut|outage)|failure|failed|malfunction\w*|defect\w*|drip\w*|flood(?:ed|ing)"
    r"|clogged|nothing\s+works|dirty|needs?\s+(?:a\s+)?clean(?:ing)?|smell\w*|too\s+(?:hot|cold|noisy|loud|dark|dim)|(?:problem|issue|trouble)s?\s+with|needs?\s+(?:to\s+be\s+)?(?:fix|repair|replac)\w*|to\s+(?:fix|repair))\b"
)
_ASKS_REPAIR = re.compile(r"^(?:report(?!\s+(?:on|about|for|of)\b)(?!.*\b(?:status|summary|briefing|usage|occupancy)\b)|fix|repair|mend|replace)\b")
_FAULT_IS_PAST = re.compile(
    r"\b(?:was|were|had\s+been|used\s+to|no\s+longer)\b|\b(?:has|have|got|is|are|been)\s+(?:now\s+|already\s+)?(?:been\s+)?(?:fixed|repaired|replaced|solved|resolved)\b"
    r"|\b(?:not|isn'?t|aren'?t|never)\s+(?:\w+\s+)?(?:broken|faulty|damaged|leaking|stuck|dead)\b|\b(?:works?|working|fine|ok|okay)\s+(?:again|now)\b"
)
DANGER = re.compile(r"\b(?:smoke|smoking|on\s+fire|fire|burning|spark(?:s|ing)|gas|electric\s+shock|flood(?:ed|ing)|collaps\w*|danger\w*|injur\w*)\b")
URGENT = re.compile(r"\b(?:urgent(?:ly)?|immediately|at\s+once|asap|right\s+away)\b")

EQUIPMENT = r"(?:ac|a/c|acs|air\s?-?con\w*|hvac|cooling|heating|heaters?|fans?|lights?|lighting|electricity|power|everything|projectors?|appliances)"
_BOOKED_THING = r"(?:bookings?|reservations?|class|classes|lectures?|meetings?|exams?|sessions?|seminars?|workshops?|tutorials?|talks?|events?)"
IDLE_BLOCKS = re.compile(r"\b(?:hoard\w*|overflow|underutili[sz]ed|underused|idle\s+(?:labs?|blocks?|departments?|windows?|slots?))\b")
_CHANGES = (
    ("cancel_booking", re.compile(rf"^(?:cancel|delete|remove|drop|call\s+off)\b(?=.*\b{_BOOKED_THING}\b)")),
    ("move_booking", re.compile(rf"^(?:move|reschedule|shift|change|extend|postpone|swap)\b(?=.*\b{_BOOKED_THING}\b)")),
    ("hoarding", IDLE_BLOCKS),
    ("energy", re.compile(rf"^(?:turn|switch|shut|power|dim|set(?!\s+up\b)|lower|reduce|raise)\b(?=.*\b{EQUIPMENT}\b)|^throttl\w+")),
    ("prepare", re.compile(r"\b(?:find|search|look)\b.*\b(?:prep(?:are)?|assign|work\s+orders?|tech\s+team|tickets?|maintenance)\b")),
    ("ghost_scan", re.compile(r"\b(?:ghost\s+(?:rooms?|scans?)|ghost\s+room\s+scans?|scan\s+(?:for\s+)?ghosts?|no[\s-]?shows?)\b")),
    ("fault", _ASKS_REPAIR),
    ("book", re.compile(
        r"^(?:book|reserve)\b(?!ings?\b)|^(?:make|create|add)\s+(?:me\s+)?(?:a\s+)?(?:new\s+)?(?:booking|reservation)\b"
        r"|^(?:schedule|plan|arrange|set\s+up)\s+(?!for\b|of\b|in\b)(?:\w+\s+){0,3}(?:class|lecture|meeting|exam|session|seminar|workshop|tutorial|talk|event|test)\b"
    )),
    ("release", re.compile(r"^(?:release|free\s+up|vacate|give\s+up)\b(?!\s+(?:notes?|dates?)\b)")),
    ("check_in", re.compile(r"^(?:check(?:ing)?[\s-]*in(?:to)?|claim|occupy)\b|^[a-z]{1,6}[-\s]?\d{1,4}[\s,]+check[\s-]*in\b")),
    ("ticket", re.compile(
        r"^(?:prep(?:are)?|assign)\b|^(?:create|raise|log|add|make|(?:open)(?=\s+(?:a|an|new)\b))\b.*\b(?:work\s+orders?|tickets?|maintenance|repairs?)\b"
    )),
)


def asked_change(text: str) -> Optional[str]:
    """Which change this sentence tells the assistant to make, read as an instruction. A "do not" is not looked at here."""
    order = _POLITE.sub("", text)
    for name, pattern in _CHANGES:
        if pattern.search(order):
            return name
    if FAULT.search(text) and not _FAULT_IS_PAST.search(text):
        return "fault"
    if re.match(r"cancel\s+(?!that\b|it\b|this\b)\w", order) and re.search(rf"\b(?:tomorrow|today|tonight|{'|'.join(WEEKDAYS)}|\d{{1,2}}:\d{{2}})\b|\d\s?(?:am|pm)\b", order):
        return "cancel_booking"  # "cancel A101 tomorrow at 3 pm"
    return None


_CHANGE_WORDS = re.compile(
    r"\b(?:check[\s-]*in|check\s+into|checking\s+in|claim(?:s|ing)?|occupy(?:ing)?|releas(?:e|ed|es|ing)|book(?:ing|ed|s)?|reserv(?:e|ed|ing)|schedule|work\s+orders?"
    r"|throttl(?:e|ed|es|ing)|turn|switch|report(?:ing|ed|s)?|broken|fault(?:y|s)?|damaged?|not\s+working|hoard(?:ing|er|ers|s)?|idle|overflow|underutilized"
    r"|ghost\s+(?:room\s+)?scans?|scan(?:ning|s)?\s+(?:for\s+)?ghost|ghost\s+rooms?|no[\s-]?shows?|assign(?:ing|ment|s)?|prep(?:are|aring|aration|ped|s)?"
    r"|tech\s+team|maintenance|tickets?|fix(?:ing)?|repair(?:ing)?|close|reopen|lock|unlock|reset|move|cancel)\b"
)


def asks_for_change(text: str) -> bool:
    """The sentence speaks of a change, in whatever way: also as a question, a remark or a "do not"."""
    return bool(_CHANGE_WORDS.search(text) or FAULT.search(text))


def kinds_of_change(text: str) -> set:
    """The different kinds of change a sentence speaks of. More than one: probably two instructions in one."""
    kinds = {name for name, pattern in _KINDS.items() if re.search(rf"\b(?:{pattern})\b", text)}
    if re.search(r"\breport(?:ing|ed|s)?\b", text) and not re.search(r"\b(?:status|summary|briefing)\b", text):
        kinds.add("repair")
    return kinds


_KINDS = {
    "check_in": r"check[\s-]*in|check\s+into|checking\s+in|claim(?:\s+(?:room|this)|s|ing)?|occupy(?:ing)?",
    "release": r"releas(?:e|ed|es|ing)",
    "repair": r"broken|fault(?:y|s)?|damaged?|not\s+working|work\s+orders?|tickets?|fix(?:ing)?|repair(?:ing)?|prep(?:are|aring|aration|ped|s)?|assign(?:ing|ment|s)?|tech\s+team|maintenance",
    "ghost_scan": r"ghost\s+(?:room\s+)?scans?|scan(?:ning|s)?\s+(?:for\s+)?ghost|ghost\s+rooms?|no[\s-]?shows?",
    "analysis": r"hoard(?:ing|er|ers|s)?|throttl(?:e|ed|es|ing)",
}


_SECOND_PART = re.compile(r"(?:\?|\band)\s+(?:also\s+|then\s+)?(?:tell|show|give|explain|what|when|where|how|which|who|why|is|are|can|do|does|may)\b")


def questions_in(text: str) -> List[str]:
    """Both halves of "is A101 free and when does the library open?", otherwise the one question."""
    second = _SECOND_PART.search(text)
    return [text[:second.start()].strip(), re.sub(r"^(?:\?|and\b)\s*", "", text[second.start():])] if second else [text]


def is_question(text: str) -> bool:
    return bool(QUESTION.search(_POLITE.sub("", text)))


def is_conditional(text: str, change: str) -> bool:
    """Only to be done if or when something happens. In a fault report such words describe the fault: "it leaks when it rains"."""
    order = _POLITE.sub("", text)
    if change == "fault":
        return bool(re.match(r"(?:if|unless|when|once)\b", order) or _ASKS_REPAIR.match(order) and re.search(r"\b(?:if|unless)\b", order))
    return bool(CONDITION.search(order))


_THING_WILL_NOT = re.compile(r"(?<!\bi )(?<!\bwe )(?<!\byou )\b(?:(?:will|can)\s+not|cannot|won'?t|can'?t|does\s+not|doesn'?t)\s+(?:stop\s+|cease\s+)?(?=(?:\w+\s+)?[a-z]+)")


def is_refused(text: str) -> bool:
    """A "do not" or a "cancel". Faults like "does not work" and cancelling a booking are not meant by that."""
    if ONLY_STOP.match(text):
        return True
    order = _POLITE.sub("", text)
    if _ASKS_REPAIR.match(order):  # "report that A101 has no chairs"
        return bool(re.search(r"\b(?:never\s*mind|cancel(?:\s+(?:that|it))?|no|not|stop|forget\s+it)[.!\s]*$", order))
    if asked_change(text) == "cancel_booking":
        order = order.split(" ", 1)[1]
    if FAULT.search(order):  # "stuck and will not come down": the thing will not, nobody says "do not"
        order = _THING_WILL_NOT.sub(" ", order)
    return bool(NEGATION.search(FAULT.sub(" fault ", order)))
