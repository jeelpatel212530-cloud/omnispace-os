"""
What the documents say about prices and limits, read as a list: "milk for 58 rupees a litre, eggs for 7 rupees each" are two things with a price of their own.
A small model reads such a sentence well and then works out the wrong sum, so the program does the sum where it is sure what is meant, and says nothing where
it is not. backend/assistant_model.py asks it after backend/quantities.py, which knows the more special ways to write a price.
"""

from __future__ import annotations

import re
from typing import Dict, FrozenSet, List, NamedTuple, Sequence, Tuple

from backend.quantities import _MONTHS, _ONLY_IF, _PRICE, digits, in_digits

_WHO = {
    "student": r"students?|i\s+study|enrolled|scholars?", "member": r"members?", "farmer": r"farmers?", "guest": r"guests?|visitors?|outsiders?|(?:people|somebody|someone|anyone)\s+from\s+outside",
    "other": r"others?|everybody\s+else|everyone\s+else|other\s+people|non-?members?", "teacher": r"teachers?|staff|professors?|employees?", "child": r"child(?:ren)?|kids?", "adult": r"adults?", "pensioner": r"pensioners?|seniors?|retired",
}
_WHO_IS = re.compile("|".join(f"(?P<{who}>\\b(?:{words})\\b)" for who, words in _WHO.items()), re.I)
_NO_THING = frozenset(
    "the and for are was were with without from into onto over under each every per any all some more most less than that this these those they them their your you our out its his her has have had will would shall "
    "can could may might must does did not one two cost costs costing price prices pay pays paid fee fees charge charges charged rupee rupees sell sells sold selling shop get gets take takes taking taken bring brings need needs "
    "lend lent lends rent rents rented hire buy buys free another extra other further additional only also just about what when where which who how much many please altogether together total open day week month year hour night "
    "minute person people student students member members farmer farmers guest guests visitor visitors others teacher teachers children adult adults want like make made there here then after before until order ordering".split())
_STOPS = frozenset("cost costs for in at on with without if as and or when what will would do does to me us from this that is are please be be? was by per each every a an the i we they you who where how come comes together altogether during".split())
_PRICED = re.compile(r"(\d+(?:\.\d+)?)\s*rupees(?:\s+(?:more\s+|extra\s+)?(?:an?|per|each|for\s+(?:an?|each|every|one))\s+(?:single\s+)?([a-z]+)|\s+(each|apiece))?")
_NOT_A_PRICE = re.compile(r"\b(?:wins?|won|prizes?|deposit|scholarships?|grants?|earns?|paid|get|receives?|insur\w+|budget|refund\w*|until|above|over|below|under|orders?|more\s+than|less\s+than|from\s+\d+\s*rupees|discount|up\s+to)\b", re.I)
_WHAT_WILL_IT_BE = re.compile(r"\bwhat\s+(?:will|would|does|do|is|'s)\s+(?:that|it|this|i|we)\s+(?:be|come\s+to|owe|make|cost)\b|\bhow\s+much\b", re.I)


def _stem(word: str) -> str:
    word = {"exam": "examination", "exams": "examination", "bike": "bicycle", "bikes": "bicycle", "photo": "photograph", "photos": "photograph"}.get(word, word)
    return re.sub(r"(?:(?<=[sxz])es|(?<=ch)es|(?<=sh)es|(?<=[^s])s)$", "", re.sub(r"ies$", "y", word))


def _things(text: str) -> FrozenSet[str]:
    return frozenset(_stem(w) for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in _NO_THING and _stem(w) not in _NO_THING)


class Price(NamedTuple):
    thing: FrozenSet[str]
    rupees: float
    unit: str  # "litre" for "58 rupees a litre", "" when it is for the whole thing
    who: str  # "student" for "90 rupees for students", "" when it is for everybody


