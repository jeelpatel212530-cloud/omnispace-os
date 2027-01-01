"""
What is missing, what still fits, how much is left, and a date so many days before or after another one: short sums that a question needs and a document
doesn't write out. Each says how it was worked out. Nothing is said where the document or the question leaves a doubt.
"""

import re
from datetime import date, timedelta
from typing import List, Optional, Sequence

from backend.quantities import digits, in_digits

_SENTENCES = re.compile(r"(?<=[.!?;])\s+")
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_DATE = rf"(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({'|'.join(_MONTHS)})"
_LENGTH = r"(\d{1,3})\s+(days?|weeks?)"


def _each_sentence(passages: Sequence[str]) -> List[str]:
    return [s for p in passages for s in _SENTENCES.split(digits(in_digits(p)))]


def missing(question: str, passages: Sequence[str]) -> List[str]:
    """ "I have 54 points. How many are missing?", when 60 are needed."""
    text = in_digits(question)
    have = re.search(r"\b(?:have|got|reached|collected|scored)\s+(?:only\s+|just\s+)?(\d{1,4})\s+(points?|credits?|marks?|stamps?|hours?|days?)\b", text, re.I)
    if not have or not re.search(r"\b(?:missing|short|lack\w*|(?:still|more)\b[^.?!]*\bneed|need\b[^.?!]*\b(?:more|still))\b", text, re.I):
        return []
    thing = have[2].lower().rstrip("s")
    needs = {int(n) for s in _each_sentence(passages) for n in re.findall(rf"\b(?:needs?|needed|required?|requires?|at\s+least|from|minimum(?:\s+of)?)\s+(?:at\s+least\s+)?(\d{{1,4}})\s+(?:of\s+(?:the\s+)?\d+\s+)?{thing}s?\b", s, re.I)}
    if len(needs) != 1:
        return []
    need, got = needs.pop(), int(have[1])
    return [f"{need} - {got} = {need - got} {thing}{'s' if need - got != 1 else ''} are missing."] if need > got else [f"{got} is not less than {need}, so none are missing."]


def still_fit(question: str, passages: Sequence[str]) -> List[str]:
    """ "There are 24 people inside. Can 8 more come in?", when at most 30 may."""
    text = in_digits(question)
    there = re.search(r"\b(?:there\s+are|we\s+are|we\s+have)\s+(?:already\s+)?(\d{1,4})\s+(?:people|persons|students|visitors|guests|members|children|of\s+us)\b", text, re.I)
    there = there or re.search(r"^\W*(\d{1,4})\s+(?:people|persons|students|visitors|guests|members|children|of\s+us)\s+(?:are|have|sit|stand)\b", text, re.I)  # "19 people are climbing"
    more = re.search(r"\b(\d{1,4})\s+(?:more|others?|further|additional)\b", text, re.I)
    if not there or not more:
        return []
    most = {int(n) for s in _each_sentence(passages) for n in re.findall(r"\b(?:at\s+most|up\s+to|no\s+more\s+than|a\s+maximum\s+of|maximum|only)\s+(\d{1,4})\s+(?:people|persons|students|visitors|guests|members|children)\b", s, re.I)}
    if len(most) != 1:
        return []
    limit, both = most.pop(), int(there[1]) + int(more[1])
    return [f"{there[1]} and {more[1]} are {both}, and {both} is {'more' if both > limit else 'not more'} than {limit}, so that is {'over' if both > limit else 'within'} the limit."]


def still_allowed(question: str, passages: Sequence[str]) -> List[str]:
    """ "I have worked 17 hours this week. How many may I still work?", when it is at most 20 hours a week."""
    text = in_digits(question)
    used = re.search(r"\b(?:have|had|'ve)\s+(?:already\s+)?(?:[a-z]+\s+){0,2}?(\d{1,3})\s+(hours?|days?|books?|pages?|minutes?|times?)\b", text, re.I)
    if not used or not re.search(r"\b(?:still|left|more|remain\w*)\b", text, re.I) or not re.search(r"\bhow\s+(?:many|much|long)\b", text, re.I) or re.search(r"\b(?:cost|pay|price|earn|rupees)\b", text, re.I):
        return []
    thing = used[2].lower().rstrip("s")
    most = {int(n) for s in _each_sentence(passages) for n in re.findall(rf"\b(?:at\s+most|up\s+to|no\s+more\s+than|a\s+maximum\s+of|maximum)\s+(\d{{1,3}})\s+{thing}s?\b", s, re.I)}
    if len(most) != 1:
        return []
    limit, gone = most.pop(), int(used[1])
    return [f"{limit} - {gone} = {limit - gone} {thing}{'s' if limit - gone != 1 else ''} are left."] if limit > gone else [f"{gone} is not less than {limit}, so nothing is left."]


