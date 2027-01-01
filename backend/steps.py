"""
Whether the numbers of an answer follow, one step after the other, from numbers that were given: "four parts of 35 minutes are 140, and with the break of 15 that
makes 155, so it is over at 12:05". A larger language model reckons well and says how; the app would throw such an answer away, because no document holds 155.
Only asked when the model stays with its numbers after it was told that no tool gave them (backend/assistant_model.py).
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional, Set

from backend.quantities import digits, in_digits

_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_MONTH = "(" + "|".join(f"{m[:3]}(?:{m[3:]})?" if len(m) > 3 else m for m in _MONTHS) + ")"
_DATE = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}\b|\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", re.I)
_WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_CLOCK = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])")
_NUMBER = re.compile(r"(?<![\d:.,])\d{1,7}(?:[.,]\d{1,2})?(?![\d:]|[.,]\d)")
_WORTH = (("week", 7), ("month", 12), ("year", 12), ("hour", 60), ("minute", 60), ("day", 24), ("percent", 100), ("dozen", 12))
MOST = 40  # numbers that are looked at


def _plain(text: str) -> str:
    return in_digits(digits(text)).lower()


def _numbers(text: str) -> List[float]:
    return [float(n.replace(",", ".")) for n in _NUMBER.findall(_CLOCK.sub(" ", text))]


def dates_in(text: str) -> List[date]:
    found = []
    for a, one, other, b in _DATE.findall(text):
        try:
            found.append(date(2027, next(k for k, m in enumerate(_MONTHS, 1) if m.startswith((one or other).lower()[:3])), int(a or b)))
        except ValueError:
            continue
    return found


def _times(text: str) -> List[int]:
    return [60 * int(h) + int(m) for h, m in _CLOCK.findall(text)]


def _one_step(wanted: float, known: Iterable[float], percent: bool) -> bool:
    there = [k for k in dict.fromkeys(known) if k][:MOST]
    for i, a in enumerate(there):
        if percent and any(abs(a * share / 100 - wanted) < 0.006 for b in there if 0 < b <= 100 for share in (b, 100 - b, 100 + b)):
            return True
        for b in there[i:]:
            if any(abs(r - wanted) < 0.006 for r in (a + b, a - b, b - a, a * b, a / b, b / a)):
                return True
    return abs(wanted) < 0.006


def _two_steps(shown: Iterable[float]) -> Set[float]:
    """What comes out of three numbers that all stand in the answer: 40 and 20 minutes after 13:30, or 4 times 35 and 15."""
    there = [n for n in dict.fromkeys(shown) if n][:8]
    found: Set[float] = set()
    for i, a in enumerate(there):
        for j, b in enumerate(there):
            if j <= i:
                continue
            for k, c in enumerate(there):
                if k not in (i, j):
                    found |= {a + b + c, a * b + c, a * b - c, a + b - c, abs(a - b - c)}
    return found


def _value(missing: str, answer: str) -> Optional[float]:
    """118 and 75 are both 118.75 when the answer says so."""
    for n in _NUMBER.findall(_CLOCK.sub(" ", answer)):
        if missing in re.split(r"[.,]", n):
            return float(n.replace(",", "."))
    return float(missing) if re.fullmatch(r"\d{1,7}", missing) else None


def follows(missing: Set[str], answer: str, given: str) -> bool:
    """`missing`: what stands in the answer and in nothing that was given; `given`: the documents that were used, and the question."""
    said, told = _plain(answer), _plain(given)
    both = f"{said} {told}"
    bare = {m.split(" (")[0].strip().lower() for m in missing}
    alone, clock = set(re.findall(r"\d+", _CLOCK.sub(" ", said))), {part for h, m in _CLOCK.findall(said) for part in (h, m, h.lstrip("0"))}
    bare = {m for m in bare if ":" in m or m in alone or m not in clock} or {m for m in bare if ":" in m}  # the 14 of 14:30
    known = [float(n) for word, n in _WORTH if re.search(rf"\b{word}", both)] + ([2.0] if re.search(r"\bhalf\b|\btwice\b|\bdouble\b|\bboth\b", both) else [])
    known = list(dict.fromkeys([*_numbers(said), *_numbers(told), *known]))
    values: Dict[str, Optional[float]] = {m: _value(m, said) for m in bare if ":" not in m and m not in _WEEK}
    known += [float(a) * float(b) for a, b in re.findall(r"\b(\d{1,3}) [a-z]+ (?:of|at) (\d{1,4})\b", told)]  # "four parts of 35 minutes"
    known += [x for n in re.findall(r"\b(\d{1,2}) and a half hours?\b", both) for x in (int(n) + 0.5, 60.0 * int(n) + 30)] + ([1.5, 90.0] if re.search(r"\ban hour and a half\b", both) else [])  # "two and a half hours"
    known = [k for k in known if k not in values.values() or k in _numbers(told)]
    times, days = _times(told), dates_in(told)
    shown = [n for n in [*_numbers(said), *(x for a in re.findall(r"\b(\d{1,2}) and a half hours?\b", said) for x in (60.0 * int(a) + 30,))] if n not in values.values() or n in _numbers(told)]
    further = _two_steps(shown)
    pairs = {a + b for i, a in enumerate(shown) for b in shown[i + 1:]}
    left, percent = list(bare), bool(re.search(r"%|per\s?cent", both))
    for _ in range(4):  # each round may use what the one before has found
        still = []
        for m in left:
            if m in _WEEK:
                fine = any((_WEEK.index(d) + way * int(n)) % 7 == _WEEK.index(m) for d in _WEEK if re.search(rf"\b{d}s?\b", told) for n in known if n == int(n) and n < 400 for way in (1, -1))
            elif ":" in m:
                clock = _times(m)
                long = [int(n) * f for n in known if n == int(n) and n < 2000 for f in (1, 60)]
                fine = bool(clock) and any((t + way * n - clock[0]) % 720 == 0 for t in times for way in (1, -1) for n in [*long, *(int(p) for p in pairs | further if p == int(p) and 0 < p < 1000), *(60 * int(a) + int(b) for a, b in re.findall(r"\b(\d{1,2}) hours? (?:and )?(\d{1,2}) min", both))])
                times += clock if fine else []
            else:
                value = values[m]
                its_date = [d for d in dates_in(said) if value is not None and d.day == value]
                fine = value is not None and (value in _numbers(told) or value in further or _one_step(value, known, percent) or any(
                    abs((d - (start + timedelta(days=way * int(n) * f))).days) <= 1 for d in its_date for start in days for n in known if n == int(n) and n < 400 for f in (1, 7) for way in (1, -1)))
                if fine and value is not None and not (its_date and len(its_date) == said.count(m)):
                    known.append(value)
            if not fine:
                still.append(m)
        if len(still) == len(left):
            return False
        if not still:
            return True
        left = still
    return False


_MORE = re.compile(r"(?<![\d:])(\d{1,2}):(\d\d)\s*(\+|plus|-|−|–|minus)\s*(?:(\d{1,2})\s*(?:hours?|h)\b)?\s*(?:and\s+|,\s*)?(?:(\d{1,3})\s*(?:minutes?|min)\b)?\s*(?:=|→|is|are|makes)\s*(\d{1,2}):(\d\d)(?![\d:])", re.I)
_LATER = re.compile(rf"\b(\d{{1,2}})\s+{_MONTH}\s*(\+|plus|-|−|–|minus)\s*(\d{{1,3}})\s+(days?|weeks?)\s*(?:=|→|is|makes)\s*(\d{{1,2}})\s+{_MONTH}\b", re.I)


def steps_corrected(text: str, year: int) -> str:
    """ "13:30 + 40 minutes = 14:20, 14:20 + 20 minutes = 14:40": each step with its right result, and the next one goes on with that."""
    at = 0
    while found := _MORE.search(text, at):
        way = 1 if found[3].lower() in ("+", "plus") else -1
        if not (found[4] or found[5]):
            at = found.end()
            continue
        then = (60 * int(found[1]) + int(found[2]) + way * (60 * int(found[4] or 0) + int(found[5] or 0))) % 1440
        right, said = f"{then // 60:02d}:{then % 60:02d}", f"{found[6]}:{found[7]}"
        rest = text[found.start(6):]
        if right != said.zfill(5):
            rest = re.sub(rf"(?<![\d:]){said}(?![\d:])", right, rest)
        text = text[:found.start(6)] + rest
        at = found.start(6)  # the result may be the beginning of the next step
    at = 0
    while found := _LATER.search(text, at):
        at = found.start(6)
        months = [next(k for k, m in enumerate(_MONTHS, 1) if m.startswith(found[g].lower()[:3])) for g in (2, 7)]
        try:
            then = date(year, months[0], int(found[1])) + timedelta(days=(1 if found[3].lower() in ("+", "plus") else -1) * int(found[4]) * (7 if found[5].lower().startswith("week") else 1))  # type: ignore[assignment]
        except ValueError:
            continue
        right, said = f"{then.day} {_MONTHS[then.month - 1].title()}", f"{found[6]} {found[7]}"  # type: ignore[attr-defined]
        if (then.day, then.month) != (int(found[6]), months[1]):  # type: ignore[attr-defined]
            text = text[:at] + re.sub(rf"(?<!\d){re.escape(said)}\b", right, text[at:], flags=re.I)
    return text


def until_then(question: str, answer: str) -> str:
    """ "We come at 12:00. By when do we have to leave the table?" - "Within 50 minutes": the answer with the time that this makes, 12:50."""
    begins, long = _times(question), re.findall(r"\b(?:within|after|no\s+longer\s+than|at\s+most|up\s+to|for)\s+(\d{1,3})\s+(minute|hour)s?\b", _plain(answer))
    if len(begins) != 1 or len(set(long)) != 1 or _times(answer) or not re.search(r"\b(?:by|until|till)\s+when\b|\b(?:by|until|till)\s+what\s+time\b|\bwhen\b[^.?!]*\b(?:leave|go|out|back|return|finish|over|end|ready)\b", question, re.I):
        return answer
    if re.search(r"\b(?:before|earlier|ago|ahead|in\s+advance|every)\b", answer, re.I):
        return answer
    then = (begins[0] + int(long[0][0]) * (60 if long[0][1] == "hour" else 1)) % (24 * 60)
    return f"{answer.rstrip()} From {begins[0] // 60:02d}:{begins[0] % 60:02d} that is {then // 60:02d}:{then % 60:02d}."