def price_list(sources: Sequence[str]) -> List[Price]:
    """Every price in these sentences with what it is for. A price whose thing is not clear is left out."""
    found: List[Price] = []
    before: FrozenSet[str] = frozenset()
    for sentence in dict.fromkeys(s.strip() for s in sources):
        text = digits(sentence).lower()
        subject: FrozenSet[str] = frozenset()
        for clause in re.split(r"[,;:]\s+|\s+(?:and|but|while|plus)\s+", text):
            priced = list(_PRICED.finditer(clause))
            own = _things(clause[: priced[0].start()] if priced else clause)
            if len(priced) == 1 and not _NOT_A_PRICE.search(clause):
                price = priced[0]
                who = _WHO_IS.search(clause)
                thing = own or subject or (before if re.match(r"\s*(?:it|they|this|that)\b", text) else frozenset())
                found.append(Price(thing or _things(clause[price.end():]), float(price[1]), _stem(price[2] or ""), str(who.lastgroup) if who else ""))
            subject = subject or own
        before = _things(text) or before
    return [p for p in found if p.thing]


def _asker(question: str) -> str:
    """Who pays: "as a student", "for members"."""
    who = [m.lastgroup or "" for m in _WHO_IS.finditer(question)]
    return who[0] if len(set(who)) == 1 else ""


def _the_price(wanted: FrozenSet[str], prices: Sequence[Price], who: str) -> List[Price]:
    """The one price that this thing has for this person, or nothing when it could be several."""
    best = max((len(p.thing & wanted) for p in prices), default=0)
    some = [p for p in prices if best and len(p.thing & wanted) == best]
    some = [p for p in some if p.who == who] or [p for p in some if not p.who] or ([] if who else some)
    return some[:1] if len({(p.rupees, p.unit) for p in some}) == 1 else []


def _wanted(question: str) -> List[Tuple[int, List[str]]]:
    """ "4 soil tests" and "6 litres of milk": how many, and the words that say of what."""
    found = []
    for m in re.finditer(r"(?<![\d:.,])(\d{1,3})\s+((?:[a-z-]+\s+){0,5}[a-z-]+)", re.sub(r"\ba\s+dozen\b", "12", in_digits(question).lower())):
        words = []
        for w in m[2].split():
            if w in _STOPS:
                break
            words.append(w)
        if words and int(m[1]) > 1 and words[0] not in _MONTHS:
            found.append((int(m[1]), words))
    return found


def priced(question: str, sources: Sequence[str]) -> List[str]:
    """What some of a thing cost: "6 litres of milk" at 58 rupees a litre. Only when one thing is asked for."""
    asks = question.lower()
    if not (_PRICE.search(question) or _WHAT_WILL_IT_BE.search(question)) or re.search(r"\b(?:back|refund\w*|late|cheaper|save|saves|difference|earn|win|share|split|with|plus|including)\b", asks):  # what comes with it has a price of its own
        return []
    usable = [s for s in sources if _ONLY_IF.search(question) or not _ONLY_IF.search(s)]
    prices, who, wanted = price_list(usable), _asker(asks), _wanted(question)
    wanted = [(n, words) for n, words in wanted if not (re.match(r"(?:people|persons|students?|friends?|guests?|members?|minutes?|hours?|days?|weeks?|months?|years?|percent|rupees?|am|pm|o'clock|of)$", words[0]))]
    if len(wanted) != 1:
        return []
    n, words = wanted[0]
    price = _the_price(_things(" ".join(words)), prices, who)
    if not price or price[0].unit and price[0].unit not in {_stem(w) for w in words} | {"person", "piece", "student", "head", "item", "one"}:
        return []
    p = price[0]
    if any(re.search(rf"\b{n}\b", re.sub(r"\ba\s+dozen\b", "12", in_digits(s).lower())) and _things(s) & p.thing and "rupees" in s for s in usable):  # "a dozen eggs cost 84 rupees"
        return []
    off, text = _discount(p, asks, sources, who)
    return [f"{n} times {p.rupees:g} rupees is {n * p.rupees:g} rupees{text.format(n=n * p.rupees, left=n * p.rupees * (1 - off)) if off else ''}."]


def brought_back_dirty(question: str, sources: Sequence[str]) -> List[str]:
    """ "I brought two costumes back dirty", when "the cleaning costs 140 rupees for each costume"."""
    if not re.search(r"\b(?:dirty|unwashed|stained|muddy|not\s+(?:washed|clean(?:ed)?)|(?:un|with)out\s+(?:washing|cleaning))\b", question, re.I):
        return []
    many = {words[0]: n for n, words in _wanted(question) if words}
    for s in sources:
        each = re.search(r"\b(?:clean\w*|wash\w*)\b[^.;]*?\b(\d+)\s*rupees\s+(?:for\s+(?:each|every|an?)|per|an?|each)\s+([a-z]+)", digits(s).lower())
        n = next((int(n) for word, n in many.items() if each and _stem(word) == _stem(each[2])), 0)
        if each and n > 1:
            return [f"{n} times {each[1]} rupees is {n * int(each[1])} rupees."]
    return []