def _moved(day: str, month: str, n: str, unit: str, back: bool, year: int) -> Optional[date]:
    try:
        begin = date(year, _MONTHS.index(month.lower()) + 1, int(day))
    except ValueError:
        return None
    return begin + timedelta(days=int(n) * (7 if unit.lower().startswith("week") else 1)) * (-1 if back else 1)


def on_which_date(question: str, year: int, passages: Sequence[str]) -> List[str]:
    """ "Until which date can I register?", when the exam is on 12 March and registration ends 21 days before."""
    if not re.search(r"\b(?:when|which\s+(?:date|day)|what\s+(?:date|day)|until|till|by|over|end|ends|last)\b", question, re.I):
        return []
    asked = {w[:5] for w in re.findall(r"[a-z]{4,}", question.lower())} - {"when", "which", "date", "until", "what", "does", "last", "long", "days", "weeks"}
    begins = re.search(rf"\b{_DATE}\b", in_digits(question), re.I)
    if begins and re.search(r"\b(?:once\s+a\s+week|every\s+week|weekly|each\s+week)\b", question, re.I) and re.search(r"\b(?:last|end|ends|over|finish\w*)\b", question, re.I):
        for text in passages:
            held = {int(n) for n in re.findall(r"\b(?:has|have|with|of|takes|lasts)\s+(\d{1,2})\s+(?:evenings|lessons|sessions|classes|meetings|days)\b", digits(in_digits(text)), re.I)}
            if len(held) == 1 and asked & {w[:5] for w in re.findall(r"[a-z]{4,}", _SENTENCES.split(text)[0].lower())} and (then := _moved(begins[1], begins[2], str(n := held.pop() - 1), "weeks", False, year)):
                return [f"{n + 1} times, once a week: {n} weeks after {begins[1]} {begins[2].title()} is {then.day} {_MONTHS[then.month - 1].title()}."]
    for text in passages:
        lines = _SENTENCES.split(digits(in_digits(text)))
        runs = re.findall(rf"\b(?:from|between)\s+{_DATE}\s+(?:to|until|and|till)\s+{_DATE}\b", " ".join(lines), re.I)
        for i, s in enumerate(lines):
            opens = re.search(rf"\b{_LENGTH}\s+(before|after)\s+(?:the\s+|its\s+)?(opening|start|beginning|first\s+day|end|closing|last\s+day)\b", s, re.I)
            if opens and len(runs) == 1 and asked & {w[:5] for w in re.findall(r"[a-z]{4,}", s.lower())}:  # labels are due ten days before the opening of a show that runs from 4 to 17 June
                day, month = runs[0][2:4] if opens[4].lower().split()[0] in ("end", "closing", "last") else runs[0][:2]
                if then := _moved(day, month, opens[1], opens[2], opens[3].lower() == "before", year):
                    return [f"{opens[1]} {opens[2]} {opens[3].lower()} {day} {month.title()} is {then.day} {_MONTHS[then.month - 1].title()}."]
            s = re.sub(rf"\b((?:lasts?|runs?|goes|takes)\s+(?:for\s+)?{_LENGTH})\s+and\s+((?:starts?|begins?)\s+on\s+{_DATE})", r"\4 and \1", s, flags=re.I)  # the other way round
            lasts = re.search(rf"\b(?:starts?|begins?)\s+on\s+{_DATE}\b[^.;]*?\b(?:lasts?|runs?|goes|takes)\s+(?:for\s+)?{_LENGTH}\b", s, re.I)
            if lasts and re.search(r"\b(?:over|end|ends|finish\w*|last\s+day|until)\b", question, re.I) and asked & {w[:5] for w in re.findall(r"[a-z]{4,}", s.lower())}:
                if "day" in lasts[4].lower():  # a course of three days that begins on the 29th: the 29th is the first of them
                    last_day = _moved(lasts[1], lasts[2], str(int(lasts[3]) - 1), "days", False, year)
                    return [f"{lasts[3]} days from {lasts[1]} {lasts[2].title()}, that day included: the last one is {last_day.day} {_MONTHS[last_day.month - 1].title()}."] if last_day else []
                if then := _moved(lasts[1], lasts[2], lasts[3], lasts[4], False, year):
                    return [f"{lasts[3]} {lasts[4]} after {lasts[1]} {lasts[2].title()} is {then.day} {_MONTHS[then.month - 1].title()}."]
            before = re.search(rf"\b{_LENGTH}\s+(before|after|later|earlier|ahead)\b", s, re.I)
            here, above = ({(d, m.lower()) for d, m in re.findall(rf"\b(?:is|on)\s+{_DATE}\b", near, re.I)} for near in (s, lines[i - 1] if i else ""))
            dates = here or above
            part = next((p for p in re.split(r",|\band\b", s) if before and before[0] in p), "")
            if before and len(dates) == 1 and asked & {w[:5] for w in re.findall(r"[a-z]{4,}", part.lower())}:
                (day, month), = dates
                back = before[3].lower() in ("before", "earlier", "ahead")
                if then := _moved(day, month, before[1], before[2], back, year):
                    return [f"{before[1]} {before[2]} {'before' if back else 'after'} {day} {month.title()} is {then.day} {_MONTHS[then.month - 1].title()}."]
    return []


