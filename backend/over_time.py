"""
Prices that go by time and have a rule of their own: the first hour is free, a late fee has a highest amount, a fee for a month or half a year is asked for a
whole year. Each says how it was worked out.
"""

import re
from typing import Callable, List, Optional, Sequence, Tuple

from backend.by_amount import by_amount
from backend.one_more_rule import leaves_something_out, one_more_rule, rules_before
from backend.quantities import _price_of_what_is_named, digits, in_digits

_SENTENCES = re.compile(r"(?<=[.!?;])\s+")
_COSTS = re.compile(r"\b(?:costs?|pay|price|how\s+much|charged?|owe|fee)\b", re.I)
_MONTHS = {"month": 1, "half a year": 6, "half year": 6, "six months": 6, "6 months": 6, "semester": 6, "year": 12}


def capped(lines: Sequence[str], passages: Sequence[str]) -> List[str]:
    """ "50 days at 3 rupees each are 150 rupees", when it is "3 rupees a day, but never more than 90 rupees"."""
    done = []
    for line in lines:
        sum_ = re.fullmatch(r"(.*\bat (\d+) rupees(?: each)? (?:are|is) )(\d+) rupees\.", line)
        most = {int(n) for p in passages for s in _SENTENCES.split(digits(p)) if sum_ and re.search(rf"\b{sum_[2]}\s*rupees\b", s)
                for n in re.findall(r"\b(?:(?:never|not|no)\s+more\s+than|at\s+most|up\s+to(?:\s+a\s+maximum\s+of)?|a\s+maximum\s+of|maximum)\s+(\d+)\s*rupees\b", s, re.I)}
        done.append(f"{sum_[1]}{sum_[3]} rupees, but it is never more than {min(most)} rupees, so {min(most)} rupees." if sum_ and len(most) == 1 and int(sum_[3]) > min(most) else line)
    return done


def _free_at_first(question: str, passages: Sequence[str]) -> Optional[Tuple[int, int, str]]:
    asked = re.search(r"\b(?:\d+|an?)\s+(hour|day|week|month|page|night)s?\b", in_digits(question), re.I)
    if not asked:
        return None
    unit = asked[1].lower()
    for p in passages:
        text = in_digits(digits(p))
        free = re.search(rf"\bfirst\s+(?:(\d+)\s+)?{unit}s?\s+(?:is|are)\s+free\b[^.]*?\b(?:further|more|additional|other|extra|following|next|after\s+that|then)\b[^.\d]*?(\d+)\s*rupees", text, re.I)
        if free:
            return int(free[1] or 1), int(free[2]), unit
    return None


def first_free(question: str, passages: Sequence[str]) -> Optional[List[str]]:
    """ "What do I pay for three hours?", when the first is free and every further one costs 45 rupees. None: there is no such rule. Nothing: more is asked than this rule says."""
    rule = _free_at_first(question, passages)
    if not rule or not _COSTS.search(question):
        return None
    free, each, unit = rule
    n = [int(x) for x in re.findall(rf"\b(\d+)\s+{unit}s?\b", in_digits(question), re.I)] or [1]
    if len(n) != 1 or re.search(r"\b(?:late|after|lost|broken|altogether|plus|and|with|deposit|damaged)\b", question, re.I):
        return []
    left = n[0] - free
    return [f"{'The first ' + unit + ' is' if free == 1 else f'The first {free} {unit}s are'} free, so it costs nothing."] if left <= 0 else [f"{'1 ' + unit + ' is' if free == 1 else f'{free} {unit}s are'} free, and {left} at {each} rupees {'is' if left == 1 else 'are'} {left * each} rupees."]