def _discount(p: Price, asks: str, sources: Sequence[str], who: str) -> Tuple[float, str]:
    """ "Students get 10 percent off everything except honey": for a student who asks, and for nobody else."""
    if p.who or not who or re.search(r"\bwithout\b", asks):
        return 0.0, ""
    for s in sources:
        less = re.search(r"\b(\d{1,2})\s*(?:percent|%)\s+(?:off|less|cheaper|discount)", digits(s), re.I)
        if less and re.search(rf"\b(?:{_WHO[who]})\b", s, re.I):
            but = re.search(r"\b(?:except|but\s+not|not\s+on|not\s+for)\b(.*)", s, re.I)
            if but and _things(but[1]) & p.thing:
                return 0.0, ""
            return int(less[1]) / 100, f" before the discount, and {{left:g}} rupees with {less[1]} percent off for {who}s"
    return 0.0, ""


def half_for(question: str, sources: Sequence[str]) -> List[str]:
    """ "Students pay half for the check-up", when the price of the check-up stands in another sentence."""
    who = _asker(question.lower())
    for s in sources if who and _PRICE.search(question) else []:
        half = re.search(rf"\b(?:{_WHO[who]})\b[^.;\d]*\b(half|a\s+third|a\s+quarter)\b(?!\s+(?:less|an?\s+hour|off))(?:\s+(?:of\s+)?(?:the\s+)?price)?([^.;]*)", s, re.I)
        if half and "rupees" not in s and (price := _the_price(_things(question) & (_things(half[2]) or _things(question)), [p for p in price_list(sources) if not p.who], "")):
            share = {"half": 2, "third": 3, "quarter": 4}[half[1].lower().split()[-1]]
            return [f"{half[1].capitalize()} of {price[0].rupees:g} rupees is {price[0].rupees / share:g} rupees."]
    return []


def apart(question: str, sources: Sequence[str]) -> List[str]:
    """ "How much more does a farmer pay for a soil test than a student?": two prices for the same thing."""
    asks = question.lower()
    if not re.search(r"\bhow\s+much\s+(?:more|less|cheaper|dearer|is\s+the\s+difference)\b|\bdifference\b|\bhow\s+much\s+(?:money\s+)?do(?:es)?\s+\w+\s+save\b", asks):
        return []
    who = list(dict.fromkeys(m.lastgroup or "" for m in _WHO_IS.finditer(asks)))
    prices = price_list(sources)
    for one in prices:
        for other in prices:
            if one.rupees > other.rupees and one.thing == other.thing and one.who != other.who and {one.who, other.who} <= {*who, "", "other"} and one.thing & _things(asks) and len({(p.rupees) for p in prices if p.thing == one.thing}) == 2:
                return [f"Between {one.rupees:g} rupees and {other.rupees:g} rupees there is a difference of {one.rupees - other.rupees:g} rupees."]
    return []