_NO_WORD = {"when", "what", "which", "date", "until", "does", "must", "have", "last", "days", "weeks", "after", "before", "first", "will", "they", "your", "that", "this", "with", "from", "about"}


def from_my_date(question: str, year: int, passages: Sequence[str]) -> List[str]:
    """ "My internship starts on 1 June. When must the contract be in?", when it is handed in three weeks before you begin; "I borrowed a book on 4 January. When is it due?", when it is for 21 days."""
    dates = re.findall(rf"\b{_DATE}\b", in_digits(question), re.I)
    asks = re.split(r"(?<=[.!])\s+", question.strip())[-1]
    if len(dates) != 1 or re.search(r"\bnotice\b|\bwhen\s+(?:was|were|did)\b", question, re.I) or not re.search(r"\b(?:when|which\s+(?:date|day)|what\s+(?:date|day)|how\s+long|until|till|by)\b", asks, re.I) or not re.search(r"\b(?:when|which|what|how)\b", asks, re.I):
        return []
    def stems(text: str) -> set[str]:
        return {w.removesuffix("s")[:5] for w in re.findall(r"[a-z]{4,}", text.lower())} - {w.removesuffix("s")[:5] for w in _NO_WORD} - {m[:5] for m in _MONTHS}

    def parted(s: str) -> List[str]:  # "the contract three weeks before the start, and the report 30 days after the last day"
        parts = re.split(r",\s+and\s+(?=the\b|an?\b)", s, flags=re.I)
        return parts if len(parts) > 1 and all(len(re.findall(rf"\b{_LENGTH}\s+(?:before|ahead|earlier|after|later|from)\b", p, re.I)) == 1 for p in parts) else [s]

    found = []
    for title, s in ((re.split(r"[.\n]", passage.strip())[0], part) for passage in passages for s in _each_sentence([passage]) for part in parted(s)):
        spans = re.findall(rf"\b{_LENGTH}\b(?:\s+(before|ahead|earlier|after|later|from))?", re.sub(r"\b(within\s+\d{1,3}\s+(?:days|weeks|months))\s+of\b", r"\1 after", s, flags=re.I), re.I)  # "within 30 days of buying"
        if len(spans) != 1 or re.search(rf"\b{_DATE}\b", s, re.I):
            continue
        n, unit, side = spans[0]
        keeps = bool(re.search(rf"\bfor\s+(?:up\s+to\s+)?{n}\s+{unit}\b", s, re.I) and re.search(r"\b(?:borrow\w*|lent|lend|kept|keep|rent\w*)\b", s + " " + question, re.I))
        keeps = keeps or bool(re.search(rf"\bwithin\s+{n}\s+{unit}\b", s, re.I) and re.search(r"\bcollect\w*|\bpicked\s+up\b|\bfetched\b|\bclaimed\b", s, re.I) and stems(s) & stems(question))  # "what is not collected within six weeks is thrown away"
        if not side and not keeps or re.search(r"\b(?:can|may)\s+(?:try|apply)\s+again\b|\bworking\s+days\b", s, re.I):
            continue
        shared = 2 * len(stems(s) & stems(asks)) + len(stems(s) & stems(question)) + (len(stems(title) & stems(question)) if stems(s) & stems(question) else 0)
        if shared:
            shared = 10 * shared + len(stems(s) & stems(asks) - stems(title))  # "collect" says more than "pieces", when all of it is about pieces
            found.append((shared, n, unit, side.lower() in ("before", "ahead", "earlier")))
    best = max((f[0] for f in found), default=0)
    top = [f for f in found if f[0] == best]
    if len(top) != 1:
        return []
    _, n, unit, back = top[0]
    (day, month), = dates
    then = _moved(day, month, n, unit, back, year)
    return [f"{n} {unit} {'before' if back else 'after'} {day} {month.title()} is {then.day} {_MONTHS[then.month - 1].title()}."] if then else []