def for_a_longer_time(question: str, passages: Sequence[str]) -> List[str]:
    """ "What does a locker cost for a whole year?", when it is 60 rupees a month."""
    text = in_digits(question).lower()
    asked = re.search(r"\b(?:for\s+)?(?:(?:a|the|one|1)\s+)?(whole|full|entire)\s+(year|semester)\b|\b(?:for|in)\s+(?:(\d{1,2})\s+months|(half\s+a\s+year)|(?:a|one|1)\s+(year))\b", text)
    if not asked or not _COSTS.search(question) or re.search(r"\ball\s+(?:the\s+)?\d+\b(?!\s+months)|\beach\s+of\s+us\b|\bper\s+(?:person|head)\b", text):
        return []
    wanted = int(asked[3]) if asked[3] else 6 if asked[4] else _MONTHS[asked[2] or asked[5]]
    things = {w[:6].rstrip("s") for w in re.findall(r"[a-z]{4,}", text)} - {"what", "does", "cost", "whole", "year", "month", "full", "entire", "price", "much", "semest", "half", "first", "with", "have"}
    for p in passages:
        found = set()
        sentences = _SENTENCES.split(digits(p))
        for s in sentences:
            there = things & {w[:6].rstrip("s") for w in re.findall(r"[a-z]{4,}", s.lower())} or (len(sentences) < 15 and re.search(r"\bfee\b", s, re.I) and things & {w[:6].rstrip("s") for w in re.findall(r"[a-z]{4,}", sentences[0].lower())})
            for part in re.split(r",\s*|;\s*|\band\b", s) if there else []:
                for price, spans in re.findall(r"\b(\d+)\s*rupees\s+(?:a|per|each|every|for\s+(?:a|one|each|every)?)\s*(month|half\s+a\s+year|half\s+year|semester|year|6\s+months|six\s+months)\b", part, re.I):
                    if not (meant := _price_of_what_is_named(question, s, price)):  # "a bed in a room for three 2,700 rupees a month, in a room for two 3,600 rupees"
                        return []
                    found.add((int(meant), _MONTHS[re.sub(r"\s+", " ", spans.lower())]))
        if len(found) != 1:
            continue
        (price, span), = found
        if wanted <= span or wanted % span:
            return []
        times = wanted // span
        half = re.search(r"\b(first-year\s+students|students|members|children)\s+(?:pay|get\s+it\s+for)\s+half\b", digits(p), re.I)
        theirs = bool(half) and bool(re.search({"f": r"\bfirst[\s-]+year\b", "s": r"\bstudents?\b|\bstudy\b", "m": r"\bmembers?\b", "c": r"\bchild\w*\b"}[half[1][0].lower()], question, re.I))  # type: ignore[index]
        one = price / 2 if theirs else price
        return [f"{f'Half of {price} rupees is {one:g} rupees, and ' if theirs else ''}{f'{times} months at {one:g} rupees each are' if span == 1 else f'{times} times {one:g} rupees is'} {times * one:g} rupees."]
    return []


_SESSIONS = r"(evening|lesson|session|class|day|night|week|meeting|trip|round)"


def all_evenings(question: str, passages: Sequence[str]) -> Optional[List[str]]:
    """ "What does the course cost with the food?", when it has eight evenings and costs 3,600 rupees, and the food 120 each evening; or what one evening costs. None: no such case."""
    if not _COSTS.search(question):
        return None
    asked = {w[:5] for w in re.findall(r"[a-z]{4,}", question.lower())}
    for p in passages:
        text = in_digits(digits(p))
        title = {w[:5] for w in re.findall(r"[a-z]{4,}", _SENTENCES.split(text)[0].lower())}
        held = {(int(n), unit.lower()) for n, unit in re.findall(rf"\b(?:has|have|with|of|takes|lasts|on|over)\s+(\d{{1,2}})\s+{_SESSIONS}(?:s|es)\b", text, re.I)}
        base = {int(n) for n in re.findall(r"\b(?:it|and|course|class|workshop|training)\s+costs?\s+(\d+)\s*rupees(?!\s*(?:an?|per|each|every|for\s+(?:an?|each|every))\b)", text, re.I)}
        if len(held) != 1 or len(base) != 1 or not asked & title:
            continue
        (n, unit), whole = next(iter(held)), next(iter(base))
        if re.search(rf"\b(?:1|one|an?|each|every|per|single)\s+(?:single\s+)?{unit}\b(?!\s+(?:course|class|school))", in_digits(question), re.I):
            return [f"{whole} rupees for {n} {unit}s are {whole / n:g} rupees for one {unit}."] if re.search(r"\bwithout\b", question, re.I) or not re.search(r"\bwith\b|\band\b", question, re.I) else []
        extra = [(thing.lower(), int(price)) for thing, price in re.findall(rf"\b([a-z]{{3,}})(?:\s+for\s+(?:it|them))?\s+(?:costs?\s+|is\s+|are\s+)?(\d+)\s*rupees\s+(?:an?|per|each|every|for\s+(?:each|every))\s+{unit}\b", text, re.I)]
        named = [(thing, price) for thing, price in extra if re.search(rf"\b{re.escape(thing.rstrip('s'))}", question, re.I)]
        if len(named) == 1 and re.search(rf"\bwith\s+(?:the\s+|all\s+(?:the\s+)?)?{re.escape(named[0][0].rstrip('s'))}|\band\b|\bincluding\b", question, re.I) and not re.search(r"\b\d+\b", in_digits(question)):
            thing, price = named[0]
            return [f"{whole} rupees, and {n} times {price} rupees for the {thing}, which is {n * price} rupees, are {whole + n * price} rupees."]
    return None