def for_so_much(question: str, sources: Sequence[str]) -> List[str]:
    """ "How many eggs can I buy with 70 rupees?" """
    asks = in_digits(question).lower()
    hit = re.search(r"\bhow\s+many\s+((?:[a-z]+\s+){0,3}?[a-z]+)\s+(?:can|could|do|would|will)\s+(?:i|we|you|one)\s+(?:buy|get|afford|have|order)\b[^.?]*?\b(\d+)\s*rupees\b", digits(asks))
    price = _the_price(_things(hit[1]), price_list([s for s in sources if not _ONLY_IF.search(s)]), _asker(asks)) if hit else []
    if not hit or not price or price[0].rupees <= 0 or int(hit[2]) < price[0].rupees:
        return []
    n, each = int(int(hit[2]) // price[0].rupees), price[0].rupees
    left = int(hit[2]) - n * each
    return [f"{hit[2]} rupees are enough for {n}, because {n} times {each:g} rupees is {n * each:g} rupees{f', and {left:g} rupees are left' if left else ''}."]


_DAY = rf"(\d{{1,2}})\s+({'|'.join(_MONTHS)})\b"


def _fee_beside(sources: Sequence[str], rule: str) -> "set[float]":
    """The price or the fee that stands closest to a sentence: two documents can each name a fee, and the sentences of one document come one after the other."""
    found = [(k, {float(n) for n in re.findall(r"\b(?:price|fee)\s+(?:of|is)\s+(\d+)\s*rupees\b|\bcosts\s+(\d+)\s*rupees\b", digits(other).lower()) for n in n if n}) for k, other in enumerate(sources)]
    there = [(k, prices) for k, prices in found if prices]
    places = [k for k, other in enumerate(sources) if other == rule or rule.endswith(other) or other.endswith(rule)]
    if not there or not places:
        return set()
    return min(there, key=lambda one: min(abs(one[0] - k) + (0.5 if one[0] > k else 0) for k in places))[1]


def given_back(question: str, sources: Sequence[str]) -> List[str]:
    """ "Until 15 February you get 60 percent back", for somebody who withdraws on the 12th from something for 2,950 rupees."""
    asked = re.search(_DAY, question.lower()) or (m := re.search(rf"\b({'|'.join(_MONTHS)})\s+(\d{{1,2}})\b", question.lower())) and re.search(_DAY, f"{m[2]} {m[1]}")
    if not asked or not re.search(r"\b(?:back|refund\w*|withdraw\w*|cancel\w*|return\w*)\b", question, re.I):
        return []
    months = list(_MONTHS)
    day = months.index(asked[2]), int(asked[1])
    for s in sources:
        rule = re.search(rf"\b(?:until|till|before|by|up\s+to)\s+(?:the\s+)?{_DAY}[^.;]*?\b(\d{{1,3}})\s*(?:percent|%)[^.;]*\b(?:back|refund\w*|returned)\b", digits(s).lower())
        last = (months.index(rule[2]), int(rule[1])) if rule else None
        if rule and last and abs(last[0] - day[0]) <= 6 and day <= last:
            whole = {p.rupees for p in price_list(sources) if not p.unit and p.rupees > 1}
            named = _fee_beside(sources, s)  # and not "pay 1,500 rupees by 29 January"
            if len(named) == 1 or len(whole) == 1:
                price = named.pop() if len(named) == 1 else whole.pop()
                return [f"{rule[3]} percent of {price:g} rupees are {price * int(rule[3]) / 100:g} rupees."]
        # "Who cancels by 20 May gets everything back except 500 rupees"
        most = re.search(rf"\b(?:until|till|before|by|up\s+to)\s+(?:the\s+)?{_DAY}[^.;]*?\b(?:everything|all|(?:the\s+)?(?:whole|full)\s+\w+)\b[^.;]*?\b(?:except|but|minus|less|apart\s+from)\s+(?:for\s+)?(\d+)\s*rupees", digits(s).lower())
        last = (months.index(most[2]), int(most[1])) if most else None
        if most and last and abs(last[0] - day[0]) <= 6 and day <= last:
            named = _fee_beside(sources, s)
            if len(named) == 1 and (price := named.pop()) > int(most[3]):
                return [f"{price:g} rupees minus {most[3]} rupees are {price - int(most[3]):g} rupees."]
    return []


_NEEDED = r"(?:at\s+least|(?:a\s+)?minimum(?:\s+of)?|no\s+(?:less|fewer)\s+than|not\s+(?:less|fewer)\s+than|(?:you|students?|everybody|who(?:ever)?)\s+(?:\w+\s+)?needs?)"
_ALLOWED = r"(?:at\s+most|up\s+to|no\s+more\s+than|not\s+(?:have\s+|take\s+|bring\s+|be\s+)?more\s+than|(?:a\s+)?maximum(?:\s+of)?)"
_AGE = re.compile(r"\b(?:i'?\s?a?m|(?:he|she|who|brother|sister|son|daughter|friend|child|kid)(?:'s|\s+is)|aged?)\s+(?:only\s+|just\s+|already\s+|still\s+)?(\d{1,2})\b(?!\s*(?:%|percent|minutes?|hours?|days?|weeks?|months?|metres?|cm|kilos?|kg|credits?|st|nd|rd|th|:))", re.I)
_OLD_ENOUGH = re.compile(r"\bat\s+least\s+(\d{1,2})\s+years\b|\b(?:from|over|above)\s+(?:the\s+age\s+of\s+)?(\d{1,2})(?:\s+years)?\s*(?:old|of\s+age|on(?:wards)?|up)?\b(?=[^.]*\b(?:age|old|years)\b)|\b(?:under|below)\s+(\d{1,2})s?\b(?!\s*(?:rupees|percent|minutes))", re.I)


def limits_of_things(question: str, sources: Sequence[str]) -> List[str]:
    """ "350 grams", when "at least 500 grams" are needed; "I'm 17", when one has to be 18: the limits that have none of the usual units."""
    text = in_digits(question)
    if age := _AGE.search(text):
        for s in sources:
            if rule := _OLD_ENOUGH.search(in_digits(s)):
                years, limit = int(age[1]), int(rule[1] or rule[2] or rule[3])
                if rule[3]:  # "children under 12 only with an adult"
                    return [f"{years} is {'under' if years < limit else 'not under'} {limit}, so what is said for that age {'counts' if years < limit else 'does not count'} here."]
                return [f"{years} years is {'less than' if years < limit else 'not less than'} {limit} years, so that is {'not old enough for that' if years < limit else 'old enough'}."]
    for n, words in _wanted(text):
        nouns = [_stem(w) for w in words[:3] if len(w) > 3]
        for s in sources if nouns else []:
            for kind, pattern in (("least", _NEEDED), ("most", _ALLOWED)):
                one = re.search(r"\b(?:can|may)\s+(?:only\s+)?(?:have|take|book|rent|borrow|use|bring|enter|keep)\s+(?:only\s+|just\s+)?(?:one|1|a\s+single)\s+((?:[a-z]+\s+)?[a-z]+)", s.lower()) if kind == "most" else None
                if one and nouns[-1] in {_stem(w) for w in one[1].split()}:  # "Every student can have one table"
                    return [f"{n} is more than 1 {next(w for w in one[1].split() if _stem(w) == nouns[-1])}, so that is over the limit."]
                for rule in re.finditer(rf"\b{pattern}\s+(\d+)\s+((?:[a-z]+\s+)?(?:[a-z]+\s+)?[a-z]+)", digits(in_digits(s)).lower()):
                    limit = int(rule[1])
                    named = {_stem(w) for w in rule[2].split()}
                    if nouns[-1] not in named and nouns[0] not in named or n == limit or re.search(r"\b(?:minute|hour|day|week|month|year|percent|rupee)\b", nouns[0]):
                        continue
                    thing = next(w for w in rule[2].split() if _stem(w) in nouns)
                    more = n > limit
                    so = ("enough" if more else "not enough") if kind == "least" else ("over the limit" if more else "within the limit")
                    return [f"{n} is {'more' if more else 'less'} than {limit} {thing}, so that is {so}."]
    return []


def longer(question: str, sources: Sequence[str]) -> List[str]:
    """ "How many weeks do I have with the extension?": 16 weeks, and "the time can be made longer once, by 4 weeks"."""
    if not re.search(r"\b(?:exten\w+|longer|prolong\w*|more\s+time)\b", question, re.I) or not re.search(r"\bhow\s+(?:many|long|much)\b|\baltogether\b|\btotal\b", question, re.I):
        return []
    for s in sources:
        by = re.search(r"\b(?:longer|extended|prolonged|extension|renewed)\b[^.;]*?\b(?:by|of|for)\s+(?:another\s+)?(\d{1,3})\s+(minutes?|hours?|days?|weeks?|months?)\b", in_digits(s), re.I)
        unit = by[2].rstrip("s").lower() if by else ""
        first: Dict[int, None] = {}
        for other in sources if by else []:
            if other != s:
                first.update({int(m): None for m in re.findall(rf"\b(?:within|for|in|takes?|lasts?|have|lent\s+for|of)\s+(?:up\s+to\s+)?(\d{{1,3}})\s+{unit}s?\b", in_digits(other), re.I)})
        if by and len(first) == 1:
            n = next(iter(first))
            return [f"{n} {unit}s and {by[1]} more are {n + int(by[1])} {unit}s."]
    return []


def beds(question: str, sources: Sequence[str]) -> List[str]:
    """ "How many people can sleep there?", when there are "9 double rooms"."""
    if not re.search(r"\bhow\s+many\b[^.?]*\b(?:sleep|stay|people|students|guests|beds)\b", question, re.I):
        return []
    for s in sources:
        rooms = [(int(n), {"single": 1, "double": 2, "twin": 2, "triple": 3}[kind.lower()], kind.lower()) for n, kind in re.findall(r"\b(\d{1,3})\s+(single|double|twin|triple)\s+(?:bed)?rooms?\b", in_digits(s), re.I)]
        rooms += [(int(n), int(each), f"{each}-bed") for n, each in re.findall(r"\b(\d{1,3})\s+rooms?\s+(?:with|for|of)\s+(\d{1,2})\s+(?:beds|people|persons|students)\b", in_digits(s), re.I)]
        if rooms:
            return [" and ".join(f"{n} {kind} rooms are for {n * each} people" for n, each, kind in rooms) + (f", together {sum(n * each for n, each, _ in rooms)}" if len(rooms) > 1 else "") + "."]
    return []


_DAYS_IN = {"day": 1, "week": 7, "month": 30, "year": 365}


def waited_long_enough(question: str, sources: Sequence[str]) -> List[str]:
    """ "I gave blood two months ago, may I again?", when men may every three months and women every four."""
    asks = in_digits(question.lower()).replace("last month", "1 month ago").replace("last week", "1 week ago")
    ago = re.search(r"\b(\d{1,3}|an?)\s+(day|week|month|year)s?\s+ago\b", asks)
    if not ago or not re.search(r"\b(?:again|another|once\s+more|already|(?:a\s+)?(?:second|next))\b", asks):
        return []
    passed = 1 if ago[1].startswith("a") else int(ago[1])
    me = re.search(r"\b(?:i'?m|i\s+am|as)\s+(?:a\s+|an\s+)?((?:[a-z]+\s+)?[a-z]+)\b", asks)
    who = {_stem(w).replace("women", "woman").replace("men", "man") for w in me[1].split()} if me else set()
    about = {_stem(w) for w in re.findall(r"[a-z]{4,}", asks)} - {"month", "week", "year", "again", "once", "more", "already"}
    for s in sources:
        rule = digits(in_digits(re.sub(r"\bonce\b", "just one time", s))).lower()
        found = [(m.start(), int(m[1] or 1), m[2]) for m in re.finditer(r"\bevery\s+(\d{1,3}\s+)?(day|week|month|year)s?\b", rule)]
        found += [(m.start(), int(m[1]), m[2]) for m in re.finditer(r"\b1\s+time\s+(?:in|within)\s+(\d{1,3})\s+(day|week|month|year)s?\b", rule)]
        if not found or not about & {_stem(w) for w in re.findall(r"[a-z]{4,}", rule)}:
            continue
        if len(found) > 1:  # one for men and another for women
            begin = 0
            mine = []
            for place, n, unit in sorted(found):
                if who & {_stem(w).replace("women", "woman").replace("men", "man") for w in re.findall(r"[a-z]{3,}", rule[begin:place])}:
                    mine.append((place, n, unit))
                begin = place
            found = mine
        if len(found) != 1:
            return []
        _, n, unit = found[0]
        short = passed * _DAYS_IN[ago[2]] < n * _DAYS_IN[unit]
        each = f"{n} {unit}{'' if n == 1 else 's'}"
        return [f"Only {passed} {ago[2]}{'' if passed == 1 else 's'} have passed, and {each} have to pass in between, so that is too early: not yet." if short else f"The {each} in between have passed, so that is long enough."]
    return []


def from_the_list(question: str, sources: Sequence[str]) -> List[str]:
    """All of it, for a question in English."""
    if re.search(r"\b(?:\d+|two|three|four|five|six|seven|eight|nine|ten|twelve|twenty)\s+of\s+(?:them|these|those|which)\b", question, re.I):  # "60 pages, ten of them in colour": two prices
        return []
    return given_back(question, sources) or brought_back_dirty(question, sources) or half_for(question, sources) or apart(question, sources) or for_so_much(question, sources) or priced(question, sources) or longer(question, sources) or beds(question, sources)