def notice_until(question: str, year: int, passages: Sequence[str]) -> List[str]:
    """ "I give notice on 20 March. Until when do I pay?", when one gives notice by the 15th for the end of the next month: the 15th is over, so it is the end of May."""
    told = re.search(rf"\b{_DATE}\b", in_digits(question), re.I)
    if not told or not re.search(r"\bnotice\b", question, re.I) or not re.search(r"\b(?:when|how\s+long|last)\b", question, re.I):
        return []
    for s in _each_sentence(passages):
        rule = re.search(r"\bnotice\b[^.;]*?\bby\s+the\s+(\d{1,2})(?:st|nd|rd|th)\b[^.;]*?\b(?:for|to)\s+the\s+end\s+of\s+(?:the\s+(next\s+|following\s+|same\s+)?month|(that\s+month))", s, re.I)
        if rule:
            month = [m[:3] for m in _MONTHS].index(told[2].lower()[:3]) + bool(rule[2] and "same" not in rule[2].lower()) + (int(told[1]) > int(rule[1]))
            last = date(year + (month + 1) // 12, (month + 1) % 12 + 1, 1) - timedelta(days=1)
            late = f"{told[1]} {told[2].title()} is after the {rule[1]}th, so it counts from the next month" if int(told[1]) > int(rule[1]) else f"{told[1]} {told[2].title()} is not after the {rule[1]}th, so it is in time"
            return [f"{late}: until {last.day} {_MONTHS[last.month - 1].title()}."]
    return []


def enough_right(question: str, passages: Sequence[str]) -> List[str]:
    """ "I had 30 right answers. Did I pass?", when 32 right answers are needed."""
    if len(re.findall(r"\b\d{1,3}\b", in_digits(question))) > 2:  # "34 points for bread, 20 for pastry and 9 for the cake" have to be added up first
        return []
    mine = re.search(r"\b(?:had|have|got|gave|scored|reached|with)\s+(?:only\s+)?(\d{1,4})\s+((?:(?:right|correct)\s+)?[a-z]{4,}?)s?\b", in_digits(question), re.I)
    if not mine or not re.search(r"\b(?:pass(?:ed)?|enough|good\s+enough|made\s+it)\b", question, re.I):
        return []
    noun = re.escape(mine[2].lower().split()[-1])
    found = {int(a or b) for s in _each_sentence(passages) for a, b in re.findall(rf"\b(\d{{1,4}})\s+(?:right\s+|correct\s+)?{noun}s?\s+(?:is|are)\s+(?:needed|required|necessary)\b|\b(?:need|needs|requires?|takes)\s+(?:at\s+least\s+)?(\d{{1,4}})\s+(?:right\s+|correct\s+)?{noun}s?\b", s, re.I)}
    if len(found) != 1:
        return []
    needed = found.pop()
    return [f"{mine[1]} is {'not less' if int(mine[1]) >= needed else 'less'} than the {needed} that are needed, so that is {'enough' if int(mine[1]) >= needed else 'not enough'}."]


def in_these_months(question: str, passages: Sequence[str]) -> List[str]:
    """ "Do I pay for heating in January?", when it is included from November to February: over the turn of the year, a small model does not see January in it."""
    months = "|".join(_MONTHS)
    named = re.findall(rf"\bin\s+({months})\b", question, re.I)
    if len(named) != 1 or re.search(rf"\b{_DATE}\b", in_digits(question), re.I):
        return []
    asked = {w[:5] for w in re.findall(r"[a-z]{4,}", question.lower())} - {"what", "does", "when", "there", "have", named[0].lower()[:5]}
    for s in _each_sentence(passages):
        spans = re.findall(rf"\bfrom\s+({months})\s+(?:to|until|till)\s+({months})\b", s, re.I)
        if len(spans) == 1 and asked & {w[:5] for w in re.findall(r"[a-z]{4,}", s.lower())}:
            first, last, at = (_MONTHS.index(m.lower()) for m in (*spans[0], named[0]))
            inside = first <= at <= last if first <= last else at >= first or at <= last
            return [f"{named[0].title()} is {'one of' if inside else 'not among'} the months from {spans[0][0].title()} to {spans[0][1].title()}."]
    return []


def after_the_next(question: str, year: int, passages: Sequence[str]) -> List[str]:
    """ "When is the training after the next one?", when it is every second Saturday, next on 9 January."""
    if not re.search(r"\bafter\s+(?:the\s+next|that)\b", question, re.I) or not re.search(r"\b(?:when|which\s+(?:date|day)|what\s+date)\b", question, re.I):
        return []
    for s in _each_sentence(passages):
        often = re.search(r"\bevery\s+(second\s+|other\s+|third\s+)?(?:week|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b", s, re.I)
        next_one = re.search(rf"\bnext\s+(?:one\s+)?(?:is\s+)?(?:on\s+)?{_DATE}\b", s, re.I)
        if often and next_one:
            weeks = {"": 1, "second": 2, "other": 2, "third": 3}[(often[1] or "").strip().lower()]
            if then := _moved(next_one[1], next_one[2], str(weeks), "weeks", False, year):
                return [f"{weeks} week{'s' if weeks > 1 else ''} after {next_one[1]} {next_one[2].title()} is {then.day} {_MONTHS[then.month - 1].title()}."]
    return []


def earned(question: str, passages: Sequence[str]) -> List[str]:
    """ "What does a helper get for an hour after 18:00?", when it is 95 rupees an hour and 25 percent more in the evening; "in a week at most", with at most 20 hours."""
    text = in_digits(question)
    if not re.search(r"\b(?:earn\w*|get|gets|paid|make|makes|wage|pay)\b", text, re.I):
        return []
    for passage in passages:
        said = digits(in_digits(passage))
        wages = set(re.findall(r"\b(?:earns?|gets?|paid|pays?|wage\s+is)\s+(\d{2,5})\s*rupees\s+(?:an|per|each|a|1)\s+hour\b", said, re.I))
        if len(wages) != 1 or not re.search(r"\b(?:helpers?|earns?|wage|job|work\w*|assistants?|tutors?)\b", said, re.I):
            continue
        wage = int(next(iter(wages)))
        late = re.search(r"\bafter\s+(\d{1,2}:\d\d)\b[^.;]*?\b(\d{1,2})\s*(?:percent|%)\s+(?:more|extra|on\s+top)\b", said, re.I)
        asks_late = re.search(r"\bafter\s+(\d{1,2}(?::\d\d)?)\b", text)
        hours = re.search(r"\b(\d{1,2})\s+hours?\b", text, re.I)
        if asks_late:
            if not late or asks_late[1].zfill(2)[:2] != late[1].zfill(5)[:2]:
                return []
            one = round(wage * (1 + int(late[2]) / 100), 2)
            n = int(hours[1]) if hours else 1
            return [f"{wage} rupees and {late[2]} percent more are {one:g} rupees an hour" + (f", and {n} times {one:g} rupees is {round(n * one, 2):g} rupees." if n > 1 else ".")]
        most = re.search(r"\bat\s+most\s+(\d{1,2})\s+hours\s+(?:a|per|each|in\s+a|1)\s+(week|month|day)\b", said, re.I)
        if most and not hours and re.search(rf"\b(?:a|per|1|each|in\s+a|one)\s+{most[2]}\b", text, re.I) and re.search(r"\b(?:at\s+most|most|maximum|highest|up\s+to)\b", text, re.I):
            return [f"{most[1]} hours at {wage} rupees are {int(most[1]) * wage} rupees."]
    return []


def with_a_repeat(question: str, passages: Sequence[str]) -> List[str]:
    """ "I failed once. What have I paid after the second try?", when the exam costs 150 rupees and trying again 75, or half."""
    if not re.search(r"\b(?:second\s+(?:try|attempt|time)|repeat\w*|again|failed?\s+once|retake|resit)\b", question, re.I) or not re.search(r"\b(?:together|altogether|in\s+(?:all|total)|have\s+(?:i|we)\s+paid|after\s+the\s+second)\b", question, re.I) or not re.search(r"\b(?:pay|paid|costs?|price|rupees)\b", question, re.I):
        return []
    asked = {w[:5] for w in re.findall(r"[a-z]{4,}", question.lower())}
    for passage in passages:
        text = digits(passage)
        if not asked & {w[:5] for w in re.findall(r"[a-z]{4,}", _SENTENCES.split(text)[0].lower())}:
            continue
        again = re.search(r"\b(?:repeat\w*|(?:try|take\s+it|sit\s+it)\s+again|second\s+(?:try|attempt|time)|retake|resit)\b([^.;]*)", text, re.I)
        half, price = (bool(re.search(r"\bhalf\b", again[1], re.I)), re.search(r"\b(\d+)\s*rupees", again[1])) if again else (False, None)
        first = {int(n) for n in re.findall(r"\b(?:(?:it|exam|test|course|first\s+(?:try|attempt))\s+costs?|fee\s+is)\s+(\d+)\s*rupees", text, re.I)}
        if len(first) != 1 or not half and not price:
            continue
        one = first.pop()
        other = one / 2 if half and not price else int(price[1]) if price else 0
        return [f"{one} rupees and {other:g} rupees for the second time are {one + other:g} rupees."]
    return []


def bring_your_own(question: str, passages: Sequence[str]) -> List[str]:
    """ "Do I have to bring gloves?", when "ropes are provided, gloves are not": a small model takes that for a no."""
    asks = re.search(r"\b(?:bring|have|need)\s+(?:along\s+)?(?:my\s+(?:own\s+)?|our\s+(?:own\s+)?|an?\s+|some\s+)?([a-z]{4,}?)s?\b", question, re.I) if re.match(r"\W*(?:do|must|should|will)\b", question, re.I) else None
    if not asks:
        return []
    for s in _each_sentence(passages):
        hit = re.search(rf"\b(?:provided|lent|given\s+out|there\s+for\s+everybody|included)\b[^.;]*?\b({re.escape(asks[1])}s?)\s+(?:is|are)\s+not\b|\b({re.escape(asks[1])}s?)\s+(?:is|are)\s+not\s+(?:provided|lent|given\s+out|included)\b", s, re.I)
        if hit:
            thing = hit[1] or hit[2]
            return [f"{thing[0].upper()}{thing[1:].lower()} {'are' if thing.endswith('s') else 'is'} not provided, so everybody has to bring their own."]
    return []


_PEOPLE = r"(?:people|persons|students|teachers|members|guests|visitors|helpers|children|adults|girls|boys|players|doctors|nurses|trainers|guides|drivers|workers)"


def all_of_them(question: str, passages: Sequence[str]) -> List[str]:
    """ "How many people go on the trip, teachers included?", when three teachers and 36 students come along."""
    if not re.search(r"\bhow\s+many\s+(?:people|persons|of\s+(?:us|them))\b", question, re.I) or not re.search(r"\b(?:includ\w*|altogether|together|in\s+all|in\s+total|counting)\b", question, re.I):
        return []
    asked = {w[:5] for w in re.findall(r"[a-z]{4,}", question.lower())} - {"many", "peopl", "inclu", "toget", "altog", "total"}
    for passage in passages:
        lines = _SENTENCES.split(digits(in_digits(passage)))
        found = {(a, x.lower(), b, y.lower()) for s in lines for a, x, b, y in re.findall(rf"\b(\d{{1,4}})\s+({_PEOPLE})\s+and\s+(\d{{1,4}})\s+({_PEOPLE})\b", s, re.I)}
        if len(found) == 1 and asked & {w[:5] for w in re.findall(r"[a-z]{4,}", lines[0].lower())}:
            (a, x, b, y), = found
            return [f"{a} {x} and {b} {y} are {int(a) + int(b)} people."]
    return []


def points_lost(question: str, passages: Sequence[str]) -> List[str]:
    """ "I hand in three days late. How many points do I lose?", when it is 4 points for each day, and after 6 days it is not accepted any more."""
    late = re.search(r"\b(\d{1,3})\s+(days?|hours?|weeks?)\s+(?:too\s+)?late\b", in_digits(question), re.I)
    if not late or not re.search(r"\b(?:points?|marks?|percent)\b", question, re.I):
        return []
    unit, n = late[2].lower().rstrip("s"), int(late[1])
    rules = {(int(k), what.lower().rstrip("s")) for s in _each_sentence(passages) for k, what in re.findall(rf"\b(\d{{1,2}})\s+(points?|marks?|percent)\s+(?:off\s+|less\s+)?(?:for\s+(?:each|every)|a|an|per|each|every)\s+(?:late\s+)?{unit}\b", s, re.I)}
    ends = {int(k) for s in _each_sentence(passages) for k in re.findall(rf"\bafter\s+(\d{{1,2}})\s+{unit}s?\b[^.;]*\bnot\s+(?:accepted|taken|marked)\b", s, re.I)}
    if len(rules) != 1 or len(ends) > 1:
        return []
    (each, what), = rules
    if ends and n > min(ends):
        return [f"{n} {unit}s late is more than {min(ends)} {unit}s, so it is not accepted any more."]
    return [f"{n} {unit}{'s' if n != 1 else ''} at {each} {what}{'s' if each != 1 and what != 'percent' else ''} each are {n * each} {what}{'s' if what != 'percent' else ''}."]


def before_closing(question: str, passages: Sequence[str]) -> List[str]:
    """ "Until what time can I use the machines?", when it is open until 18:40 and machines are switched off half an hour before closing."""
    if not re.search(r"\b(?:until\s+(?:what\s+time|when)|what\s+time|when|how\s+late|how\s+long|latest|last)\b", question, re.I):
        return []
    asked = {w[:5] for w in re.findall(r"[a-z]{4,}", question.lower())} - {"what", "when", "time", "until", "late", "last", "lates", "long", "closi"}
    for passage in passages:
        lines = _SENTENCES.split(digits(in_digits(passage)))
        open_to = {(int(h), int(m)) for s in lines for h, m in re.findall(r"\bopen\b[^.;]*?\d{1,2}:\d\d\s*(?:to|until|till|-|–)\s*(\d{1,2}):(\d\d)", s, re.I)}
        rules = [(s, hit) for s in lines if (hit := re.search(r"\b(?:(\d{1,2})\s+minutes|(an|1|one)\s+hour)\s+before\s+(?:closing|it\s+closes|we\s+close|the\s+end)\b", s, re.I))]
        if len(open_to) != 1 or any(len(re.findall(r"\d{1,2}:\d\d\s*(?:to|until|till|-|–)\s*\d{1,2}:\d\d", s)) > 1 for s in lines if "open" in s.lower()):
            continue
        mine = [hit for s, hit in rules if asked & {w[:5] for w in re.findall(r"[a-z]{4,}", s.lower())}]
        if len(mine) == 1:
            (hour, minute), early = next(iter(open_to)), int(mine[0][1]) if mine[0][1] else 60
            then = (60 * hour + minute - early) % 1440
            return [f"{early} minutes before {hour:02d}:{minute:02d} is {then // 60:02d}:{then % 60:02d}."]
    return []


_WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def on_which_weekday(question: str, passages: Sequence[str]) -> List[str]:
    """ "We want to come on Thursday. By which day do we order?", when groups order two days ahead; "I bring it on Tuesday. When is it ready?", when it takes 2 days."""
    named = {d for d in _WEEK if re.search(rf"\b{d}s?\b", question, re.I)}
    if len(named) != 1 or not re.search(r"\b(?:when|(?:by|until|on)?\s*(?:which|what)\s+day|how\s+early|latest)\b", question, re.I):
        return []
    day, asked = named.pop(), {w[:5] for w in re.findall(r"[a-z]{3,}", question.lower())} - {"when", "which", "what", "want", "have"}
    acts = {"order", "annou", "book", "sign", "reser", "cance", "regis", "send", "sent", "tell", "apply", "pay", "ask", "hand", "deliv", "reque"}
    ready = re.search(r"\b(?:ready|finished|done|get\s+it\s+back|pick\s+(?:it|them)\s+up|collect|arrive)\b", question, re.I)
    for passage in passages:
        lines = _SENTENCES.split(digits(in_digits(passage)))
        rules = {(int(n), back) for s in lines if ready or asked & acts & {w[:5] for w in re.findall(r"[a-z]{3,}", s.lower())}
                 for n, back in [*((n, True) for n in re.findall(r"\b(\d)\s+days?\s+(?:ahead|before|in\s+advance|earlier|beforehand)\b", s, re.I) if not ready), *((n, False) for n in re.findall(r"\btakes?\s+(\d)\s+days?\b", s, re.I) if ready and asked & {w[:5] for w in re.findall(r"[a-z]{4,}", s.lower())})]}
        if len(rules) == 1:
            (n, back), = rules
            then = _WEEK[(_WEEK.index(day) + (-n if back else n)) % 7]
            return [f"{n} day{'s' if n != 1 else ''} {'before' if back else 'after'} {day.title()} is {then.title()}."]
    return []


_NTH = {"first": 1, "second": 2, "third": 3, "fourth": 4}


def nth_weekday(question: str, year: int, passages: Sequence[str]) -> List[str]:
    """ "On which date is the regatta?", when it is on the second Sunday in October."""
    if not re.search(r"\b(?:date|when|(?:which|what)\s+day)\b", question, re.I):
        return []
    asked = {w[:5] for w in re.findall(r"[a-z]{4,}", question.lower())} - {"when", "which", "what", "date", *(m[:5] for m in _MONTHS), *(d[:5] for d in _WEEK)}
    said = re.search(r"\b(20\d\d)\b", question)
    nth = re.compile(rf"\b(?:first|second|third|fourth|last)\s+(?:{'|'.join(_WEEK)})\b", re.I)
    for s in (part for p in passages for s in _SENTENCES.split(p) for part in (re.split(r",\s*(?:and\s+)?|;\s*", s) if len(nth.findall(s)) > 1 else [s])):
        hit = re.search(rf"\b(first|second|third|fourth|last)\s+({'|'.join(_WEEK)})\s+(?:in|of)\s+({'|'.join(_MONTHS)})\b", s, re.I)
        if hit and asked & {w[:5] for w in re.findall(r"[a-z]{4,}", s.lower())}:
            y, month, day = int(said[1]) if said else year, _MONTHS.index(hit[3].lower()) + 1, _WEEK.index(hit[2].lower())
            if hit[1].lower() == "last":
                end = date(y + month // 12, month % 12 + 1, 1) - timedelta(days=1)
                then = end - timedelta(days=(end.weekday() - day) % 7)
            else:
                then = date(y, month, 1) + timedelta(days=(day - date(y, month, 1).weekday()) % 7 + 7 * (_NTH[hit[1].lower()] - 1))
            return [f"The {hit[1].lower()} {hit[2].title()} in {hit[3].title()} {y} is {then.day} {hit[3].title()}."]
    return []


def at_most_for_all(question: str, passages: Sequence[str]) -> List[str]:
    """ "How much money can the college give in a year at most?", when five groups get up to 20,000 rupees each."""
    if not re.search(r"\bhow\s+much\b", question, re.I) or not re.search(r"\b(?:at\s+most|maximum|altogether|in\s+all|in\s+total)\b", question, re.I) or re.search(r"\b(?:we|our|my|i|one\s+group|a\s+group|each)\b", question, re.I):
        return []
    asked = {w[:5] for w in re.findall(r"[a-z]{4,}", question.lower())}
    for passage in passages:
        text = digits(in_digits(passage))
        most, many = set(re.findall(r"\bup\s+to\s+(\d{3,7})\s*rupees\b", text, re.I)), set(re.findall(r"\b(\d{1,3})\s+(?:groups|teams|clubs|projects|students|people)\s+(?:get|receive|are\s+given)\b", text, re.I))
        if len(most) == len(many) == 1 and asked & {w[:5] for w in re.findall(r"[a-z]{4,}", _SENTENCES.split(text)[0].lower())}:
            n, each = int(many.pop()), int(most.pop())
            return [f"{n} times {each} rupees is {n * each} rupees."]
    return []


def the_day_back(question: str, year: int, passages: Sequence[str]) -> List[str]:
    """ "On which day do we leave there again?", when we set off on 22 February and stay for three nights."""
    if not re.search(r"\b(?:when|which\s+(?:date|day)|what\s+(?:date|day))\b", question, re.I) or not re.search(r"\b(?:back|return\w*|home|leave\b.*\bagain|end|ends|over|last\s+day)\b", question, re.I) or re.search(rf"\b{_DATE}\b", in_digits(question), re.I):
        return []
    asked = {w[:5] for w in re.findall(r"[a-z]{3,}", question.lower())} - {"when", "which", "what", "again", "leave", "back", "home", "retur", "last", "the", "day", "from", "are", "and", "for", "our"}
    for text in passages:
        s = in_digits(text)
        begins, nights = re.findall(rf"\b(?:set\s+off|leave|depart|start|begin|go|travel)s?\s+on\s+(?:\w+day,?\s+)?{_DATE}\b", s, re.I), set(re.findall(r"\b(?:stay|stays|lasts?|for|sleep)\s+(?:for\s+)?(\d{1,2})\s+nights\b", s, re.I))
        if len(begins) == 1 and len(nights) == 1 and asked & {w[:5] for w in re.findall(r"[a-z]{3,}", _SENTENCES.split(text)[0].lower())} and not re.search(r"\b(?:night|nights)\s+(?:on|in)\s+the\s+(?:bus|train|coach)\b", s, re.I):
            n = nights.pop()
            if then := _moved(begins[0][0], begins[0][1], n, "days", False, year):
                return [f"{n} nights from {begins[0][0]} {begins[0][1].title()}: {then.day} {_MONTHS[then.month - 1].title()}."]
    return []


def before_its_day(question: str, passages: Sequence[str]) -> List[str]:
    """ "By which day do I have to bring my pieces?", two days before loading, when the kiln is loaded on Tuesdays."""
    if not re.search(r"\b(?:by|until|on)\s+(?:which|what)\s+(?:week)?day\b|\b(?:by|until)\s+when\b|\blatest\b", question, re.I) or re.search(rf"\b(?:{'|'.join(_WEEK)})|\b{_DATE}\b", question, re.I):
        return []
    asked = {w[:5] for w in re.findall(r"[a-z]{4,}", question.lower())} - {"which", "what", "when", "have", "until", "latest"}
    for text in passages:
        lines = _SENTENCES.split(in_digits(text))
        for s in lines:
            rule = re.search(r"\b(\d)\s+days?\s+before\s+(?:the\s+|it\s+is\s+|they\s+are\s+)?([a-z]{4,})\b", s, re.I)
            if not rule or not asked & {w[:5] for w in re.findall(r"[a-z]{4,}", s.lower())}:
                continue
            days = {d for line in lines if line is not s or re.search(r"\bday", line) for d in _WEEK if re.search(rf"\b{rule[2][:4]}\w*\b[^.;]*\b{d}s?\b|\b{d}s?\b[^.;]*\b{rule[2][:4]}\w*\b", line, re.I)}
            if len(days) == 1:
                day = days.pop()
                return [f"{rule[1]} day{'s' if rule[1] != '1' else ''} before {day.title()} is {_WEEK[(_WEEK.index(day) - int(rule[1])) % 7].title()}."]
    return []


def what_is_left(question: str, year: int, passages: Sequence[str]) -> List[str]:
    return nth_weekday(question, year, passages) or the_day_back(question, year, passages) or before_its_day(question, passages) or notice_until(question, year, passages) or from_my_date(question, year, passages) or after_the_next(question, year, passages) or enough_right(question, passages) or at_most_for_all(question, passages) or on_which_weekday(question, passages) or before_closing(question, passages) or all_of_them(question, passages) or points_lost(question, passages) or with_a_repeat(question, passages) or bring_your_own(question, passages) or missing(question, passages) or still_fit(question, passages) or still_allowed(question, passages) or on_which_date(question, year, passages) or earned(question, passages)