def first_hours_at_one_price(question: str, passages: Sequence[str]) -> Optional[List[str]]:
    """ "What does the kitchen cost for five hours?", when it is 750 rupees for the first two hours and 280 for each hour after that. None: no such rule. Nothing: more is asked than it says."""
    if not _COSTS.search(question):
        return None
    for p in passages:
        text = in_digits(digits(p))
        rule = re.search(r"\b(\d+)\s*rupees\s+for\s+the\s+first\s+(\d{1,2})\s+(hour|day|week|month|night|page)s\b[^.]*?\b(\d+)\s*rupees\s+(?:for\s+)?(?:each|every|an?|per)\s+(?:further\s+|more\s+|additional\s+|other\s+|extra\s+)?\3\b", text, re.I)
        if not rule:
            continue
        start, k, unit, each = int(rule[1]), int(rule[2]), rule[3].lower(), int(rule[4])
        asked = [int(n) for n in re.findall(rf"\b(\d{{1,3}})\s+{unit}s?\b", in_digits(question), re.I)]
        things = {w[:5] for w in re.findall(r"[a-z]{4,}", question.lower())}
        if len(asked) != 1 or not things & {w[:5] for w in re.findall(r"[a-z]{4,}", _SENTENCES.split(text)[0].lower())}:
            return [] if asked else None
        if re.search(r"\b(?:if|and|with|cancel\w*|late|lost|broken|dirty|altogether|plus)\b", question, re.I):
            return []
        n = asked[0]
        return [f"The first {k} {unit}s are {start} rupees" + (f", and {n - k} more at {each} rupees {'is' if n - k == 1 else 'are'} {(n - k) * each} rupees, together {start + (n - k) * each} rupees." if n > k else ", so that is the price.")]
    return None


def deposit_in_rents(question: str, passages: Sequence[str]) -> List[str]:
    """ "How much is the deposit for a room of my own?", when a room of one's own is 5,400 rupees a month and the deposit two months' rent."""
    if not re.search(r"\bdeposit\b", question, re.I) or not (_COSTS.search(question) or re.search(r"\bhigh\b|\bbig\b|\blarge\b", question, re.I)):
        return []
    for p in passages:
        text = in_digits(digits(p))
        rents = re.search(r"\bdeposit\s+(?:is|of|comes\s+to|equals)\s+(\d{1,2})\s+months?(?:'s?)?\s+(?:rent|fee|fees)\b|\bdeposit\b[^.]{0,20}?\b(\d{1,2})\s+monthly\s+(?:rents|fees)\b", text, re.I)
        if not rents:
            continue
        n = int(rents[1] or rents[2])
        prices: List[Tuple[str, int]] = []
        for s in _SENTENCES.split(text):
            if re.search(r"\brupees\s+(?:a|per|each|1)\s+month\b", s, re.I):
                prices += [(part, int(hit[1])) for part in re.split(r",\s*(?:and\s+)?|;\s*|\band\b", s) if (hit := re.search(r"\b(\d{3,6})\s*rupees\b", part))]
        asked = {w[:5] for w in re.findall(r"[a-z]{3,}", question.lower())} - {"depos", "month", "room", "the", "what", "pay", "how", "much", "for", "toget", "first", "and", "when", "move", "into"}
        fits = [(len(asked & {w[:5] for w in re.findall(r"[a-z]{3,}", part.lower())}), price) for part, price in prices]
        best = max((k for k, _ in fits), default=0)
        mine = [price for k, price in fits if k == best] if best or len(fits) == 1 else []
        if len(mine) != 1:
            return []
        line = f"The deposit is {n} times {mine[0]} rupees, which is {n * mine[0]} rupees"
        if re.search(r"\bfirst\s+(?:month|rent)\b|\bmove\s+in\b[^?]*\b(?:altogether|together|total|in\s+all)\b", question, re.I):
            return [f"{line}, and with the first month of {mine[0]} rupees that is {(n + 1) * mine[0]} rupees."]
        long = re.search(r"\bfor\s+(\d{1,2})\s+months\b", in_digits(question), re.I)
        if long and re.search(r"\b(?:with|and|plus|including)\s+(?:the\s+|a\s+)?deposit\b", question, re.I):
            return [f"{line}, and with {long[1]} months of {mine[0]} rupees that is {(n + int(long[1])) * mine[0]} rupees."]
        return [f"{line}."]
    return []


def by_time(question: str, passages: Sequence[str], others: Callable[[str], List[str]]) -> List[str]:
    """These rules first, and `others` where they have nothing to say."""
    question = _all_of_us(question)
    if re.search(r"\b(?:renewed|extended|prolonged)\b", question, re.I):  # for how long it was then, the model has to work out first
        return []
    free = first_free(question, passages)
    if free is not None:
        return free
    for rule in (all_evenings, first_hours_at_one_price):
        said = rule(question, passages)
        if said is not None:
            return said
    if said := rules_before(question, passages):
        return said
    own = _and_the_deposit(question, capped(deposit_in_rents(question, passages) or for_a_longer_time(question, passages) or by_amount(question, [s for p in passages for s in _SENTENCES.split(p)]) or others(question) or one_more_rule(question, passages), passages), passages)
    return [line for line in own if not leaves_something_out(question, line, passages)]


def _all_of_us(question: str) -> str:
    """ "Two friends and I, we all study here" are three students, and "my three friends and I" four people."""
    friends = r"(?:my\s+)?(\d{1,2})\s+(?:good\s+|other\s+)?(?:friends|classmates|colleagues|roommates|flatmates)"
    text = in_digits(question)
    found = re.search(rf"\b{friends}\s+and\s+(?:i|me|myself)\b|\b(?:i|me|myself)\s+and\s+{friends}\b", text, re.I)
    if not found or re.search(r"\b(?:don't|do\s+not|doesn't|aren't|are\s+not|not\s+students?|isn't|only\s+(?:i|one)|guests?|visitors?)\b", text, re.I):
        return question
    n, all_study = int(found[1] or found[2]) + 1, re.search(r"\b(?:we|all\s+of\s+us)\s+(?:all\s+|both\s+)?(?:study\b|are\s+(?:all\s+)?students\b)|\bwe're\s+(?:all\s+)?students\b", text, re.I)
    if all_study:
        text = text[:all_study.start()] + " " + text[all_study.end():]
        found = re.search(rf"\b{friends}\s+and\s+(?:i|me|myself)\b|\b(?:i|me|myself)\s+and\s+{friends}\b", text, re.I)
    return text[:found.start()] + f"{n} {'students' if all_study else 'people'}" + text[found.end():] if found else question


def _and_the_deposit(question: str, said: List[str], passages: Sequence[str]) -> List[str]:
    """ "What does a bed cost for three months with the deposit?": the deposit belongs to the sum."""
    if not re.search(r"\b(?:with|and|plus|including)\s+(?:the\s+|a\s+)?deposit\b", question, re.I) or len(said) != 1 or "deposit" in said[0]:
        return said
    own, paid = re.search(r"(\d+) rupees\.$", said[0]), {int(n) for p in passages for m in re.finditer(r"\bdeposit\s+(?:of|is)\s+(\d+)\s*rupees|(\d+)\s*rupees\s+(?:as\s+)?(?:a\s+)?deposit\b", digits(p), re.I) for n in m.groups() if n}
    if not own or len(paid) != 1:
        return []
    return [f"{said[0][:-1]}, and with the deposit of {min(paid)} rupees together {int(own[1]) + min(paid)} rupees."]
