"""
What a number in an answer stands for: "20 minutes" and "20 seconds" are not the same, and neither are 23:00 and 11 am. In the ten languages that
people ask the assistant in. backend/assistant_model.py checks a model's answer with it, and tests/assistant_exam.py marks one.
"""

from __future__ import annotations

import math
import re
import unicodedata
from calendar import monthrange
from datetime import date, timedelta
from typing import Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

_UNITS: Tuple[Tuple[str, str], ...] = (
    ("percent", r"%|per\s?cent\b|prozent\b|pour\s?cent\b|por\s?ciento\b|प्रतिशत|फ़ीसदी|फीसदी|टक्के|ટકા|சதவீத|சதவிகித|শতাংশ|parsent\b"),
    ("second", r"seconds?\b|secs?\b|sekunden?\b|secondes?\b|segundos?\b|सेकंड|सेकेंड|સેકન્ડ|વિપળ|விநாடி|நொடி|সেকেন্ড"),
    ("minute", r"minutes?\b|mins?\b|minuten?\b|minutos?\b|मिनट|मिनिट|મિનિટ|நிமிட|মিনিট|minat\b"),
    ("hour", r"hours?\b|hrs?\b|stunden?\b|heures?\b|horas?\b|घंट|घण्ट|तास|કલાક|மணி\s*நேர|ঘণ্টা|ঘন্টা|ghant[ae]\b"),
    ("clock", r"o'?clock\b|uhr\b|baje\b|बजे|बजकर|वाजत|वाजे|વાગ્ય|વાગે|மணி|টা(?:য়|র)?(?=[\s,.?!।]|$)"),
    ("day", r"(?:working\s?)?days?\b|(?:werk|arbeits)?tag(?:e|en|es)?\b|jours?\b|d[ií]as?\b|दिन|दिवस|દિવસ|நாட்கள|நாளை?\b|நாள்|দিন|কার্যদিবস|দিবস|din\b|dino[nm]?\b"),
    ("week", r"weeks?\b|wochen?\b|semaines?\b|semanas?\b|हफ़्?त|सप्ताह|आठवड|અઠવાડિય|வார|সপ্তাহ|haft[ae]\b"),
    ("month", r"months?\b|monat(?:e|en|s)?\b|mois\b|mes(?:es)?\b|महीन|माह|महिन|મહિન|மாத|মাস|mahin[ae]\b"),
    ("year", r"years?\b|jahr(?:e|en|es)?\b|ans?\b|années?\b|años?\b|साल|वर्ष|વર્ષ|ஆண்டு|வருட|বছর|saal\b"),
    ("watt", r"watts?\b|w\b|वॉट|वाट|વોટ|வாட்|ওয়াট"),
    ("kilogram", r"kilo(?:gram(?:me|m)?s?|s)?\b|kgs?\b|किलो(?:ग्राम)?|કિલો(?:ગ્રામ)?|கிலோ|কেজি|কিলো"),
    ("rupee", r"rupees?\b|rs\b\.?|inr\b|₹|rupien?\b|roupies?\b|rupias?\b|रुपय|रुपए|रुपये|रू|रु\b\.?|રૂપિય|રૂ\b\.?|ரூபாய|ரூ\b\.?|টাকা|রুপি|rupa(?:ye|y|iye|iya)\b|rupiya\b"),
    ("small money", r"pais[ea]\b|cents?\b|पैसे|पैसा|પૈસા|பைசா|পয়সা"),
    ("other money", r"dollars?\b|\$|euros?\b|€|pounds?\b|£|dólar(?:es)?\b|डॉलर|यूरो|ડોલર|டாலர்|ডলার"),
)
_COMPARED = {"percent": "percent", "minute": "minutes", "hour": "hours", "day": "days", "week": "weeks", "month": "months", "year": "years", "watt": "watts", "kilogram": "kilograms"}
_IN_SMALLER = {"week": (7, "day"), "day": (24, "hour"), "hour": (60, "minute"), "year": (12, "month"), "month": (30, "day")}
_ONE_OF = re.compile(r"\b(for|after|another|takes?|need|about|almost|nearly|over|within|of)\s+(?:about\s+|almost\s+|nearly\s+|over\s+)?(?:an?|the)\s+(?:whole\s+|full\s+|entire\s+)?(minute|hour|day|week|month|year)\b", re.I)
_BEFORE = {"₹": "rupee", "rs": "rupee", "inr": "rupee", "रु": "rupee", "રૂ": "rupee", "ரூ": "rupee", "$": "other money", "€": "other money", "£": "other money"}
_UNIT = re.compile("|".join(f"(?P<u{n}>{pattern})" for n, (_, pattern) in enumerate(_UNITS)), re.I)
_NUMBER = re.compile(r"(?P<before>₹|\$|€|£|\b(?:rs|inr)\b\.?|रु\.?|રૂ\.?|ரூ\.?)?\s*(?<![\w:.])(?P<n>\d+(?:\.\d+)?)(?!\d|[:.]\d)", re.I)
_BETWEEN = re.compile(r"[\s\u00a0-]*(?!(?:and|or|und|oder|et|ou|y|o|और|या|અને|per|a|for|in|at|to|bis|bei)\b)(?:[^\W\d_][\w\u0900-\u0dff]*[\s\u00a0-]+)?", re.I)


def digits(text: str) -> str:
    """Digits of every script as 0 to 9, and thousands without a sign between them: 1,250 and 1.250 and 1 250 are 1250."""
    text = "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c for c in text)
    return re.sub(r"(?<![\w.,])([1-9]\d{0,2}(?:([,.\u202f\u00a0 ])\d{2,3}(?!\d))*?([,.\u202f\u00a0 ])\d{3})(?![\d])", lambda m: re.sub(r"\D", "", m[1]), text)


def unit_at(text: str) -> str:
    """The unit that these words begin with, or nothing."""
    m = _UNIT.match(text)
    return _UNITS[int(next(name for name, hit in m.groupdict().items() if hit)[1:])][0] if m else ""


def quantities(text: str) -> List[Tuple[str, str]]:
    """Every number with its unit, which is "" where none is said. Times of day are left out."""
    text = digits(text)
    found = []
    for m in _NUMBER.finditer(text):
        rest = text[m.end():]
        unit = unit_at(rest.lstrip(" \u00a0-")) or unit_at(rest[_BETWEEN.match(rest).end():])  # type: ignore[union-attr]
        found.append((m["n"], unit or _BEFORE.get((m["before"] or "").lower().rstrip("."), "")))
    return found


_AT_MOST = r"(?:nobody\b[^.]*\b(?:later|longer)\s+than|(?:lent|kept|borrowed|loaned|stored|valid)\s+(?:out\s+)?for(?:\s+up\s+to)?|renewed\s+after|(?:in|within|during|for)\s+the\s+first|within|up\s+to|at\s+most|(?:no|not)\s+(?:more|longer|later)\s+than|maximum(?:\s+of)?|until|till|before|by|not\s+after)"
_AT_LEAST = r"(?:at\s+least|(?:a\s+)?minimum(?:\s+of)?|no\s+less\s+than|not\s+less\s+than)"


_AT_MOST_LATE = re.compile(r"\b(?:nobody|not|no)\b[^.]*\blater\b|\b(?:minutes?|hours?|days?|weeks?)\s+late\b", re.I)


def _so(sentence: str, limit: str, over: bool) -> str:
    """What the comparison means, where the sentence gives a limit: "in the first 15 days", "at least 75 percent"."""
    number = r"\s+(?:the\s+)?(?:first\s+)?" + re.escape(limit)
    text = digits(sentence)
    if re.search(r"(?:up\s+to|until|till|by|no\s+later\s+than|not\s+later\s+than)" + number + r"\s+(?:minutes?|hours?|days?|weeks?|months?)\s+(?:before|ahead|earlier|in\s+advance|prior)", text, re.I) and re.search(r"\b(?:cancel\w*|withdraw\w*|refund\w*|give\s+back|return\w*|postpon\w*)", text, re.I):
        return ", so that is early enough" if over else ", so that is too late"  # "free of charge up to 48 hours before"
    if re.search(_AT_MOST + number, text, re.I):
        return ", so that is over the limit" if over else ", so that is within the limit"
    if re.search(_AT_LEAST + number, text, re.I):
        return ", so that is enough" if over else ", so that is not enough"
    return ""


def _so_at(sentence: str, clock: str, later: bool) -> str:
    """The same for a time: "The last boat goes out at 17:20", "open from 10:15 to 17:45"."""
    end = rf"(?:\blast\b[^.]{{0,40}}\bat|\b(?:closes?|ends?|shuts?|stops?)\s+(?:\w+\s+){{0,2}}?at|\bfrom\s+\d\d?:\d\d\s+to|\bbetween\s+\d\d?:\d\d\s+and|\bopen\b[^.;]*\d\d?:\d\d\s+(?:to|until|till))\s+{clock}"
    begin = rf"(?:\b(?:opens?|starts?|begins?)\s+(?:\w+\s+){{0,2}}?at|\bfrom|\bbetween)\s+{clock}|\bopen\b[^.;]*?\b{clock}\s+(?:to|until|till)\s+\d"
    if later and re.search(end, sentence, re.I):
        return ", so that is too late"
    return ", so that is too early" if not later and re.search(begin, sentence, re.I) else _so(sentence, clock, later)


_SINCE = re.compile(r"\bago\b|\b(?:minutes?|hours?|days?|weeks?|months?)\s+(?:too\s+)?late\b", re.I)
_UNTIL = re.compile(r"\b(?:minutes?|hours?|days?|weeks?|months?)\s+(?:too\s+)?(?:early|before|ahead|in\s+advance)\b", re.I)
_BEFORE_IT = re.compile(r"\b\d+\s+(?:\w+\s+)?(?:minutes?|hours?|days?|weeks?|months?)\s+(?:before|ahead|earlier|in\s+advance|beforehand)\b", re.I)
_SINCE_IT = re.compile(r"\b\d+\s+(?:\w+\s+)?(?:minutes?|hours?|days?|weeks?|months?)\s+(?:after|late|later)\b", re.I)


def _stems(text: str) -> "set[str]":
    return {re.sub(r"(?<=[a-z]{3})(?:es|s)$", "", w) for w in re.findall(r"[a-z]{4,}", text.lower()) if not unit_at(w)}


def _the_one_meant(question: str, sentence: str, unit: str) -> str:
    """ "A camera is lent out for 4 days, a tripod for 9 days", for a question about the tripod: "A camera is lent out for 9 days", so that the right limit is taken."""
    parts = [p for p in re.split(r",\s+(?:and\s+)?|;\s+|\s+(?:and|but|while)\s+", sentence) if any(u == unit for _, u in quantities(p))]
    if len(parts) < 2:
        return sentence
    ours = [len(_stems(question) & _stems(p)) for p in parts]
    best = ours.index(max(ours))
    if not max(ours) or ours.count(max(ours)) > 1:
        return sentence
    theirs, first = next(n for n, u in quantities(parts[best]) if u == unit), next(n for n, u in quantities(parts[0]) if u == unit)
    return parts[best] if best == 0 or re.search(_AT_MOST + "|" + _AT_LEAST, parts[best], re.I) and not re.search(r"^\S+\s+\S+\s+for\b", parts[best]) else re.sub(rf"\b{re.escape(first)}\b", theirs, digits(parts[0]), count=1)


def compared(question: str, sources: Sequence[str]) -> List[str]:
    """
    "20 days is more than 15 days", for a question like "The term began 20 days ago, may I still change?". A small model takes 20 for less than 15 now
    and then. `sources`: sentences, the ones closest to the question first; the first with the same unit counts.
    """
    question = re.sub(r"\b(?:on|in|for|each|every)\s+(?:one|a\s+single|1)\s+(?:day|evening|week)\b(?=[^.?!]*\b(?:hours?|minutes?)\b|(?<=[a-z]))", " ", question, flags=re.I) if re.search(r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+(?:hours?|minutes?)\s+(?:on|in)\s+(?:one|a\s+single|1)\s+(?:day|week|evening)\b", question, re.I) else question  # "6 hours on one day": that is about 6 hours
    last = re.split(r"(?<=[.!])\s+", question.strip())[-1]
    if re.match(r"\W*how\s+(?:often|many\s+times)\b", last, re.I):
        return []
    question = re.sub(r"\bof\s+the\s+(?:day|week|month|year)\b", " ", question, flags=re.I)  # "the last run of the day" is no length of one day
    if re.match(r"\W*how\s+much\s+(?:is|are)\b", last, re.I) and not re.search(r"\bago\b|\bbefore\b|\bcancel\w*", question, re.I):
        return []
    if re.search(r"\b(?:what|how\s+much)\s+(?:does|do|would|will|is|are|must)\b[^?]*\b(?:costs?|pay|paid|price|rent|get|earn|owe|come\s+to)\b", last, re.I) and not re.search(r"\bago\b|\bbefore\b|\bafter\b|\bcancel\w*|\bless\s+than\b|\bmore\s+than\b|\balready\b", question, re.I):
        return []
    said, words = [], _ONE_OF.sub(r"\1 1 \2", re.sub(r"\bhalf\s+an\s+hour\b", "30 minutes", re.sub(r"\b(?:the|one)\s+day\s+before\b", "1 day before", in_digits(question), flags=re.I), flags=re.I))  # "for a month" is a length too, "a month" alone may be a price
    # "It began 40 minutes ago" is about what holds after the start, not about being there "20 minutes before the start"
    side = _BEFORE_IT if _SINCE.search(words) else _SINCE_IT if _UNTIL.search(words) else None
    sources = sorted(sources, key=lambda s: bool(side and side.search(digits(s))))
    if re.search(r"\b\d+\s+(?:minutes?|hours?)\s+(?:too\s+)?late\b", words, re.I):  # not how long a booking is, but how late one may be
        sources = sorted(sources, key=lambda s: not re.search(r"\blate\b", s, re.I))
    for n, unit in quantities(words):  # "three weeks ago" too
        if unit not in _COMPARED:
            continue
        if re.search(rf"\b{re.escape(n)}[\s-]+(?:year|month|week)s?[\s-]+old\b", words, re.I) and not any(re.search(r"\bold\b|\bage\b|\bolder\b|\byounger\b", s, re.I) for s in sources):  # how old somebody is, and no source speaks of that
            continue
        times, smaller = _IN_SMALLER.get(unit, (0, ""))
        if re.search(rf"(?<!\d){re.escape(n)}\s+{unit}s?\s+(?:too\s+)?(?:late|overdue)\b", words, re.I) and not any(re.search(r"\blater?\b", s, re.I) and _AT_MOST_LATE.search(s) for s in sources):
            continue  # "three days late" is not how long it was kept, so it is not within the 4 days
        for sentence in (_the_one_meant(question, s, unit if any(u == unit for _, u in quantities(s)) else smaller) for s in sources):  # the closest that speaks of weeks, or of days where three weeks were asked about
            called = unit if any(other == unit and float(m) != float(n) for m, other in quantities(sentence)) else smaller
            number = float(n) if called == unit else float(n) * times
            first = "" if called == unit else f"{n} {_COMPARED[unit] if n != '1' else unit} {'are' if n != '1' else 'is'} {number:g} {_COMPARED.get(called, '')}, and "
            theirs = [m for m, other in quantities(sentence) if called and other == called and float(m) != number]
            if theirs:
                said += [f"{first}{number:g} {_COMPARED[called]} is {'more' if number > float(m) else 'less'} than {m} {_COMPARED[called]}{_so(sentence, m, number > float(m))}." for m in dict.fromkeys(theirs)][:2]
                break
    return list(dict.fromkeys(said))[:3]


_OF_PEOPLE = re.compile(r"\b(?:we|there)\s+(?:are|will\s+be|would\s+be)\s+(?:only\s+|just\s+)?\d+\b|\b\d+\s+(?:of\s+us|people|persons|friends|students|members|players)\b", re.I)


_TIMES = {"once": 1, "twice": 2, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_NTH_TRY = re.compile(r"\b(second|third|fourth|fifth|2nd|3rd|4th|5th)\s+(?:try|attempt|chance|go|time)\b|\b(?:fail\w*|not\s+pass\w*|flunk\w*)\b[^.?!]*\b(twice|(?:two|three|four|2|3|4)\s+times)\b", re.I)


def attempts(question: str, sources: Sequence[str]) -> List[str]:
    """ "If I fail twice, is there a third try?", when an exam may be repeated once."""
    hit = _NTH_TRY.search(question)
    if not hit:
        return []
    failed = (hit[2] or "").lower().split(" ")[0]
    wanted = {"second": 2, "third": 3, "fourth": 4, "fifth": 5, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5}[hit[1].lower()] if hit[1] else (int(failed) if failed.isdigit() else _TIMES[failed]) + 1
    for s in sources:
        again = re.search(r"\b(?:repeated|retaken|resat|taken\s+again|repeat|retake|resit)\b[^.;]{0,40}?\b(?:(once|twice)|(one|two|three|\d)\s+(?:more\s+)?times?)\b", s, re.I)
        if again:
            word = (again[1] or again[2]).lower()
            most = 1 + (int(word) if word.isdigit() else _TIMES[word])
            if wanted > most:
                return [f"{wanted} tries are more than the {most} that there are, the first one and {most - 1} more, so that is over the limit."]
            return [f"{wanted} tries are within the {most} that there are, so that is within the limit."]
    return []


_PETS = re.compile(r"\b(?:cats?|dogs?|rabbits?|hamsters?|birds?|parrots?|guinea\s+pigs?|turtles?)\b", re.I)


def one_more(question: str, sources: Sequence[str]) -> List[str]:
    """ "I have eight books at home. May I take three more?", when nobody has more than ten."""
    text = in_digits(question)
    have = re.search(r"\b(?:have|got|borrowed|booked|sent|took|taken)\b[^.?!]{0,20}?\b(\d{1,3})\s+(?:[a-z]+\s+)?([a-z]{3,}?)s?\b", text, re.I)
    more = re.search(r"\b(\d{1,3}|another|one)\s+(?:more|other|further|additional)\b|\b(another)\b", text, re.I)
    if not have or not more:
        return []
    new = int(more[1]) if (more[1] or "").isdigit() else 1
    noun = have[2].lower()
    for s in sources:
        limit = re.search(rf"\b(\d{{1,3}})\s+(?:[a-z]+\s+)?{re.escape(noun)}s?\b", in_digits(s), re.I)
        if limit and re.search(r"\b(?:at\s+(?:a|the\s+same)\s+time|at\s+once|at\s+most|up\s+to|no\s+more\s+than|nobody|maximum|may\s+have|can\s+have|may\s+borrow|can\s+borrow)\b", s, re.I):
            both, most = int(have[1]) + new, int(limit[1])
            return [f"{have[1]} and {new} are {both}, and {both} is {'more' if both > most else 'not more'} than {most} {noun}s, so that is {'over' if both > most else 'within'} the limit."]
    return []


def counted(question: str, sources: Sequence[str]) -> List[str]:
    """ "All five of my devices", when "up to 4 devices" are allowed: a count without a unit against the first limit for things or people."""
    question = re.sub(r"\b\d{1,2}(?:\s*(?:am|pm|a\.m\.|p\.m\.)(?!\w)|(?:st|nd|rd|th)?\s+(?:of\s+)?(?:january|february|march|april|may|june|july|august|september|october|november|december)\b)", " ", question, flags=re.I)  # a time or a date is no count
    many = [int(n) for n, unit in quantities(re.sub(r"\ball\s+\d{1,2}\s+(?!of\b)[a-z]{3,}s\b", " ", in_digits(question), flags=re.I)) if not unit and n.isdigit() and 1 < int(n) < 10_000]  # not "all three prizes"
    if len(many) != 1:
        return []
    if re.search(r"\bhow\s+many\s+[a-z]{4,}s\b(?:\s+\w+){0,2}\s+(?:need|book|have\s+to|must|order|rent)\b", question, re.I):  # not whether they all fit into one
        return []
    if _PETS.search(question):  # "two cats", when there may be "one pet in a room"
        for sentence in sources:
            only = re.search(r"\b(\d+)\s+(?:registered\s+|small\s+)?(?:pets?|animals?)\b|\b(?:pets?|animals?)\b[^.]*\bat\s+most\s+(\d+)\b", in_digits(sentence), re.I)
            most = int(only[1] or only[2]) if only else 0
            if most and many[0] != most and re.search(rf"\b{many[0]}\s+(?:\w+\s+)?{_PETS.pattern}", in_digits(question), re.I):
                return [f"{many[0]} is {'more' if many[0] > most else 'less'} than {most} pet{'s' if most != 1 else ''}, so that is {'over' if many[0] > most else 'within'} the limit."]
    if _OF_PEOPLE.search(in_digits(question)):  # "We are three friends", when "a team has 4 to 7 members"
        for sentence in sources:
            for few, most, noun in re.findall(r"\b(\d+)\s*(?:to|-|–)\s*(\d+)\s+(members|people|persons|players|students|guests|participants)\b", digits(sentence), re.I):
                if int(few) <= many[0] <= int(most):
                    return [f"{many[0]} is within {few} to {most} {noun}, so that is within the limit."]
                return [f"{many[0]} is {'less' if many[0] < int(few) else 'more'} than {few if many[0] < int(few) else most} {noun}, so that is {'not enough' if many[0] < int(few) else 'over the limit'}."]
    for sentence in sources:  # "I have 20 pages", when it should be "between 8 and 15 pages"
        for few, most, noun in re.findall(r"(?:\bbetween\s+(?=\d+\s+and)|\b(?=\d+\s*(?:to|-|–)))(\d+)\s*(?:and|to|-|–)\s*(\d+)\s+([a-z]{3,})\b", digits(sentence), re.I):
            if not unit_at(noun) and re.search(rf"\b{many[0]}\s+(?:\w+\s+)?{re.escape(re.sub('s$', '', noun))}", in_digits(question), re.I):
                if int(few) <= many[0] <= int(most):
                    return [f"{many[0]} is within {few} to {most} {noun}, so that is within the limit."]
                return [f"{many[0]} is {'less' if many[0] < int(few) else 'more'} than {few if many[0] < int(few) else most} {noun}, so that is {'not enough' if many[0] < int(few) else 'over the limit'}."]
    for sentence in sources:
        for limit, noun in re.findall(rf"\b{_AT_MOST}\s+(\d+)\s+([a-z]{{3,}})", digits(sentence), re.I):
            if not unit_at(noun) and noun.lower() not in ("and", "the", "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december") and int(limit) != many[0]:
                asked = in_digits(question).lower()
                people = re.match(r"(?:people|persons|guests|visitors|members|students|players|children|participants)$", noun, re.I) and (_OF_PEOPLE.search(asked) or re.search(rf"\b{many[0]}\s+(?:[a-z]+\s+)?(?:people|persons|guests|visitors|members|students|players|children|friends|boys|girls|of\s+(?:us|them|my|our))\b|\b(?:group|team|party|class)\s+of\s+{many[0]}\b|\bwith\s+{many[0]}\b(?:\s+(?:more|others)\b|(?!\s+[a-z]))", asked))
                thing = re.search(rf"\b{many[0]}\s+(?:of\s+)?(?:my\s+|our\s+|the\s+)?(?:own\s+)?([a-z]{{3,}}s)\b", asked)
                if re.search(rf"\ball\s+(?:of\s+(?:the|my)\s+)?{many[0]}\b(?!\s+(?:days|hours|weeks|evenings))", asked):
                    people = True
                if thing and thing[1] not in ("points", "marks", "percent", "rupees", "kilos", "grams", "metres", "meters", "years", "times", "minutes", "hours", "days") and not re.search(rf"\b{re.escape(thing[1][:-1])}", " ".join(sources).lower()) and not re.match(r"(?:people|persons|guests|visitors|members|students|players|children|participants)$", noun, re.I):
                    people = True  # "five phones", when up to 4 devices are allowed, and no source speaks of phones
                if not people and not re.search(rf"\b{re.escape(re.sub('(?:es|s)$', '', noun.lower()))}", asked):  # "my son of 10" is no number of people, "59 points" neither
                    continue
                over = many[0] > int(limit)
                return [f"{many[0]} is {'more' if over else 'less'} than {limit} {noun}, so that is {'over' if over else 'within'} the limit."]
    return []


_WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_AHEAD = re.compile(r"\b\d+\s+(?:\w+\s+)?days?\s+(?:ahead|before|in\s+advance|earlier|beforehand)\b", re.I)


def days_ahead(question: str, today: str, sources: Sequence[str]) -> List[str]:
    """ "Can I book the studio for the day after tomorrow?", when bookings are made 5 days ahead: that is 2 days ahead. `question` in English, `today` as Monday."""
    rules = [s for s in sources if _AHEAD.search(digits(s))]
    asked = question.lower()
    if not rules or re.search(r"\b(?:leave|by\s+what\s+time|until\s+what\s+time|arrive|open|closed?)\b", asked) and not re.search(r"\b(?:cancel\w*|book\w*|reserv\w*|sign\s+up|regist\w*)\b", asked):  # somebody who leaves on Sunday cancels nothing
        return []
    said_today = re.search(r"\btoday\s+is\s+(?:a\s+)?(\w+day)\b|\bit\s+is\s+(\w+day)\b", asked)
    begin = (said_today[1] or said_today[2]) if said_today else today.lower()
    named = [d for d in _WEEK if re.search(rf"\b{d}s?\b", asked[said_today.end():] if said_today else asked)]
    if "day after tomorrow" in asked:
        name, n = "The day after tomorrow", 2
    elif re.search(r"\btomorrow\b", asked):
        name, n = "Tomorrow", 1
    elif re.search(r"\btoday\b|\btonight\b", asked) and not said_today:
        name, n = "Today", 0
    elif len(named) == 1 and begin in _WEEK:
        name, n = named[0].title(), (_WEEK.index(named[0]) - _WEEK.index(begin)) % 7 or 7
    else:
        return []
    return [f"{name} is {n} days ahead.", *compared(f"{n} days", rules[:1])]


_SAVES = re.compile(r"\b(?:save|saves|saving|cheaper|discount|sparen?|spare|billiger|günstiger|rabatt|économi\w*|moins\s+cher|réduction|ahorr\w*|más\s+barato|descuento|bach\w*|sasta|chhoot)\b|बच|सस्त|छूट|स्वस्त|બચ|સસ્ત|மிச்ச|குறைவ|সাশ্রয়|সস্তা", re.I)

_A_YEAR = re.compile(r"\b(?:year(?:s|ly)?|annual(?:ly)?|month(?:s|ly)|jahr\w*|jährlich\w*|monatlich\w*|année\w*|annuel\w*|par\s+an|par\s+mois|al\s+mes|al\s+año|im\s+monat|(?:a|per|each|every)\s+month|mensuel\w*|año|anual\w*|mensual\w*|sa+l(?:ana)?|mahin\w*)\b|साल|वार्षिक|वर्ष|महीन|महिन|વર્ષ|વાર્ષિક|મહિન|ஆண்டு|வருட|மாத|বছর|বার্ষিক|মাস", re.I)


def saved(question: str, sources: Sequence[str]) -> List[str]:
    """ "A lesson costs 380 rupees, ten lessons cost 3,500 rupees": what ten at once save, which a small model does not work out."""
    if not _SAVES.search(question):
        return []
    often = re.search(r"\b(\d{1,3})\s+times\b", in_digits(question), re.I)
    for sentence in sources if often and re.search(r"\b(?:card|pass|booklet)\b", question, re.I) else ():  # "Is the card cheaper if I climb 11 times?", when it is for 12
        both = re.search(r"\b(?:an?|one|single)\s+[a-z]+\s+costs?\s+(\d+)\s*rupees[^.;]*?\b(?:card|pass|booklet)\s+(?:for|with|of)\s+(\d{1,3})\s+[a-z]+\s+(?:costs?\s+)?(\d+)\s*rupees", digits(in_digits(sentence)), re.I)
        if both and int(often[1]) <= int(both[2]):  # type: ignore[index]
            alone, card = int(often[1]) * int(both[1]), int(both[3])  # type: ignore[index]
            return [f"{often[1]} times {both[1]} rupees is {alone} rupees, and the card costs {card} rupees: {'the card is cheaper by ' + str(alone - card) + ' rupees' if card < alone else 'without the card it is cheaper by ' + str(card - alone) + ' rupees' if card > alone else 'both are the same'}."]  # type: ignore[index]
    for sentence in sources:  # "520 rupees until 31 January and 700 rupees after that"
        early = re.search(r"(\d+)\s*rupees\s+(?:until|till|before|by|up\s+to)\b[^.;]*?\b(\d+)\s*rupees\s+(?:after|later|from\s+then|afterwards|on\s+the\s+day)", digits(sentence), re.I)
        if early and int(early[1]) < int(early[2]):
            return [f"{early[1]} rupees early is {int(early[2]) - int(early[1])} rupees less than {early[2]} rupees later."]
    for sentence in sources if _A_YEAR.search(question) else ():  # "380 rupees a month or 3,600 rupees a year"
        month, year = (re.search(rf"(\d+)\s*rupees\s+(?:an?|per|each|every)\s+{unit}\b", digits(sentence), re.I) for unit in ("month", "year"))
        if month and year and int(month[1]) * 12 != int(year[1]):
            twelve = int(month[1]) * 12
            return [f"12 months at {month[1]} rupees each are {twelve} rupees, and {year[1]} rupees a year is {abs(twelve - int(year[1]))} rupees {'less' if int(year[1]) < twelve else 'more'}."]
    for sentence in sources if not re.search(r"\bhalf\b", question, re.I) else ():
        text = quantities(in_digits(sentence))
        prices, counts = [float(n) for n, unit in text if unit == "rupee"], [float(n) for n, unit in text if not unit and 1 < float(n) < 1000]
        for one, n, together in ((p, n, q) for p in prices for n in counts for q in prices):
            if together < n * one < 2 * together and one < together:
                each = f" For each of the {n:g} that is {(n * one - together) / n:g} rupees." if re.search(r"\b(?:each|every\s+one|everybody|per\s+(?:person|head))\b", question, re.I) and n * one > together else ""
                return [f"{n:g} times {one:g} rupees is {n * one:g} rupees, and {together:g} rupees is {n * one - together:g} rupees less.{each}"]
    return []


_PRICE = re.compile(r"\b(?:costs?|price|pay|charged?|fees?|fine|how\s+much|owe|kosten?|kostet|zahlen?|bezahlen?|combien|coûte\w*|paye\w*|payer|cu[aá]nto|cuesta\w*|pag\w+|kitn[aei]|paise)\b|कितन|रुपय|पैसे|किती|કેટલ|રૂપિય|எவ்வளவு|কত|টাকা", re.I)


_HOW_LONG = re.compile(r"\bhow\s+(?:long|many\s+(?:hours|minutes|days|nights))\b|\b(?:duration|length|last|lasts|takes?)\b|\bwie\s+lange?\b|\bdauert?\b|\bcombien\s+de\s+temps\b|\bdure\w*|\bcu[aá]nto\s+(?:tiempo\s+)?dura\w*|\bkitni\s+der\b", re.I)


def lengths(sources: Sequence[str]) -> List[Tuple[str, str, int]]:
    """From when, to when, and how many minutes that is: "from 18:05 to 20:35", "begins at 05:45 and lasts until 07:30"."""
    found = []
    for sentence in sources:
        for h1, m1, h2, m2 in re.findall(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?:\s*(?:to|until|till|-|–)\s*|\s+and\s+(?:lasts|ends|goes\s+on|finishes|stops)\s+(?:until|till|at)\s+)([01]?\d|2[0-4]):([0-5]\d)(?![\d:])", sentence):
            minutes = (int(h2) * 60 + int(m2) - int(h1) * 60 - int(m1)) % (24 * 60)
            if minutes:
                found.append((f"{int(h1):02d}:{m1}", f"{int(h2):02d}:{m2}", minutes))
        for h1, m1, h2, m2 in re.findall(r"\b(?:meets|begins|starts|comes\s+together)\b[^.;,]*?\bat\s+([01]?\d|2[0-3]):([0-5]\d)\b[^.;,:]*?\buntil\s+([01]?\d|2[0-4]):([0-5]\d)(?![\d:])", sentence, re.I):  # "meets every Tuesday at 18:15 and works until 20:45"
            found.append((f"{int(h1):02d}:{m1}", f"{int(h2):02d}:{m2}", (int(h2) * 60 + int(m2) - int(h1) * 60 - int(m1)) % (24 * 60)))
        for h1, m1, h2, m2 in re.findall(r"\b(?:leaves?|departs?|sets?\s+off|starts?|goes|go)\b[^.;:]*?\bat\s+([01]?\d|2[0-3]):([0-5]\d)\b(?:(?!\bon\s+\d|day\b)[^.;:])*?\b(?:back|returns?|home)\b(?:(?!\bon\s+\d|day\b)[^.;:])*?\bat\s+(?:about\s+|around\s+)?([01]?\d|2[0-4]):([0-5]\d)(?![\d:])", sentence, re.I):  # "leaves at 6:45 and comes back at about 17:30"
            found.append((f"{int(h1):02d}:{m1}", f"{int(h2):02d}:{m2}", (int(h2) * 60 + int(m2) - int(h1) * 60 - int(m1)) % (24 * 60)))
    return [f for f in dict.fromkeys(found) if f[2]]


_MONTHS = {m: n for n, m in enumerate("january february march april may june july august september october november december".split(), 1)}


def days_between(sources: Sequence[str]) -> List[Tuple[str, str, int]]:
    """ "from 8 to 13 February" and "from 28 May to 3 June": how many days that are, with the first and the last."""
    found = []
    for sentence in sources:
        for a, first, b, last in re.findall(rf"\b(\d{{1,2}})(?:\s+({'|'.join(_MONTHS)}))?\s*(?:to|until|till|-|–)\s*(\d{{1,2}})\s+({'|'.join(_MONTHS)})\b", sentence, re.I):
            try:
                days = (date(2027, _MONTHS[last.lower()], int(b)) - date(2027, _MONTHS[(first or last).lower()], int(a))).days % 365 + 1
            except ValueError:
                continue
            if days > 1:
                found.append((f"{a}{' ' + first if first else ''}", f"{b} {last}", days))
    return list(dict.fromkeys(found))


_OPERATION = {"+": "+", "plus": "+", "-": "-", "−": "-", "–": "-", "minus": "-", "×": "*", "x": "*", "*": "*", "times": "*", "multiplied by": "*"}
_A_SUM = re.compile(r"(?<![\w.:])\d+(?:\s*(?:rupees|days|nights|hours|minutes|people))?(?:\s*(?:\+|−|–|×|\*|\bplus\b|\bminus\b|\btimes\b|\bmultiplied\s+by\b|(?<=\s)[-x](?=\s))\s*\d+(?:\s*(?:rupees|days|nights|hours|minutes|people))?)+\s*(?:=|\bequals\b|\bis\b|\bare\b|\bmakes?\b|\bgives?\b)\s*(\d+)(?![\d.:])", re.I)


def sums_that_are_right(text: str, known: "set[str]") -> "set[str]":
    """ "6,000 + 2,500 + 2,500 = 11,000", "7,400 minus 500 is 6,900": the results of sums that are written out, right, and made of numbers that are known. Everybody can check them."""
    results: "set[str]" = set()
    for m in _A_SUM.finditer(digits(text)):
        parts = [p for p in re.findall(r"\d+|\+|−|–|×|\*|\bplus\b|\bminus\b|\btimes\b|\bmultiplied\s+by\b|(?<=\s)[-x](?=\s)", m[0][:m.start(1) - m.start()], re.I)]
        numbers, signs = parts[0::2], [_OPERATION.get(" ".join(p.lower().split()), "") for p in parts[1::2]]
        if len(numbers) != len(signs) + 1 or not all(signs) or not all(n.isdigit() and n in known | results for n in numbers):
            continue
        terms, plus = [int(numbers[0])], ["+"]
        for sign, n in zip(signs, numbers[1:]):
            if sign == "*":
                terms[-1] *= int(n)
            else:
                terms.append(int(n))
                plus.append(sign)
        if sum(t if s == "+" else -t for s, t in zip(plus, terms)) == int(m[1]):
            results.add(m[1])
    return results


def can_be_worked_out(number: str, text: str) -> bool:
    """Whether a number or a time of the day comes out of the numbers of a text in one step or in two: 20:40 from "18:30" and "2 hours and 10 minutes", 10 from "20 lunches for 1,400, one for 80"."""
    text = in_digits(digits(text))
    times = {60 * int(h) + int(m) for h, m in re.findall(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])", text)}
    bare = re.sub(r"(?<![\d:])\d{1,2}:\d\d(?![\d:])", " ", text)
    numbers = [n for n in dict.fromkeys(int(n) for n in re.findall(r"(?<![\d.,])\d{1,7}(?![\d]|[.,]\d)", bare)) if n][:8]
    if clock := re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", number):
        long = {int(n) * (60 if unit == "hour" else 1) for n, unit in quantities(bare) if unit in ("minute", "hour") and n.isdigit()}
        long |= {a + b for a in long for b in long if a != b}
        there = 60 * int(clock[1]) + int(clock[2])
        return any((t + way * n - there) % 720 == 0 for t in times for n in long for way in (1, -1))
    if not re.fullmatch(r"\d{1,7}(?:\.\d{1,2})?", number):
        return False
    if re.search(r"\b(?:day|week|month|year)\s+(?:before|after|earlier|later)\b|\b(?:previous|next|following)\s+(?:day|week|month|year)\b", text, re.I):
        numbers.append(1)
    wanted = float(number)

    def steps(a: float, b: float) -> List[float]:
        return [a + b, a - b, b - a, a * b, *([a / b] if b else []), *([b / a] if a else [])]

    once = [(r, {k, m}) for k, a in enumerate(numbers) for m, b in enumerate(numbers) if k < m for r in steps(a, b)]
    return any(abs(r - wanted) < 0.006 for r, _ in once) or len(numbers) <= 6 and any(abs(r - wanted) < 0.006 for one, used in once for k, c in enumerate(numbers) if k not in used for r in steps(one, c))


def sums_corrected(text: str, known: "set[str]") -> str:
    """ "400 plus 180 plus 250 plus 180 is 1,060 rupees": the right numbers, and a small model that cannot add. What it really makes is put in, wherever the wrong result stands."""
    before, text = text, digits(text)
    as_it_was = text
    for m in _A_SUM.finditer(as_it_was):
        if sums_that_are_right(m[0], known | {m[1]}) or not (parts := re.findall(r"\d+", m[0][:m.start(1) - m.start()])) or not all(p in known for p in parts) or m[1] in known:
            continue
        signs = [_OPERATION.get(" ".join(p.lower().split()), "") for p in re.findall(r"\+|−|–|×|\*|\bplus\b|\bminus\b|\btimes\b|\bmultiplied\s+by\b|(?<=\s)[-x](?=\s)", m[0][:m.start(1) - m.start()], re.I)]
        if len(parts) != len(signs) + 1 or not all(signs):
            continue
        terms = [int(parts[0])]
        for sign, n in zip(signs, parts[1:], strict=True):
            if sign == "*":
                terms[-1] *= int(n)
            else:
                terms.append(int(n) if sign == "+" else -int(n))
        if sum(terms) >= 0:
            text = re.sub(rf"(?<![\d.,:]){m[1]}(?![\d:]|[.,]\d)", str(sum(terms)), text)
    return text if text != as_it_was else before


_HALF_A_YEAR = re.compile(r"\bhalf\s+a\s+year\b|\bsix\s+months\b|\bhalbe[ns]?\s+jahr\w*|\bmedio\s+año\b|\b(?:une?\s+)?demi-année\b|\bsix\s+mois\b|\baadhe?\s+saal\b|आधे?\s+साल|छह\s+मही|અડધા\s+વર્ષ|અર્ધા?\s+વર્ષ|सहा\s+महि|அரை\s+ஆண்டு|ஆறு\s+மாத|ছয়\s+মাস|আধা?\s+বছর", re.I)


_TAKEN_AWAY = re.compile(r"[-−–]\s*\d|\b(?:minus|less|fewer|more|left|remain\w*|difference|cheaper|dearer|save\w*|saving|off|after|before|instead|moins|reste\w*|économi\w*|menos|quedan?|ahorr\w*|weniger|übrig|spar\w*|günstiger|billiger|mehr|bach\w*)\b|बच|कम|शिल्लक|બચ|ઓછ|மீதம்|குறை|বাকি|কম", re.I)


_SHARED = re.compile(r"\b(?:shar(?:e|es|ed|ing)|splits?|splitting|divid(?:e|es|ed)|each\s+of\s+(?:us|you|them)|(?:each|every)\s+(?:person|one|member|student)|per\s+(?:person|head))\b", re.I)


def made_of(text: str, known: "set[str]", question: str) -> "set[str]":
    """
    Numbers of an answer that can be worked out from others that stand in it, or in the question: "two months' rent at 4,700 a month, so 9,400" and "two halves of 30 minutes and
    a break of 10, 70 altogether". What they are made of has to be known and to be said, so that everybody can check it.
    """
    text = re.sub(r"\b[A-Z]{1,5}-?\d{1,4}[A-Za-z]?\b", " ", text)  # S103 is a room, and not S101 and 2
    said = {n for n in re.findall(r"\d+", in_digits(digits(text))) if len(n) < 9}
    asked = {n for n in re.findall(r"\d+", in_digits(digits(question))) if len(n) < 9}
    if _HALF_A_YEAR.search(question):
        asked.add("6")
    parts = sorted({int(n) for n in (said | asked) & (known | asked)} - {0})[:9]
    left = {int(n) for n in said - known - asked if int(n) > 12}
    if not left or len(parts) < 2 and not asked:
        return set()
    halves = {p // 2 for p in parts if p % 2 == 0 and re.search(rf"\b{p // 2}\b", text)} if re.search(r"\bhalf\b", f"{text} {question}", re.I) or "0.5" in text else set()  # "half a point is taken off" for each of 20
    parts = sorted({*parts, *halves})
    left |= halves & {int(n) for n in said - known - asked}
    steps = {a * b for a in parts for b in parts if 1 < a < b} & left  # what is worked out on the way and said: 80 for 40 right answers, 10 less for 20 wrong ones
    parts = sorted({*parts, *steps})[:14]
    found = {a * b for a in parts for b in parts if a > 1 and b > 1 and (a != b or str(a) in known & asked)}
    found |= {a + b for a in parts for b in parts if a != b} | ({a - b for a in parts for b in parts} if _TAKEN_AWAY.search(text) else set())
    products = {(a, b) for a in parts for b in parts if 1 < a < 40 and a <= b}
    found |= {a * b + c for a, b in products for c in parts} | ({a * b - c for a, b in products for c in parts} if _TAKEN_AWAY.search(text) else set())
    if _SHARED.search(f"{question} {text}"):  # a team of three pays 450 rupees, so each of them pays 150
        found |= {a // b for a in parts for b in parts if 1 < b <= 60 and a > b and a % b == 0}
    found |= halves | {a + b + c for a in parts for b in parts for c in parts if a < b < c}
    apart = {int(n) for n in re.findall(r"(\d+)\s+(?:[^\W\d_]+\s+)?(?:less|fewer|more|cheaper|dearer|weniger|mehr|menos|más|moins|plus)\b", in_digits(digits(text)), re.I)}  # "1,250 rupees less" is a difference and no sum
    return {str(n) for n in left & found if n not in apart or n in {a - b for a in parts for b in parts}}


def years_on(question: str, sources: Sequence[str]) -> List[str]:
    """ "I got my certificate in May 2025. Until when is it valid?", when it is valid for 3 years."""
    then = re.findall(rf"\b(?:(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?)?(?:({'|'.join(_MONTHS)})\s+)?(20\d\d)\b", question, re.I)
    if len(then) != 1:
        return []
    for sentence in sources:
        if span := re.search(r"\b(?:valid|good|lasts?|runs?|expires?|renewed|repeated)\b[^.;]*?\b(?:for|after|every)\s+(\d{1,2})\s+(years?|months)\b", in_digits(digits(sentence)), re.I):
            day, month, year = then[0]
            day = day if month and day and int(day) < 29 else ""
            if span[2].lower().startswith("year"):
                until = f"{day + ' ' if day else ''}{month + ' ' if month else ''}{int(year) + int(span[1])}"
            elif month:
                count = _MONTHS[month.lower()] - 1 + int(span[1])
                until = f"{day + ' ' if day else ''}{[m.title() for m in _MONTHS][count % 12]} {int(year) + count // 12}"
            else:
                continue
            return [f"{span[1]} {span[2]} from {' '.join(p for p in (day, month, year) if p)} on is {until}."]
    return []


def how_long(question: str, sources: Sequence[str]) -> List[str]:
    """ "How long is one evening of the course?", when it is from 18:05 to 20:35."""
    if not _HOW_LONG.search(question):
        return []
    whole = re.search(r"\b(?:altogether|in\s+total|total|overall|in\s+all|whole)\b", question, re.I)
    for s in sources if whole else []:  # "Ten lessons of 75 minutes"
        many = re.search(r"\b(\d{1,2})\s+(lessons|evenings|sessions|classes|lectures|units|afternoons|mornings|times)\s+(?:of|with|for|lasting)\s+(\d{1,3})\s+(minutes|hours)\b", in_digits(s), re.I)
        if many:
            n = int(many[1]) * int(many[3]) * (60 if many[4].lower() == "hours" else 1)
            return [f"{many[1]} {many[2].lower()} of {many[3]} {many[4].lower()} are {n} minutes, which is {n // 60} hours{f' and {n % 60} minutes ({n / 60:g} hours)' if n % 60 else ''}."]
    named = {d for d in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday") if re.search(rf"\b{d}s?\b", question, re.I)}
    if named and any(re.search(rf"\b{d}s?\b", s, re.I) for d in named for s in sources):  # the hours that are said for this day, when there are some
        sources = [part for s in sources for part in re.split(r"[,;]\s*(?:and\s+)?(?=on\b)|\s+and\s+(?=on\b)", s) if any(re.search(rf"\b{d}s?\b", part, re.I) for d in named)]
    days = [f"From {a} to {b} are {n} days ({n - 1} nights)." for a, b, n in days_between(sources)[:2]] if re.search(r"\bdays?\b|\bnights?\b|\bhow\s+long\b", question, re.I) else []
    return days + [f"From {a} to {b} is {f'{n // 60} hours' if n >= 120 else '1 hour' if n >= 60 else ''}{' and ' if n >= 60 and n % 60 else ''}{f'{n % 60} minutes' if n % 60 else ''}{f', {n} minutes' if n > 60 else ''}." for a, b, n in lengths(sources)[:2]]


_NAMED_DAYS = re.compile(r"\b(mon|tues|wednes|thurs|fri|satur|sun)days?\b", re.I)
_NOT_THEN = re.compile(r"\b(?:not|no|never|closed|except|except\s+for|nobody|until|before|after|by|instead)\b|n't\b", re.I)


_A_DATE = rf"(?:(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({'|'.join(_MONTHS)})|({'|'.join(_MONTHS)})\s+(\d{{1,2}})(?:st|nd|rd|th)?)\b(?!\s*\d{{1,2}}:)"


_SMALL = frozenset("the and for that thi is are wa you can may will still have has get got our your from until before after with not now then there what when how my".split())


def _dates(text: str, before: str = "") -> List[Tuple[int, int]]:
    """(month, day) of the dates in a text, of those only that stand behind these words."""
    return [(_MONTHS[(m[2] or m[3]).lower()], int(m[1] or m[4])) for m in re.finditer(before + _A_DATE, text, re.I) if 1 <= int(m[1] or m[4]) <= 31]


def dates_compared(question: str, sources: Sequence[str]) -> List[str]:
    """ "I order it on 25 January, is that still free?", when it is free before 20 January. `question` in English, `sources` the closest first."""
    asked = _dates(question)
    if len(asked) != 1 or re.match(r"\W*(?:(?:(?:by|until|till|from|since)\s+)?when\b|how\s+(?:many\s+(?:days|weeks)|long)\b)", re.split(r"(?<=[.!])\s+", question.strip())[-1], re.I):
        return []

    def after(a: Tuple[int, int], b: Tuple[int, int]) -> Optional[int]:
        days = [31 * month + day for month, day in (a, b)]
        apart = (days[0] - days[1] + 186) % 372 - 186  # December and January are next to each other
        return apart if abs(apart) < 150 else None

    def written(d: Tuple[int, int]) -> str:
        return f"{d[1]} {list(_MONTHS)[d[0] - 1].title()}"

    def stems(text: str) -> Set[str]:
        return {re.sub(r"(?:ed|ing|s)$", "", w) for w in re.findall(r"[a-z]{3,}", text.lower())} - _MONTHS.keys() - _SMALL

    def parted(s: str) -> List[str]:  # "The title is handed in by 22 January and the report by 16 April": each has a day of its own
        parts = re.split(r",\s*(?:and\s+)?|\s+and\s+", s)
        return parts if len(parts) > 1 and all(len(_dates(p)) == 1 and re.search(r"\b(?:by|until|till|before)\s+(?:the\s+)?\d", p, re.I) for p in parts) else [s]

    sources = [part for s in sources for part in parted(s)]
    verbs = {"hand", "pay", "sign", "bring", "send", "give", "want"}  # said once for both parts
    for sentence in sorted(sources, key=lambda s: (-len(stems(s) & stems(question)), -len((stems(s) & stems(question)) - verbs))):  # "I withdraw on 5 May": not the days of the camp, but until when one can
        theirs, ours = stems(sentence), stems(question)
        if not theirs & ours or asked[0] in _dates(sentence):
            continue
        for words, late in ((r"\bbefore\s+(?:the\s+)?", True), (r"\b(?:until|till|by|to|and|no\s+later\s+than|at\s+the\s+latest\s+on|ends?\s+on|closes?\s+on)\s+(?:the\s+)?", True), (r"\b(?:from|after|since|between|begins?\s+on|starts?\s+on|opens?\s+on)\s+(?:the\s+)?", False)):
            for limit in _dates(sentence, words)[:1]:
                apart = after(asked[0], limit)
                if apart and (apart > 0) == late:
                    return [f"{written(asked[0])} is {'after' if late else 'before'} {written(limit)}, so that is too {'late' if late else 'early'}."]
                if apart and late and re.search(words + _A_DATE, sentence, re.I) and not _dates(sentence, r"\b(?:from|after|since|between)\s+(?:the\s+)?") and not re.search(r"\b(?:from|between)\s+(?:the\s+)?\d{1,2}\s+(?:to|and|until|till)\b", sentence, re.I):
                    return [f"{written(asked[0])} is before {written(limit)}, so that is in time."]
    return []


def last_of_them(question: str, now: str, sources: Sequence[str]) -> List[str]:
    """ "When is the last evening?", when there are "eight evenings, always on Mondays, beginning on 1 February"."""
    if not re.search(r"\b(?:last|final|end|ends|finish\w*|over)\b", question, re.I):
        return []
    year = re.search(r"\b(20\d\d)\b", now)
    for text in sources:
        many = re.search(rf"\b(\d{{1,2}})\s+(?:\w+\s+)?(?:evenings|lessons|classes|sessions|meetings|times|weeks|afternoons|mornings|lectures|dates)\b[^.;]*\b(?:(?:{'|'.join(_WEEK)})s?|1\s+a\s+week|weekly|every\s+week)\b[^.;]*\b(?:beginning|starting|begins|starts|from)\s+(?:on\s+)?(?:(?:{'|'.join(_WEEK)}),?\s+(?:the\s+)?)?{_A_DATE}", in_digits(text), re.I)
        if many and 1 < int(many[1]) < 53:
            first = date(int(year[1]) if year else 2027, _MONTHS[(many[3] or many[4]).lower()], int(many[2] or many[5]))
            last = first + timedelta(weeks=int(many[1]) - 1)
            return [f"The last of the {many[1]} is {int(many[1]) - 1} weeks after the first, on {last.day} {last:%B}."]
    return []


def days_compared(question: str, sources: Sequence[str]) -> List[str]:
    """ "Can I return it on Friday?", when the store is open Monday to Thursday. `question` in English, `sources` the closest first."""
    asked = [_WEEK.index(d.lower() + "day") for d in dict.fromkeys(_NAMED_DAYS.findall(question))]
    if len(asked) != 1:
        return []
    for sentence in sources:
        named = [_WEEK.index(d.lower() + "day") for d in _NAMED_DAYS.findall(sentence)]
        if not named or _NOT_THEN.search(re.sub(r"(?:from\s+)?\d\d?:\d\d\s+(?:to|until)\s+\d\d?:\d\d|\buntil\s+\d\d?:\d\d", "", sentence)):
            continue
        span = re.search(r"\b(\w+day)s?\s*(?:to|until|till|through|-|–)\s*(\w+day)s?\b", sentence, re.I)
        if span and len(named) == 2:
            named = [d % 7 for d in range(named[0], named[1] + (1 if named[1] >= named[0] else 8))]
            said = f"{span[1].title()} to {span[2].title()}"
        elif re.search(r"\b(?:only|always)\b", sentence, re.I) or re.search(r"\bon\s+(?:\w+days?)(?:,\s*\w+days?)*(?:\s+and\s+\w+days?)?\b", sentence, re.I):
            said = " and ".join(_WEEK[d].title() for d in dict.fromkeys(named))
        else:
            continue
        return [] if asked[0] in named else [f"{_WEEK[asked[0]].title()} is not one of the days that are named there ({said}), so that is not possible then."]
    return []


_THE_EXCEPTION = re.compile(r"\b(at|until|till|from)\s+(\d\d?:\d\d)[^.;\d]*?,\s*(?:and\s+|but\s+)?on\s+(\w+days?(?:(?:,\s*|\s+and\s+)\w+days?)*)\s+(?:only\s+|already\s+)?(?:at|until|till|from)\s+(\d\d?:\d\d)", re.I)


_WHICH = {"first": 1, "second": 2, "third": 3, "fourth": 4, "last": -1}
_NTH = re.compile(rf"\b(first|second|third|fourth|last)\s+({'|'.join(_WEEK)})\s+(?:of|in)\s+(?:the|each|every|a)\s+month\b", re.I)


def next_ones(question: str, now: str, sources: Sequence[str]) -> List[str]:
    """ "When is the next course?", when it is on the first Saturday of the month. `now` like "Thursday, 31 December 2026, 10:15"."""
    today = re.search(r"(\d{1,2}) (\w+) (\d{4})", now)
    if not today or not re.search(r"\b(?:next|when|which\s+day|what\s+date|soon|this\s+month|this\s+week)\b", question, re.I):
        return []
    day = date(int(today[3]), list(_MONTHS).index(today[2].lower()) + 1, int(today[1]))
    for sentence in sources:
        if rule := _NTH.search(sentence):
            named = re.search(rf"\b(?:in|of|during)\s+({'|'.join(_MONTHS)})\b(?!\s+\d)|\b(next\s+month)\b", question, re.I)
            if named:  # "When are the pianos tuned in February?"
                month = day.month % 12 + 1 if named[2] else _MONTHS[named[1].lower()]
                year, n = day.year + (month < day.month), _WHICH[rule[1].lower()]
                days = [d for d in range(1, monthrange(year, month)[1] + 1) if date(year, month, d).weekday() == _WEEK.index(rule[2].lower())]
                then = date(year, month, days[n - 1 if n > 0 else -1])
                return [f"The {rule[1].lower()} {rule[2].title()} of {then:%B} is {then:%A}, {then.day} {then:%B %Y}."]
            for ahead in range(3):
                year, month = day.year + (day.month - 1 + ahead) // 12, (day.month - 1 + ahead) % 12 + 1
                days = [d for d in range(1, monthrange(year, month)[1] + 1) if date(year, month, d).weekday() == _WEEK.index(rule[2].lower())]
                n = _WHICH[rule[1].lower()]
                then = date(year, month, days[n - 1 if n > 0 else -1])
                if then >= day:
                    return [f"The next {rule[1].lower()} {rule[2].title()} of a month is {then:%A}, {then.day} {then:%B %Y}."]
    return []


_BEST = re.compile(r"\b(?:highest|maximum|most|best|full|top|perfect)\s+(?:possible\s+)?(?:score|marks?|points|result|number\s+of\s+(?:points|marks))\b|\bhow\s+many\s+(?:points|marks)\s+(?:are\s+there|can\s+(?:i|you|we|one)\s+(?:get|reach|score))\b", re.I)
_EACH_RIGHT = re.compile(r"\b(\d{1,3})\s+(?:points?|marks?)\b[^.;]{0,30}\b(?:each|every|per|a)\s+(?:right|correct)|\b(?:each|every|per)\s+(?:right|correct)\b[^.;]{0,40}?\b(\d{1,3})\s+(?:points?|marks?)\b", re.I)


def full_marks(question: str, sources: Sequence[str]) -> List[str]:
    """ "What's the highest score?", when there are 60 questions and 2 points for each right answer."""
    if _BEST.search(question):
        for text in sources:
            asked, each = re.search(r"\b(\d{1,3})\s+(?:multiple[- ]choice\s+)?questions\b", in_digits(text)), _EACH_RIGHT.search(in_digits(text))
            if asked and each:
                n, points = int(asked[1]), int(each[1] or each[2])
                return [f"{n} questions at {points} points each are {n * points} points at most."]
    return []


def usual_day(question: str, sources: Sequence[str]) -> List[str]:
    """ "When does the gate close on Monday?", when "it closes at 22:15, on Fridays and Saturdays at 23:45". `question` in English, `sources` the closest first."""
    asked = [_WEEK.index(d.lower() + "day") for d in dict.fromkeys(_NAMED_DAYS.findall(question))]
    if len(asked) != 1 or any(re.search(r"\bclosed\b", s, re.I) and asked[0] in [_WEEK.index(d.lower() + "day") for d in _NAMED_DAYS.findall(s)] for s in sources):
        return []
    for sentence in sources:
        found = _THE_EXCEPTION.search(sentence)
        if not found or _NAMED_DAYS.search(sentence[: found.start(2)]):
            continue
        day, others = _WEEK[asked[0]].title(), [_WEEK.index(d.lower() + "day") for d in _NAMED_DAYS.findall(found[3])]
        return [f"{day} is {'one' if asked[0] in others else 'none'} of the days that are named there ({found[3]}), so on {day} it is {found[1].lower()} {found[4] if asked[0] in others else found[2]}."]
    return []


_NTH_NIGHT = {"second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5, "6th": 6, "7th": 7}


def _in_another_way(question: str, sources: Sequence[str]) -> List[str]:
    """ "12 pages in colour": 96 rupees, when "a printed page costs 2 rupees, in colour 8 rupees"."""
    asked = re.search(r"\b(\d{1,4})\s+(?:printed\s+|whole\s+)?([a-z]{3,}?)s?\s+(?:printed\s+)?in\s+([a-z]{4,})\b", in_digits(question).lower())
    if not asked or not _PRICE.search(question) or int(asked[1]) < 2:
        return []
    for s in sources:
        text = digits(s).lower()
        if re.search(rf"\b{re.escape(asked[2])}s?\b", text) and (way := re.search(rf",\s*(?:and\s+|but\s+)?in\s+{re.escape(asked[3])}\s+(?:it\s+(?:costs?|is)\s+)?(\d+)\s*rupees", text)):
            return [f"{asked[1]} times {way[1]} rupees is {int(asked[1]) * int(way[1])} rupees."]
    return []


def places_left(question: str, sources: Sequence[str]) -> List[str]:
    """ "41 people have signed up. How many places are left?", when there are 48 places."""
    asks = in_digits(question)
    taken = re.search(r"\b(\d{1,4})\s+(?:people|persons|students|guests|others|of\s+us|places|seats)?\s*(?:have\s+|has\s+|had\s+|are\s+|were\s+)?(?:already\s+)?(?:signed\s+up|registered|booked|taken|enrolled|got\s+a\s+place)\b", asks, re.I)
    if not taken or not re.search(r"\bhow\s+many\s+(?:more\s+)?(?:places|seats|spots|people|students)\b[^?]*\b(?:left|free|still|more|remain\w*|can)\b", asks, re.I):
        return []
    there = {int(n) for s in sources for n in re.findall(r"\b(?:there\s+are|has|have|only)\s+(?:only\s+)?(\d{1,4})\s+(?:places|seats|spots)\b|\b(\d{1,4})\s+(?:people|students)\s+can\s+(?:come|take\s+part|join)\b", in_digits(s), re.I) for n in n if n}
    if len(there) != 1:
        return []
    left = min(there) - int(taken[1])
    return [f"{min(there)} places minus {taken[1]} are {left} places that are left."] if left >= 0 else [f"{taken[1]} is more than the {min(there)} places, so none is left."]


_AN_AGE = re.compile(r"\b(?:(?:i\s+am|i'm|(?:my|our)\s+\w+(?:'s|\s+is)|s?he(?:'s|\s+is))\s+(?:only\s+|just\s+|already\s+)?\d{1,2}(?:\s+years?(?:\s+old)?)?(?=\s*[.,!?;]|\s+and\b)|\d{1,2}[\s-]+years?[\s-]+old\b)", re.I)


def worked_out(question: str, sources: Sequence[str]) -> List[str]:
    """
    Two ways in which prices are written and that a small model gets wrong: "The first set costs 850 rupees and every further set 620 rupees" for three
    sets, and "60 rupees for every 15 minutes" for 30 minutes.
    """
    if other := places_left(question, sources) or _in_another_way(question, sources):
        return other
    if part := _one_part_of_it(question, sources) or _late_for_each(question, sources):
        return part
    if mine := _less_for_me(question, sources):
        return mine
    if not _PRICE.search(question) or re.search(r"\b(?:get|money|paid)\s+back\b|\brefund", question, re.I):
        return []
    if re.search(r"\b\d+\s+of\s+(?:them|these|those|which)\b|\ball\s+(?:the\s+)?\d+\b(?!\s+(?:days|weeks|months|nights|of\s+us)\b)", in_digits(question), re.I):  # "60 pages, ten of them in colour", "all twelve scholarships for ten months": more than one step
        return []
    whole, question = question, _AN_AGE.sub(" ", question)  # "my daughter is 7" is no number of things
    question = re.sub(rf"{_A_DATE}|\b\d+D\b", " ", re.sub(r"\bboth\b", "2", question, flags=re.I), flags=re.I)  # the 5 October is no number of things, and 3D no three
    asked = quantities(in_digits(question))
    # "It costs 2,400 rupees; members of the alumni club pay a quarter less"
    for s in sources:
        part = re.search(r"(\d+)\s*rupees[^.]*?\b((?:[a-z]+\s+){1,8}?)(?:pays?|gets?|for)\s+(?:it\s+(?:for\s+)?)?(?:only\s+)?(?:(?:an?\s+|one\s+)?(half|third|quarter|fifth|tenth)\s+(?:of\s+(?:that|it)\b|(less|off|cheaper))|(half)\b)", digits(s), re.I)
        if part and {w for w in re.findall(r"[a-z]{4,}", part[2].lower())} & set(re.findall(r"[a-z]{4,}", question.lower())):
            price, share = int(part[1]), {"half": 2, "third": 3, "quarter": 4, "fifth": 5, "tenth": 10}[(part[3] or part[5]).lower()]
            theirs = price - price / share if part[4] else price / share
            return [f"{'A' if share != 2 else 'Half'}{f' {part[3].lower()}' if share != 2 else ''} {'less than' if part[4] else 'of'} {price} rupees is {theirs:g} rupees."]
    if re.search(r"\b(?:shar(?:e|es|ing)|split|splitting|divide)\b", question, re.I):  # "What does each of us pay if our team of three shares the fee?"
        heads = [int(n) for n, unit in asked if not unit and n.isdigit() and 1 < int(n) < 60]
        price = next((int(m[1]) for s in sources if (m := re.search(r"(\d+)\s*rupees\s+(?:for|per|a|each)\s+(?:(?:each|every|a|the\s+whole)\s+)?(?:team|group|table|room|car|boat|court|hall|flat|class|family)\b", digits(s), re.I))), None)
        if len(heads) == 1 and price:
            return [f"{price} rupees shared by {heads[0]} is {price / heads[0]:g} rupees each."]
    for s in sources if re.search(r"\b(?:i'?m|i\s+am|as)\s+(?:a\s+)?student\b", question, re.I) else ():
        less = re.search(r"\bstudents?\b[^.;]{0,30}\b(?:half|less|free|off)\b(?:\s+for\s+([a-z]{3,}?)s?\b)?", s, re.I)
        if less and (not less[1] or re.search(rf"\b{less[1]}", question, re.I)):  # one of the prices may be another one for a student
            return []
    nights = re.search(r"\b(\d{1,2})\s+nights\b", in_digits(question), re.I)
    by_night = re.search(r"\b(?:with|including|and|plus)\s+(?:breakfast|dinner|lunch)\b", question, re.I) and nights and int(nights[1]) > 1 and any(re.search(r"rupees\s+(?:an?|per|each|for\s+(?:an?|each|every))\s+night\b", s, re.I) for s in sources)
    if not by_night and (several := _of_each(in_digits(question), sources) or _basket(question, sources)):
        return several
    if nights and int(nights[1]) > 1:  # "the trip costs 3,200 rupees, a tent 150 rupees a night"
        for s in sources:
            text = digits(s)
            if not re.search(r"\d+\s*rupees\s+(?:an?|per|each|for\s+(?:an?|each|every))\s+night\b", text, re.I):
                continue
            # "A single room costs 900 rupees a night, a double room 1,350 rupees": the one whose words are in the question
            parts = [part for part in re.split(r"[,;]|\band\b", text) if re.search(r"\d+\s*rupees", part)]
            others = [set(re.findall(r"[a-z]{4,}", " ".join(p for p in parts if p is not part).lower())) for part in parts]
            fits = [len((set(re.findall(r"[a-z]{4,}", part.lower())) - rest) & set(re.findall(r"[a-z]{4,}", question.lower()))) for part, rest in zip(parts, others, strict=True)]
            nightly = [bool(re.search(r"rupees\s+(?:an?|per|each|for\s+(?:an?|each|every))\s+night\b", part, re.I)) for part in parts]
            best = max(range(len(parts)), key=lambda k: (fits[k], nightly[k], -k))
            n, price = int(nights[1]), int(re.search(r"(\d+)\s*rupees", parts[best])[1])  # type: ignore[index]
            said = [f"{n} nights at {price} rupees each are {n * price} rupees."]
            if (of_it := _how_many_of_it(question, text, str(price))) > 1:
                return [f"{n} nights at {price} rupees each are {n * price} rupees, and for {of_it} of them {of_it} times {n * price} = {of_it * n * price} rupees."]
            for other in sources:
                less = re.search(r"\bfrom\s+(?:the\s+)?(\w+)\s+night\s+on(?:wards?)?\b[^.]*?\b(\d{1,2})\s*(?:percent|%)\s+(?:off|less|cheaper|discount)", other, re.I)
                nth = _NTH_NIGHT.get(less[1].lower(), 0) if less else 0
                if less and 1 < nth <= n:
                    cheap = price * (100 - int(less[2])) / 100
                    said = [f"{nth - 1} nights at {price} rupees are {(nth - 1) * price} rupees, {n - nth + 1} nights with {less[2]} percent off at {cheap:g} rupees are {(n - nth + 1) * cheap:g} rupees, together {(nth - 1) * price + (n - nth + 1) * cheap:g} rupees."]
                    break
            return _with_breakfast(question, n, said[0], " ".join([text, *(digits(s) for s in sources if digits(s) != text and re.search(r"\bbreakfast\b|\bdinner\b|\blunch\b", s, re.I))]))
    if mixed := _children_free(whole, sources) or _students_and_others(question, sources) or _the_same_for_each(question, sources) or _each_time(question, sources) or _less_for_it(question, sources) or _half_of_it(question, sources) or _basket(question, sources):
        return mixed
    in_days = []  # "a week late", when it costs something for each day
    if "late" in question.lower() and (weeks := re.search(r"\b(\d{1,2})\s+weeks?\s+(?:too\s+)?late\b", _ONE_OF.sub(r"\1 1 \2", re.sub(r"\b(?:a|one)\s+week\b", "1 week", in_digits(question), flags=re.I)), re.I)) and not any(re.search(r"rupees\s+(?:an?|per|each|for\s+(?:an?|each|every))\s+week\b", digits(s), re.I) for s in sources):
        in_days = [(str(7 * int(weeks[1])), "day")]
    for n, unit in in_days or asked:  # "three days late", when "whoever brings a camera back late pays 130 rupees for every day"
        if unit in ("hour", "day", "week", "month") and n.isdigit() and 1 < int(n) < 100 and "late" in question.lower():
            for s in sources:
                fees = [(hit, part) for part in re.split(r",\s*(?:and\s+)?|;\s*|\band\b", digits(s)) if (hit := re.search(rf"(\d+)\s*rupees\s+(?:an?|per|each|for\s+(?:an?|each|every))\s+{unit}\b(?!\s+(?:each|for\s+each))", part, re.I))]
                mine = [hit for hit, part in fees if {w[:5] for w in re.findall(r"[a-z]{4,}", part.lower())} & {w[:5] for w in re.findall(r"[a-z]{4,}", question.lower())} - {"late", "costs", "cost", "days", "pays", "what", unit}]
                each = (mine or [hit for hit, _ in fees] or [None])[0] if len(mine) < 2 or len({hit[1] for hit in mine}) == 1 else None  # "a late book costs 5 rupees a day, a late chart 20"
                if each and re.search(r"\blater?\b|\boverdue\b", s, re.I):
                    of_them = next((int(m[1]) for m in re.finditer(r"\b(\d{1,2})\s+(?:[a-z]+\s+)?([a-z]{3,}?)s\b", in_digits(question).lower()) if int(m[1]) > 1 and m[2] != unit
                                    and re.search(rf"\b(?:an?|each|every|per|and)\s+(?:late\s+|overdue\s+)?{m[2]}\b", s, re.I)), 1)  # "two books", when "a late book costs 3 rupees a day"
                    if of_them > 1:
                        return [f"{of_them} times {n} {unit}s at {each[1]} rupees each are {of_them * int(n) * int(each[1])} rupees."]
                    return [f"{n} {unit}s at {each[1]} rupees each are {int(n) * int(each[1])} rupees."]
    if not _ONLY_IF.search(question):  # "otherwise the cleaning costs 140 rupees" is no price for whoever just asks what it costs
        sources = [s for s in sources if not _ONLY_IF.search(s)]
    for sentence in sources:  # "The first hour costs 400 rupees and every further hour 250 rupees; a technician costs 180 rupees an hour more", for two hours
        text = digits(sentence)
        for n, unit in asked:
            one = re.search(rf"\bfirst\s+{unit}\b[^.;]*?(\d+)\s*rupees[^.;]*?\b(?:further|other|additional|more|next|extra|following)\s+{unit}\b[^.;]*?(\d+)\s*rupees", text, re.I) if unit and n.isdigit() and 0 < int(n) < 100 else None
            if one:
                price = int(one[1]) + (int(n) - 1) * int(one[2])
                parts = one[1] + (f" + {int(n) - 1} times {one[2]}" if int(n) > 1 else "")
                more = next((m for m in re.finditer(rf"\b([a-z]{{4,}})\s+costs?\s+(\d+)\s*rupees\s+(?:an?|per|each|every)\s+{unit}\b", text, re.I) if re.search(rf"\b{m[1]}", question, re.I) and m.start() > one.start()), None)
                if more:
                    price, parts = price + int(n) * int(more[2]), f"{parts} + {n} times {more[2]}"
                return [f"{n} {unit}{'s' if int(n) > 1 else ''} cost {parts} = {price} rupees."]
    for sentence in sources:
        text = digits(sentence)
        first = re.search(r"\bfirst\b[^.;]*?(\d+)\s*rupees[^.;]*?\b(?:further|other|additional|more|next|extra)\b[^.;]*?(\d+)\s*rupees", text, re.I)
        many = [int(n) for n, unit in asked if not unit and n.isdigit() and 1 < int(n) < 100]
        if first and len(many) == 1:
            one, more, n = int(first[1]), int(first[2]), many[0]
            return [f"{n} of them cost {one} + {n - 1} times {more} = {one + (n - 1) * more} rupees."]
        for n, unit in asked:  # "3 days free of charge; every further day costs 150 rupees", for 5 days
            some = re.search(rf"\b(\d+)\s+{unit}s?\s+(?:are\s+|is\s+)?(?:free|for\s+nothing)\b[^.]*?\b(?:further|other|additional|more|next|extra)\s+{unit}\b[^.]*?(\d+)\s*rupees", text, re.I) if unit and n.isdigit() else None
            if some:
                left = max(0, int(n) - int(some[1]))
                return [f"{some[1]} {unit}s are free, so {n} {unit}s cost {left} times {some[2]} = {left * int(some[2])} rupees."]
        free = re.search(r"\b(\d+)\s+(?:[a-z]+\s+){0,4}?free\b(?!\s+(?:rooms?|places|seats))[^.]*?\b(?:further|other|additional|more|next|extra)\b[^.]*?(\d+)\s*rupees", text, re.I)  # "3 free tickets; every further ticket costs 70 rupees"
        if free and len(many) == 1 and not re.search(r"\bdirty\b|\bunwashed\b|\blost\b|\bbroken\b", question, re.I):
            n, none, more = many[0], int(free[1]), int(free[2])
            return [f"{none} are free, so {n} of them cost {max(0, n - none)} times {more} = {max(0, n - none) * more} rupees."]
        for price, step, unit in re.findall(r"(\d+)\s*rupees\s+(?:for|per)\s+(?:every|each)?\s*(\d+)\s*(minutes|hours|days|weeks|kilograms|pages|kilometres|grams|metres|litres|sheets)\b", text, re.I):
            for n, theirs in asked if unit_at(unit) else re.findall(rf"\b(\d{{1,5}})\s+({unit})\b", in_digits(question), re.I):
                if theirs == (unit_at(unit) or unit) and theirs and n.isdigit() and int(step) and int(n) % int(step) == 0 and int(n) > int(step):
                    return [f"{n} {unit} are {int(n) // int(step)} times {step} {unit}, so {int(n) // int(step)} times {price} rupees = {int(n) // int(step) * int(price)} rupees."]
            for n in re.findall(r"\b(\d{1,5})\s+(?:grams|metres|litres)\b", in_digits(question), re.I) if unit.lower() in ("grams", "metres", "litres") else ():  # 50 grams, when 100 cost 90 rupees
                return [f"{n} {unit} of {step} {unit} for {price} rupees are {round(int(n) * int(price) / int(step), 2):g} rupees."]
        # "140 rupees an hour" for three hours, and "Breakfast costs 40 rupees" for three people
        for price, unit, each in re.findall(r"(\d+)\s*rupees\s+(?:an?|per|each|for\s+(?:an?|each|every))\s+(minute|hour|day|week|month|year|kilogram|night)(\s+each\b)?", text, re.I):
            for n, theirs in asked:
                if n.isdigit() and 1 < int(n) < 100 and theirs and theirs == unit_at(unit):
                    price = _price_of_what_is_named(question, text, price)
                    if not price:
                        continue
                    if each and len(many) == 1:  # "2 rupees a day each", for 3 books and 4 days
                        return [f"{many[0]} times {n} times {price} rupees is {many[0] * int(n) * int(price)} rupees."]
                    if (of_it := _how_many_of_it(question, text, price)) > 1:
                        return [f"{of_it} times {n} times {price} rupees is {of_it * int(n) * int(price)} rupees."]
                    shared = re.search(rf"\bfor\s+(\d{{1,2}})\s+(?:people\s+)?costs?\s+{price}\s*rupees\b", in_digits(text), re.I) if re.search(r"\beach\s+of\s+us\b|\bper\s+(?:person|head)\b", question, re.I) else None
                    if shared and int(shared[1]) > 1:  # "a flat for two costs 8,400 rupees a month"
                        whole = int(n) * int(price)
                        return [f"{n} {unit}s at {price} rupees each are {whole} rupees, and for each of the {shared[1]} that is {round(whole / int(shared[1]), 2):g} rupees."]
                    return [f"{n} {unit}s at {price} rupees each are {int(n) * int(price)} rupees."]
        prices = [n for n, unit in quantities(text) if unit == "rupee"]
        if prices and any(unit == "rupee" for _, unit in asked):  # "two books that cost 300 and 400 rupees": what is asked has prices of its own
            return []
        if len(prices) == 1 and len(many) == 1 and many[0] <= 20 and prices[0].isdigit() and _that_many(question, many[0], text) and not any(unit in ("rupee", "day", "hour", "week") for _, unit in asked) and not re.search(r"\bfor\s+\d|\btogether\b|\bgroup\b|\bfine\b", text, re.I):
            if _another_price(question, many[0], text, sources):  # a costume is lent for 60 rupees and cleaned for 140: the model has to read which one is meant
                return []
            return [f"{many[0]} times {prices[0]} rupees is {many[0] * int(prices[0])} rupees."]
        if prices:  # the closest sentence with a price is the one that counts
            return []
    return []


def _how_many_of_it(question: str, text: str, price: str) -> int:
    """ "Three sleeping mats for two nights", when a mat costs 15 rupees a night: 3. 1 when the question doesn't count the thing that has this price."""
    for n, noun in re.findall(r"\b(\d{1,2})\s+(?:[a-z]+\s+)?([a-z]{3,}?)s\b", in_digits(question).lower()):
        if noun not in ("night", "day", "hour", "week", "month", "year", "minute") and int(n) > 1 and re.search(rf"\b{re.escape(noun)}s?\b[^.;,\d]{{0,30}}?\b{price}\s*rupees", digits(text).lower()):
            return int(n)
    return 1


def _price_of_what_is_named(question: str, text: str, price: str) -> str:
    """ "A violin costs 340 rupees a month, a cello 520 rupees and a flute 210 rupees": the 210 for somebody who asks about a flute, and nothing when none of them is named. `price`: the only one."""
    parts = [part for part in re.split(r"[,;]|\band\b|\bbut\b", digits(text)) if re.search(r"\d+\s*rupees", part)]
    if len(parts) < 2:
        return price
    for_so_many = re.compile(r"\bfor\s+\d\b(?!\s+(?:more\s+|full\s+)?(?:months?|weeks?|days?|nights?|hours?|years?|minutes?)\b)")  # "a room for three", "a room for two"
    of_each = [set(re.findall(r"[a-z]{4,}", re.sub(r"\b(?:costs?|rupees|month|week|hour|night|each|every|person|for)\b", " ", part.lower()))) | set(for_so_many.findall(in_digits(part).lower())) for part in parts]
    asked = set(re.findall(r"[a-z]{4,}", question.lower())) | set(for_so_many.findall(in_digits(question).lower()))
    asked |= {w[:-1] for w in asked if w.endswith("s")}
    named = [n for n, own in enumerate(of_each) if (own - set().union(*(o for m, o in enumerate(of_each) if m != n))) & asked]
    if len(named) != 1:
        return ""
    found = re.search(r"(\d+)\s*rupees", parts[named[0]])
    return found[1] if found else ""


_FAMILY = {"mother": 1, "father": 1, "brother": 1, "sister": 1, "uncle": 1, "aunt": 1, "wife": 1, "husband": 1, "friend": 1, "guest": 1, "visitor": 1, "teacher": 1, "professor": 1, "parents": 2, "grandparents": 2}


_A_SHARE = {"half": 2, "third": 3, "quarter": 4, "fifth": 5, "sixth": 6, "tenth": 10}


def _less_for_me(question: str, sources: Sequence[str]) -> List[str]:
    """ "I'm a student. What does a tent cost me for three nights?", when tents are 80 rupees a night and students pay half for them; "for members of the club a quarter less"."""
    asks = in_digits(question).lower()
    who = "students?" if re.search(r"\b(?:i'?m|i\s+am|as)\s+(?:a\s+)?student\b|\bi\s+study\s+(?:here|at\s+the\s+(?:college|school|university|institute))\b", asks) else "members?" if re.search(r"\b(?:i'?m|i\s+am|as)\s+(?:a\s+member|in\s+the\s+(?:[a-z]+\s+){0,2}club)\b", asks) else ""
    all_of_us = bool(re.search(r"\bwe(?:'re|\s+are)\s+(?:all\s+|both\s+)?students\b|\b\d+\s+students\s+(?:borrow|rent|take|share|need|want|use)\b", asks)) and not re.search(r"\b(?:friends?|others?|mother|father|sister|brother|parents|visitors?|guests?)\b", asks)
    who = "students?" if all_of_us else who
    if not who or not re.search(r"\b(?:costs?|pay|price|how\s+much)\b", asks) or not all_of_us and re.search(r"\b(?:we|us|both|together|friends?|and)\b", asks):
        return []
    for s in sources:
        text = digits(s)
        less = re.search(rf"\b{who}\b[^.;,\d]{{0,40}}?(?:\b(?:pay|only)\s+(half)(?:\s+(?:the\s+price\s+)?for\s+([a-z]{{3,}}?)s?)?\b|\b(?:a|one)\s+(half|third|quarter|fifth|sixth|tenth)\s+(?:less|off|cheaper)\b)|\b{who}\b[^.;,\d]{{0,40}}?(\d{{1,2}})\s*(?:percent|%)\s+(?:less|off|cheaper)\b", text, re.I)
        if not less:
            continue
        prices: List[Tuple[str, str]] = re.findall(r"(\d+)\s*rupees(?:\s+(?:an?|per|each)\s+(night|day|hour|week|month))?\b", text[:less.start()], re.I)
        if less[2]:
            prices = [found for other in sources for found in re.findall(rf"\b{less[2].lower()}s?\b[^.;,\d]{{0,30}}?(\d+)\s*rupees(?:\s+(?:an?|per|each)\s+(night|day|hour|week|month))?\b", digits(other), re.I)] if re.search(rf"\b{less[2]}s?\b", asks, re.I) else []
        if not prices and not less[2]:  # "Aprons cost 260 rupees. Students pay 15 percent less for everything except knives."
            but = re.search(r"\b(?:except|but\s+not|not\s+for)\b(.*)$", text[less.end():], re.I)
            things = {w.rstrip("s") for w in re.findall(r"[a-z]{4,}", asks)} - _NO_THING - {"student", "member"}
            if but and any(re.search(rf"\b{thing[:max(3, len(thing) - 2)]}", but[1], re.I) for thing in things):
                return []
            prices = [(n, unit) for other in sources for thing in things for n, unit in re.findall(rf"\b{thing}s?\b[^.;,\d]{{0,20}}?(\d+)\s*rupees(?:\s+(?:an?|per|each)\s+(night|day|hour|week|month))?\b", digits(other), re.I)]
        if len(set(prices)) != 1:
            return []
        price, unit = prices[0]
        often = re.search(rf"\b(\d{{1,2}})\s+{unit}s?\b", asks) if unit else None
        share = 1 - int(less[4]) / 100 if less[4] else 1 - 1 / _A_SHARE[(less[1] or less[3]).lower()]
        mine = round(int(price) * share, 2)
        of_it = next((n for other in sources if (n := _how_many_of_it(question, other, price)) > 1), 1)
        said = f"{price} rupees with {'half off' if less[1] else f'a {less[3]} less' if less[3] else f'{less[4]} percent less'} are {mine:g} rupees"
        return [said + (f" a {unit}, and {often[1]} {unit}s are {int(often[1]) * mine:g} rupees." if often and int(often[1]) > 1 else f" a {unit}." if unit else f", and {of_it} times {mine:g} = {of_it * mine:g} rupees." if of_it > 1 else ".")]
    return []


def _less_for_it(question: str, sources: Sequence[str]) -> List[str]:
    """ "How much is tea if I bring my own cup?", when whoever brings one pays 5 rupees less for tea, which costs 20 rupees."""
    for s in sources:
        less = re.search(r"\b(?:who(?:ever)?|those\s+who|if\s+you|anybody\s+who)\b([^.;]*?)\bpays?\s+(\d+)\s*rupees\s+less\s+for\s+(?:an?\s+|the\s+)?([a-z]{3,}),\s+which\s+costs?\s+(\d+)\s*rupees", digits(s), re.I)
        if less and re.search(rf"\b{less[3]}", question, re.I) and {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", less[1].lower())} & {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", question.lower())} - _NO_THING:
            return [f"{less[4]} rupees less {less[2]} rupees are {int(less[4]) - int(less[2])} rupees."]
    return []


def _half_of_it(question: str, sources: Sequence[str]) -> List[str]:
    """ "How much cheaper is half of a flat than a single room?", when a flat for two costs 8,400 rupees and a single room 5,000."""
    asked = re.search(r"\bhalf\s+(?:of\s+)?(?:an?|the)\s+(?:shared\s+|double\s+)?([a-z]{3,})\b(?:[^?]*?\bthan\s+an?\s+([a-z]+\s+)?([a-z]{3,})\b)?", question, re.I)
    if not asked:
        return []
    for s in sources:
        whole = re.search(rf"\b{asked[1]}\b[^.;,\d]{{0,20}}?\bcosts?\s+(\d+)\s*rupees", digits(s), re.I)
        if whole and int(whole[1]) % 2 == 0:
            half = int(whole[1]) // 2
            other = re.search(rf"\b{(asked[2] or '').strip()}\s*{asked[3]}\b(?:\s+costs?)?\s+(\d+)\s*rupees", digits(s), re.I) if asked[3] else None
            if asked[3] and not other:
                return []
            return [f"Half of {whole[1]} rupees are {half} rupees" + (f", and {other[1]} rupees are {abs(int(other[1]) - half)} rupees {'more' if int(other[1]) > half else 'less'}." if other else ".")]
    return []


def _one_part_of_it(question: str, sources: Sequence[str]) -> List[str]:
    """ "How much is one instalment if I pay in four?", when the fee is 34,000 rupees."""
    asks = in_digits(question).lower()
    if not re.search(r"\b(?:1|one|each|an?|every|per)\s+(?:single\s+)?(?:instal?lments?|parts?|rates?|payments?)\b", asks):
        return []
    parts = re.search(r"\b(?:in|into|of)\s+(\d{1,2})\b", asks) or next((m for s in sources if (m := re.search(r"\b(?:in|into)\s+(\d{1,2})\s+(?:equal\s+)?(?:instal?lments?|parts?|rates?|payments?)\b", in_digits(s), re.I))), None)
    fees = {int(n) for s in sources for n in re.findall(r"\b(?:fee|course|price|trip|rent|it)\s+(?:is|costs?)\s+(\d+)\s*rupees\b", digits(s), re.I)}
    if not parts or len(fees) != 1 or not 1 < int(parts[1]) < 13:
        return []
    fee = fees.pop()
    return [f"{fee} rupees in {parts[1]} parts are {round(fee / int(parts[1]), 2):g} rupees each."]


def _late_for_each(question: str, sources: Sequence[str]) -> List[str]:
    """ "Three books are five days late. What do I owe?", when every day late costs 4 rupees a book."""
    asks = in_digits(question).lower()
    late = re.search(r"\b(\d{1,3})\s+(day|week|hour)s?\s+(?:too\s+)?late\b", asks)
    if not late:
        return []
    for s in sources:
        each = re.search(rf"\b(?:every|each|an?)\s+{late[2]}\s+(?:too\s+)?late\s+costs?\s+(\d+)\s*rupees(?:\s+(?:an?|per|for\s+each|for\s+every|each)\s+([a-z]{{3,}}))?", digits(s), re.I)
        if each:
            many = re.search(rf"\b(\d{{1,3}})\s+(?:[a-z]+\s+)?{each[2]}s\b", asks) if each[2] else None
            n, one = int(many[1]) if many else 1, int(late[1]) * int(each[1])
            return [f"{late[1]} {late[2]}s at {each[1]} rupees are {one} rupees" + (f", and for {n} {each[2]}s {n} times {one} = {n * one} rupees." if n > 1 else ".")]
    return []


def _each_time(question: str, sources: Sequence[str]) -> List[str]:
    """ "I climb three times and need shoes each time. What do I pay?", when an entry costs 70 rupees and shoes are 25 rupees extra."""
    asks = in_digits(question).lower()
    often = re.search(r"\b(\d{1,2})\s+times\b[^.?!]*?\band\s+(?:i\s+|we\s+)?(?:need|want|rent|take|borrow|use)\s+(?:an?\s+|the\s+)?([a-z]{3,}?)s?\s+(?:each|every)\s+time\b", asks)
    if not often or not 1 < int(often[1]) < 40 or not re.search(r"\b(?:pay|costs?|price|how\s+much)\b", asks):
        return []
    for s in sources:
        more = re.search(rf"\b{often[2]}s?\s+(?:are|is|costs?)\s+(\d+)\s*rupees\s+(?:extra|more|on\s+top)\b", digits(s), re.I)
        if more:  # "extra" means: on top of the one price for going in, and that stands nearby
            once = {int(m[1]) for t in sources if not re.search(r"\b(?:lost|late|deposit)\b", t, re.I) for m in re.finditer(r"\b(?:an?|one|each|the|single)\s+(?:single\s+)?(?:entry|visit|ticket|session|ride|game|lesson)\s+(?:costs?|is)\s+(\d+)\s*rupees\b", digits(t), re.I)}
            if len(once) == 1:
                one = once.pop()
                both = one + int(more[1])
                return [f"{one} + {more[1]} = {both} rupees each time, and {often[1]} times {both} = {int(often[1]) * both} rupees."]
    return []


def _the_same_for_each(question: str, sources: Sequence[str]) -> List[str]:
    """ "Three of us have the menu with three courses and one drink each", when the menu costs 180 rupees with two courses and 240 with three, and drinks are 35: three times both."""
    asks = in_digits(question).lower()
    group = re.search(r"\b(\d{1,2})\s+of\s+us\b([^.?!]*?)\beach\b(?!\s+(?:day|week|month|hour|evening|time))", asks)
    if not group or not 1 < int(group[1]) < 50 or re.search(r"\b(?:or|than|cheaper|difference|instead|without|discount|share|split)\b", asks):
        return []
    parts = [re.sub(r"^\s*(?:have|take|want|order|need|buy|eat|rent)\s+", "", part) for part in re.split(r",|\band\b|\bplus\b", group[2]) if re.search(r"[a-z]{3,}", part)]
    if not 1 < len(parts) < 4 or any(int(n) != 1 for part in parts for n in re.findall(r"^\s*(\d+)", part)):
        return []
    prices = []
    for part in parts:
        noun = re.match(r"\s*(?:the|a|an|1|our)?\s*([a-z]{3,}?)s?\b", part)
        if not noun:
            return []
        found = set()
        for s in dict.fromkeys(sources):
            text = in_digits(digits(s)).lower()
            start = re.search(rf"\b{noun[1]}s?\s+(?:costs?|is|are)\s+", text)
            if not start:
                continue
            own = re.split(r"[;.]", text[start.end():])[0]
            several = re.findall(r"(\d+)\s*(?:rupees\s+)?with\s+(\d+)\b", own)
            asked = re.search(r"\bwith\s+(\d+)\b", part)
            if several:
                found |= {int(price) for price, size in several if asked and size == asked[1]}
            elif (one := re.match(r"(\d+)\s*rupees\b(?!\s+(?:an?|per|for)\b)", own)) and len(re.findall(r"\d+", own)) == 1:
                found.add(int(one[1]))
        if len(found) != 1:
            return []
        prices.append(found.pop())
    people, one = int(group[1]), sum(prices)
    return [f"For one person {' + '.join(map(str, prices))} = {one} rupees, and for {people} of you {people} times {one} = {people * one} rupees."]


def _basket(question: str, sources: Sequence[str]) -> List[str]:
    """
    "What do I pay for the camp if I need a sleeping bag for three nights?", when the camp costs 4,800 rupees and a sleeping bag 45 rupees a night: two
    things that are both in the question, each with a price of its own.
    """
    asks = re.sub(r"\bexams?\b", "examination", re.sub(r"\bblack\s+and\s+white\b", " ", in_digits(question).lower()))
    if not re.search(r"\b(?:and|with|plus|including|if\s+i\s+(?:also\s+)?(?:need|want|rent|take|borrow))\b", asks) or re.search(r"\b(?:or|than|cheaper|difference|instead|without|discount|late|how\s+many|save|saves|saving)\b|\band\s+(?:what|how|when|where|who|do|does|can|may|is|are)\b", asks):
        return []

    def one_of(word: str) -> str:
        return re.sub(r"(?<=[sxzh])es$", "", re.sub(r"ies$", "y", word)).rstrip("s")

    named = {one_of(w) for w in re.findall(r"[a-z]{3,}", asks)} - _NO_THING - {"member", "visitor", "guest", "adult"}  # who pays is no thing that is paid for
    things: Dict[str, Tuple[int, str]] = {}
    before = ""
    for s in dict.fromkeys(sources):
        text, end, last = digits(s).lower(), 0, ""
        for m in re.finditer(r"(\d+)\s*rupees(?:\s+(?:more\s+|extra\s+|on\s+top\s+)?(?:an?|per|each|for\s+(?:an?|each|every))\s+([a-z]+))?", text):
            about = text[end:m.start()]
            nouns = [w for w in (one_of(w) for w in re.findall(r"[a-z]{3,}", about)) if w in named]
            if re.search(r"\bstudents?\b", about) and end:  # "for students 90 rupees"
                if last and re.search(r"\bstudents?\b|\bi\s+study\b|\benrolled\b", asks):
                    things[last] = int(m[1]), things[last][1]
            else:
                if not nouns and not end and re.match(r"\s*it\s+costs?\b", text):
                    nouns = [w for w in (one_of(w) for w in re.findall(r"[a-z]{3,}", before)) if w in named]
                last = nouns[-1] if nouns else ""
                if last and things.get(last, (int(m[1]), ""))[0] != int(m[1]):  # two prices for the same thing
                    return []
                if last:
                    things[last] = int(m[1]), (m[2] or "").rstrip("s")
            end = m.end()
        before = text
    if len(things) != 2:
        return []
    for unit in {u for _, u in things.values() if u}:  # "food 120 rupees each evening", when the course has eight evenings and nobody said for how many
        if not all(u for _, u in things.values()) and not re.search(rf"\b\d+\s+{unit}", asks) and any(re.search(rf"\b\d+\s+(?:[a-z]+\s+)?{unit}s\b", in_digits(s), re.I) for s in sources):
            return []
    said, total, counted_in = [], 0, set()
    for noun, (price, unit) in things.items():
        own = next((int(n) for n in re.findall(rf"\b(\d{{1,2}})\s+(?:more\s+|other\s+|in\s+|[a-z]+\s+(?:of|in)\s+)?{noun}", asks)), 0)  # "3 sheets of cardboard"
        times = own or next((int(n) for n, u in re.findall(r"\b(\d{1,2})\s+([a-z]+)", asks) if unit and u.rstrip("s") == unit), 1)
        counted_in.add(times)
        said.append(f"{noun} {price} rupees" if times == 1 else f"{noun} {times} times {price} = {times * price} rupees")
        total += times * price
    if {int(n) for n in re.findall(r"(?<![\d:.,])(\d{1,4})(?![\d:.,%]|\s*(?:am|pm|rupees|percent|o'clock)\b)", asks)} - counted_in - {1}:  # a number of the question that is in none of it
        return []
    return [f"{said[0]}, {said[1]}, together {total} rupees."]


_NO_THING = frozenset("what will would does cost price much need want from with have that this pay together altogether rupee also each person day night week month year student more other extra set-up the and for two one may can you are get out our how who had was has its not but all per any".split())


def _another_price(question: str, n: int, sentence: str, sources: Sequence[str]) -> bool:
    """Whether another sentence has a price for the same thing too."""
    after = re.search(rf"\b{n}\s+((?:[a-z]+\s+){{0,2}}[a-z]+)", in_digits(question).lower())
    nouns = {w.rstrip("s")[:6] for w in re.findall(r"[a-z]{4,}", after[1])} - {"cost", "peopl", "people", "person"} if after else set()
    return any(nouns & {w.rstrip("s")[:6] for w in re.findall(r"[a-z]{4,}", s.lower())} and re.search(r"\d\s*rupees", digits(s)) and not re.search(r"\b(?:wins?|prizes?|deposit|scholarships?|earns?)\b", s, re.I) and digits(s).strip() != sentence.strip() and s.strip() not in sentence and sentence.strip() not in digits(s) for s in sources)


def _that_many(question: str, n: int, sentence: str) -> bool:
    """Whether what is counted is what has the price: three garden plots, or a ticket for each of 3 people, but not "in two parts"."""
    after = re.search(rf"\b{n}\s+((?:[a-z]+\s+){{0,2}}[a-z]+)", in_digits(question).lower())
    if not after or re.search(r"\b(?:of\s+(?:us|them|these|those)|people|persons|friends|students|guests|members|copies|pieces|times)\b", after[1]) or re.search(rf"\b(?:we\s+are|team\s+of|group\s+of)\s+{n}\b", in_digits(question).lower()):
        return True
    return any(w.rstrip("s")[:5] in {v.rstrip("s")[:5] for v in re.findall(r"[a-z]{4,}", sentence.lower())} - {"cost", "rupee", "with"} for w in re.findall(r"[a-z]{4,}", after[1]))


_ONLY_IF = re.compile(r"\b(?:otherwise|lost|loses?|losing|late|later|overdue|damaged?|dirty|unwashed|broken|penalty|fine|unless|cleaning|clean)\b", re.I)


def part_needed(question: str, sources: Sequence[str]) -> List[str]:
    """ "We are four, and only one of us studies here", when at least half of each group must study here."""
    text = in_digits(question)
    some = re.search(r"\bwe(?:'re|\s+are)\s+(?:a\s+(?:group|team|band)\s+of\s+)?(\d{1,2})\b[^.?!]*?\b(\d{1,2})\s+of\s+(?:us|them)\b", text, re.I)
    if not some or int(some[1]) <= int(some[2]):
        return []
    for s in sources:
        need = re.search(r"\bat\s+least\s+(?:(half)|a\s+(third|quarter)|(?:(\d)\s+)(thirds|quarters))\s+of\b", in_digits(s), re.I)
        if need:
            share = 0.5 if need[1] else {"third": 1 / 3, "quarter": 0.25}.get((need[2] or "").lower()) or int(need[3]) / (3 if need[4].lower() == "thirds" else 4)
            least = math.ceil(share * int(some[1]) - 1e-9)
            enough = int(some[2]) >= least
            return [f"{need[0][0].upper()}{need[0][1:]} {some[1]} are {least}, and {some[2]} {'is enough' if enough else 'is less, so that is not enough'}."]
    return []


def without_it(question: str, sources: Sequence[str]) -> List[str]:
    """ "How many cabins have no piano?", when there are 14 cabins, 5 of them with one."""
    asks = re.search(r"\bhow\s+many\s+(?:of\s+the\s+)?([a-z]{3,})\s+(?:(?:have|has|are|come|do|did)\s+)?(?:there\s+)?(?:no|not|without|don't\s+have|do\s+not\s+have)\s+(?:an?\s+|any\s+)?([a-z]{3,})", question, re.I)
    if not asks:
        return []
    for s in sources:
        found = re.search(rf"\b(\d+)\s+(?:[a-z]+\s+)?{re.escape(asks[1])}\b[^.;]*?[,;]?\s*(?:and\s+)?\b(\d+)\s+(?:of\s+(?:them|these|which)|{re.escape(asks[1])})\b[^.;]*?\b{re.escape(asks[2][:-1] if len(asks[2]) > 4 else asks[2])}", in_digits(s), re.I)
        if found and int(found[1]) > int(found[2]) and not re.search(r"\b(?:no|not|without)\b", found[0][found.start(2) - found.start():], re.I):
            return [f"{found[1]} - {found[2]} = {int(found[1]) - int(found[2])} {asks[1].lower()}."]
    return []


def the_rest(question: str, sources: Sequence[str]) -> List[str]:
    """ "The film counts for 70 percent of the mark, the report for the rest", when somebody asks for the report."""
    asked = set(re.findall(r"[a-z]{4,}", question.lower()))
    for s in sources:
        part = re.search(r"\b(\d{1,2})\s*(?:percent|%)([^.;]*?)[,;]\s*(?:and\s+)?([^.;,]*?)\b(?:for\s+)?(?:the\s+)?(?:rest|remainder)\b", digits(s), re.I)
        if part and asked & set(re.findall(r"[a-z]{4,}", part[3].lower())) and not re.search(r"\d", part[3]):
            return [f"The rest is 100 - {part[1]} = {100 - int(part[1])} percent."]
    return []


def _with_breakfast(question: str, nights: int, said: str, text: str) -> List[str]:
    """ "A double room for two nights with breakfast", when breakfast is 120 rupees for each person: every morning for everybody."""
    extra = re.search(r"\b(breakfast|dinner|lunch)\b[^.;,\d]{0,20}?(\d+)\s*rupees\s+(?:for\s+)?(?:an?|per|each|every)\s+(?:person|head|guest)\b", text, re.I)
    room = re.search(r"(\d+) rupees\.$", said)
    if not extra or not room or not re.search(rf"\b(?:with|including|and|plus)\s+{extra[1]}\b", question, re.I):
        return [said]
    heads = next((int(n) for n in re.findall(r"\b(\d{1,2})\s+(?:people|persons|adults|guests|of\s+us)\b", in_digits(question))), 0) or (2 if re.search(r"\bparents\b|\bdouble\b|\bboth\s+of\s+us\b|\b2\s+of\s+us\b", question, re.I) else 1 if re.search(r"\bsingle\b|\balone\b", question, re.I) else 0)
    if not heads:
        return [said]
    more = nights * heads * int(extra[2])
    times = f"{nights} mornings for {heads} people" if heads > 1 else f"{nights} mornings"
    return [f"{said[:-1]}, {extra[1].lower()} on {times} at {extra[2]} rupees is {more} rupees, together {int(room[1]) + more} rupees."]


_YOUNG = r"(?:children|child|kids?)\s+(?:under|below|younger\s+than|up\s+to)\s+(?:the\s+age\s+of\s+)?(\d{1,2})\b"
_FREE = r"(?:pay\s+nothing|are\s+free|is\s+free|for\s+free|free\s+of\s+charge|cost\s+nothing|free\s+for|nothing\s+for|get\s+in\s+free)"


def _children_free(question: str, sources: Sequence[str]) -> List[str]:
    """ "We are two adults and a six-year-old": when children under 10 pay nothing and everybody else 40 rupees."""
    asks = in_digits(re.sub(r"-(?=years?\b)", " ", question)).lower()
    if not re.search(r"\bpay\b|\bcosts?\b|\bprice\b|\bhow\s+much\b", asks):
        return []
    ages = [int(n) for n in re.findall(r"\b(\d{1,2})[\s-]+years?[\s-]+old\b", asks)] + [int(n) for n in re.findall(r"\b(?:children|child|kids?|sons?|daughters?|brothers?|sisters?|boys?|girls?|cousins?),?\s+(?:who\s+(?:is|are)\s+|(?:is|are)\s+|of\s+|aged?\s+)?(\d{1,2})\b(?!\s*(?:%|rupees|years?))", asks)]
    large = re.findall(r"\b(\d{1,2})\s+(?:adults|grown-ups|friends|parents|of\s+us)\b", asks)
    large_ones = sum(int(n) for n in large) + (1 if re.search(r"\b(?:i|me|myself)\s+and\b|\band\s+(?:i|me|myself)\b|\bwith\s+my\b", asks) else 0)
    for s in sources if ages and large_ones and not re.search(r"\bchildren\b(?!\s+(?:of|aged))|\bkids\b(?!\s+(?:of|aged))", asks) else []:
        young, others = re.search(_YOUNG, digits(s), re.I), re.search(r"\b(?:everybody\s+else|everyone\s+else|all\s+others|the\s+others|others|adults?)\b[^.;\d]{0,20}?(\d+)\s*rupees|(\d+)\s*rupees\b[^.;\d]{0,12}\b(?:for\s+)?(?:everybody\s+else|everyone\s+else|others|adults?)\b", digits(s), re.I)
        if young and others and re.search(_FREE, s, re.I):
            each, limit = int(others[1] or others[2]), int(young[1])
            pay = large_ones + sum(age > limit or (age == limit and "up to" not in young[0].lower()) for age in ages)
            return [f"{pay} of {large_ones + len(ages)} pay {each} rupees each, that is {pay * each} rupees; children under {limit} pay nothing."]
    return []


def _students_and_others(question: str, sources: Sequence[str]) -> List[str]:
    """ "We are 4 students and my mother": when a menu costs 260 rupees, for students 140 rupees."""
    asks = in_digits(question).lower()
    students = re.search(r"\b(\d{1,2})\s+students\b", asks) or re.search(r"\b(?:i\s+study|i'?\s?a?m\s+(?:a\s+)?student)\b(?:\s+here)?()", asks) or re.search(r"\b(?:i|me),?\s+an?\s+(?:student|member)\b(?:\s+here)?()", asks)
    if not students:
        return []
    if not students[1] and not re.search(r"\b(?:together|both|all|we|us|in\s+total|altogether|and\s+(?:i|me)|(?:i|me)\s+and)\b", asks):
        return []
    rest = asks[:students.start()] + asks[students.end():]
    others = sum(int(n) for n in re.findall(r"\b(\d{1,2})\s+(?:guests|visitors|adults|teachers|professors|parents|friends|(?:(?:little|small|young(?:er)?|older|big)\s+)?(?:cousins|brothers|sisters|uncles|aunts|children|kids|nephews|nieces))\b(?!\s+who\s+(?:also\s+)?study)", rest))
    others += sum(n for word, n in _FAMILY.items() if re.search(rf"\b(?:my|our|an?|her|his)\s+(?:\w+\s+)?{word}\b", rest))
    if students[1] and int(students[1]) > 1 and not others and not re.search(r"\d", rest):  # only students: "a ticket costs 90 rupees, for students 35 rupees"
        theirs = {found[1] for s in sources if (found := re.search(r"\d+\s*rupees\b[^.;\d]{0,30}?\bstudents?\b[^.;,\d]{0,20}?(\d+)\s*rupees(?!\s+(?:an?|per|each)\b)", digits(s), re.I))}
        return [f"{students[1]} times {min(theirs)} rupees is {int(students[1]) * int(min(theirs))} rupees."] if len(theirs) == 1 else []
    for s in sources if others else []:
        price = re.search(r"(\d+)\s*rupees\b[^.;\d]{0,30}?\bstudents?\b[^.;,\d]{0,20}?(\d+)\s*rupees", digits(s), re.I)
        a_night = re.search(r"(\d+)\s*rupees\s+(?:a\s+(night|day)\s+)?for\s+(?:students|members)\b[^.;,\d]{0,30}?(\d+)\s*rupees\s+(?:a\s+(?:night|day)\s+)?for\s+(?:others|other\s+people|guests|visitors|everybody\s+else)\b", digits(s), re.I)
        if a_night and not price:  # "150 rupees a night for members of the college and 260 rupees for others"
            long = re.search(rf"\b(\d{{1,2}})\s+{a_night[2]}s?\b", asks) if a_night[2] else None
            if a_night[2] and not long:
                return []
            n, own, full, nights = int(students[1] or 1), int(a_night[1]), int(a_night[3]), int(long[1]) if long else 1
            one = n * own + others * full
            said = f"{n} at {own} rupees and {others} at {full} rupees are {one} rupees"
            return [said + (f", and {nights} {a_night[2]}s are {nights * one} rupees." if nights > 1 else ".")]
        if price:
            n, full, theirs = int(students[1] or 1), int(price[1]), int(price[2])
            return [f"{n} student{'s' if n > 1 else ''} at {theirs} rupees are {n * theirs} rupees, {others} at {full} rupees {'is' if others == 1 else 'are'} {others * full} rupees, together {n * theirs + others * full} rupees."]
    return []


def _of_each(question: str, sources: Sequence[str]) -> List[str]:
    """ "What would two sandwiches and one juice cost?", when a juice costs 35 rupees and a sandwich 55 rupees."""
    if re.search(r"\b(?:place|seat|bed|spot|half)\s+(?:in|of)\s+(?:an?|one)\b", question, re.I):  # one thing and not two
        return []
    items = {}
    for n, noun in re.findall(r"\b(\d{1,2}|an?|one)\s+([a-z]{3,})\b", question.lower()):
        if not unit_at(noun) and not unit_at(noun.rstrip("s")) and not re.match(r"(?:nights?$|[a-z]{3,}ed$|student|person|people|guest|visitor|member|friend|adult|child|teacher|professor|cours|somebody|someone)", noun):  # who pays, and the courses of a menu
            items[re.sub(r"(?:(?<=[sxzh])es|(?<=[^s])s)$", "", noun)] = int(n) if n.isdigit() else 1
    each = re.search(r"\b(?:an?|one)\s+((?:[a-z]+\s+)?[a-z]{3,})\s+costs?\b[^.?]*\bfor\s+(\d{1,2})\s+(?:people|persons|students|guests|adults|friends|of\s+us)\b", question.lower())
    if each and int(each[2]) > 1:  # "What does a full meal cost for 4 people?"
        for sentence in sources:
            if price := re.search(rf"\b{re.escape(each[1])}\b[^.;,\d]{{0,30}}?(\d+)\s*rupees?\b", digits(sentence).lower()):
                return [f"{each[2]} times {price[1]} rupees is {int(each[2]) * int(price[1])} rupees."]
    if len(items) < 2:
        return []
    for sentence in sources:
        costs = {noun: found[1] for noun in items if (found := re.search(rf"\b{re.escape(noun)}(?:e?s)?\b[^.;,\d]{{0,30}}?(\d+)\s*rupees?\b(?!\s*(?:an?|per|each)\b)", digits(sentence).lower()))}
        if len(costs) == len(items):
            total = sum(n * int(costs[noun]) for noun, n in items.items())
            return [" and ".join(f"{n} {noun} for {n * int(costs[noun])} rupees" for noun, n in items.items()) + f" are {total} rupees together."]
    return []


# ---- Times of day ----
class Clock(NamedTuple):
    hour: int
    minute: int
    half: str  # "am", "pm", or "" if it is not said


_TIME = re.compile(
    r"(?<![\w:.,])(\d{1,2})(?:\s*[:.]\s*([0-5]\d)(?!\d)|\s*(?:h|uhr|heures?|baje|baj\s?kar|बजकर|वाजून|વાગીને|வ)\s*([0-5]\d)(?!\d))?"
    r"(?P<mark>\s*(?:h\b|uhr\b|o'?clock\b|baje\b|बजे|वाजत|વાગ્ય|மணி|টা))?\s*(?P<half>a\.?\s?m\b\.?|p\.?\s?m\b\.?)?", re.I)
_MORNING = re.compile(r"\b(?:morning|morgens|vormittags|matin|subah|de la mañana)\b|सुबह|सकाळ|સવાર|காலை|সকাল", re.I)
_AT_NIGHT = re.compile(r"\b(?:night|nachts|nuit|noche|raat)\b|रात|રાત|இரவு|রাত", re.I)
_EVENING = re.compile(r"\b(?:evening|night|afternoon|abends|nachts|nachmittags|soir|après-midi|noche|tarde|raat|shaam|sham|dopahar)\b|रात|शाम|दोपहर|संध्याकाळ|सायंकाळ|दुपार|રાત|સાંજ|બપોર|இரவு|மாலை|রাত|সন্ধ্যা|বিকেল|বিকাল", re.I)


_A_NUMBER_OF = re.compile(r"\s*(?:tents?|books?|maps?|rooms?|tickets?|seats?|looms?|tries|chairs?|tables?|students?|people|persons|friends?|guests?|visitors?|members?|entries|cards?|beds?|boats?|pages?|copies|pairs?|of\s+(?:us|them))\b", re.I)
_AT_A_TIME = re.compile(r"\b(?:at|by|until|till|from|before|after|around|since)\s+$", re.I)


def clocks(text: str) -> List[Clock]:
    """Every number that can be a time of day. A single number counts too, because "until 21" can be one."""
    text = digits(text)
    found = []
    for m in _TIME.finditer(text):
        hour, minute = int(m[1]), int(m[2] or m[3] or 0)
        if hour > 24 or not (m[2] or m[3] or m["mark"] or m["half"]) and re.match(r"\s*(?:single\s+|whole\s+)?(?:evenings?|nights?|mornings?|afternoons?)\b", text[m.end():], re.I):  # "one evening" is no time
            continue
        if not (m[2] or m[3] or m["mark"] or m["half"]) and _A_NUMBER_OF.match(text[m.end():]) and not _AT_A_TIME.search(text[:m.start()]):  # "one tent for four nights"
            continue
        half = (m["half"] or "").lower().replace(".", "").replace(" ", "")
        if not half and 1 <= hour <= 4 and len(m[1]) == 1 and (m[2] or m[3] or m["mark"] or re.search(r"\b(?:at|around|about|by|past)\s+$", text[:m.start()], re.I)) and re.search(r"\blunch\b", text, re.I):  # nobody has lunch at 2:30 in the night
            half = "pm"
        if not half and hour <= 12:
            sentence = re.split(r"[.!?।;,](?!\d)", text[: m.start()])[-1][-24:] + "|" + re.split(r"[.!?।;,](?!\d)", text[m.end():])[0][:16]
            early, late = bool(_MORNING.search(sentence)), bool(_EVENING.search(sentence))
            half = "" if early == late else "am" if early else "pm"
            if half == "pm" and 1 <= hour <= 4 and _AT_NIGHT.search(sentence):  # "2 at night" is before the morning
                half = "am"
        found.append(Clock(hour % 24, minute, half))
    return found


def is_time(said: Clock, clock: str) -> bool:
    """9:45 pm is 21:45, and so is 9:45 if nobody says which half of the day is meant. 9:45 am is not."""
    hour, minute = (int(x) for x in clock.split(":"))
    if said.minute != minute:
        return False
    half = "pm" if hour >= 12 else "am"
    return said.hour == hour and (said.hour > 12 or said.half in ("", half)) or said.hour % 12 == hour % 12 and said.hour <= 12 and said.half in ("", half)


# ---- Numbers that are written as words ----
def _words() -> Dict[str, int]:
    found: Dict[str, int] = {}
    en1 = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
    de1 = "eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn sechzehn siebzehn achtzehn neunzehn".split()
    es1 = "uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciséis diecisiete dieciocho diecinueve veinte veintiuno veintidós veintitrés veinticuatro veinticinco veintiséis veintisiete veintiocho veintinueve".split()
    fr1 = "un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize dix-sept dix-huit dix-neuf".split()
    for ones in (en1, de1, es1, fr1):
        found.update({w: n for n, w in enumerate(ones, 1)})
    for n, (en, de, es) in enumerate(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), "zwanzig dreißig vierzig fünfzig sechzig siebzig achtzig neunzig".split(),
                                         "veinte treinta cuarenta cincuenta sesenta setenta ochenta noventa".split()), 2):
        found.update({en: 10 * n, de: 10 * n, es: 10 * n})
        for one in range(1, 10):
            found.update({f"{en}-{en1[one - 1]}": 10 * n + one, f"{en} {en1[one - 1]}": 10 * n + one, f"{'ein' if one == 1 else de1[one - 1]}und{de}": 10 * n + one, f"{es} y {es1[one - 1]}": 10 * n + one})
    for tens, start in (("vingt", 20), ("trente", 30), ("quarante", 40), ("cinquante", 50), ("soixante", 60)):
        found.update({tens: start, f"{tens} et un": start + 1, **{f"{tens}-{fr1[one - 1]}": start + one for one in range(2, 10)}})
    found.update({"soixante-quinze": 75, "soixante-dix": 70, "quatre-vingts": 80, "quatre-vingt-dix": 90})
    for n in range(2, 10):
        found.update({f"{en1[n - 1]} hundred": 100 * n, f"{de1[n - 1]}hundert": 100 * n, f"{fr1[n - 1]} cents": 100 * n})
    found.update({"hundred": 100, "hundert": 100, "einhundert": 100, "cent": 100, "cien": 100, "doscientos": 200, "trescientos": 300, "trescientas": 300, "cuatrocientos": 400, "quinientos": 500, "quinientas": 500, "seiscientos": 600, "seiscientas": 600, "novecientos": 900, "novecientas": 900, "half an hour": 30})
    for numbers, words in (
        ((1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 14, 15, 20, 21, 24, 30, 40, 45, 50, 60, 75, 90), "एक दो तीन चार पाँच छह सात आठ नौ दस बारह चौदह पंद्रह बीस इक्कीस चौबीस तीस चालीस पैंतालीस पचास साठ पचहत्तर नब्बे"),
        ((1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 14, 15, 20, 21, 24, 30, 40, 45, 50, 60, 75, 90), "एक दोन तीन चार पाच सहा सात आठ नऊ दहा बारा चौदा पंधरा वीस एकवीस चोवीस तीस चाळीस पंचेचाळीस पन्नास साठ पंच्याहत्तर नव्वद"),
        ((1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 14, 15, 20, 21, 24, 30, 40, 45, 50, 60, 75, 90), "એક બે ત્રણ ચાર પાંચ છ સાત આઠ નવ દસ બાર ચૌદ પંદર વીસ એકવીસ ચોવીસ ત્રીસ ચાલીસ પિસ્તાલીસ પચાસ સાઠ પંચોતેર નેવું"),
        ((1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 14, 15, 20, 30, 40, 45, 50, 60, 75, 90), "ஒன்று இரண்டு மூன்று நான்கு ஐந்து ஆறு ஏழு எட்டு ஒன்பது பத்து பன்னிரண்டு பதினான்கு பதினைந்து இருபது முப்பது நாற்பது நாற்பத்தைந்து ஐம்பது அறுபது எழுபத்தைந்து தொண்ணூறு"),
        ((1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 14, 15, 20, 21, 24, 30, 40, 45, 50, 60, 75, 90), "এক দুই তিন চার পাঁচ ছয় সাত আট নয় দশ বারো চৌদ্দ পনেরো বিশ একুশ চব্বিশ ত্রিশ চল্লিশ পঁয়তাল্লিশ পঞ্চাশ ষাট পঁচাত্তর নব্বই"),
        ((1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15, 20, 30, 40, 50, 60), "ek do teen char paanch chhe saat aath nau das pandrah bees tees chalis pachas saath")):
        found.update({w: n for n, w in zip(numbers, words.split()) if w not in ("do",)})  # "do" is English far more often
    return found


_WORDS = _words()
# Words that mean something else in another language, and are a number only beside these: "can be renewed once", "das Museum", "bees in the hall", "doston ke saath"
_ONLY_BESIDE = ((re.compile(r"(?<=\blas\s)once\b|\bonce(?=\s+(?:horas?|d[ií]as?|semanas?|meses|minutos?|personas?|estudiantes|alumnos|rupias|euros?|libros|y\s+media|en\s+punto|de\s+la)\b)", re.I), 11),
                *((re.compile(rf"\b{w}(?=\s+(?:baje|din|dino|log|logon|rupaye|rupay|rupee|ghante|ghanton|minute|minat|hafte|mahine|students?|chhatra|kamre|kitab\w*|saal)\b)", re.I), n) for w, n in (("das", 10), ("bees", 20), ("tees", 30), ("saath", 60))))
for _word in ("once", "das", "bees", "tees", "saath"):
    _WORDS.pop(_word, None)
# "a single one 360 rupees" is not 1360 rupees
_WORD = re.compile(r"(?<![\w\u0900-\u0dff-])(?!one\s+\d)(?:" + "|".join(re.escape(w) for w in sorted(_WORDS, key=len, reverse=True)) + r")(?![\w\u0900-\u0dff]|-\w)", re.I)


_SPANS = ((re.compile(r"\bhalf\s+a\s+year\b", re.I), "6 months"), (re.compile(r"\bhalf\s+an\s+hour\b", re.I), "30 minutes"), (re.compile(r"\ba\s+fortnight\b", re.I), "14 days"),
          (re.compile(r"\ba\s+(?:whole|full)\s+year\b", re.I), "12 months"))


def in_digits(text: str) -> str:
    """Numbers that are written as words as digits: "forty-five days" is "45 days"."""
    for written, meant in _SPANS:
        text = written.sub(meant, text)
    for written, number in _ONLY_BESIDE:
        text = written.sub(str(number), text)
    return _WORD.sub(lambda m: str(_WORDS[m[0].lower()]), digits(text))


def other_unit(number: str, units: "set[str]", text: str) -> Optional[str]:
    """The unit that this number has in the text, if it is said only with units that are none of `units`."""
    said = [unit for n, unit in quantities(text) if n == number]
    near = {"hour": "clock", "clock": "hour"}  # "19 heures" and "19 Uhr" are times
    wrong = [unit for unit in said if unit and unit not in units and near.get(unit) not in units]
    return wrong[0] if wrong and len(wrong) == len(said) else None


_HALF_PAST = (
    (re.compile(r"\bhalf\s+past\s+(\d{1,2})\b", re.I), 0, "30"), (re.compile(r"\bquarter\s+past\s+(\d{1,2})\b", re.I), 0, "15"), (re.compile(r"\bquarter\s+to\s+(\d{1,2})\b", re.I), -1, "45"),
    (re.compile(r"\bhalb\s+(\d{1,2})\b", re.I), -1, "30"), (re.compile(r"\b(\d{1,2})\s+y\s+media\b", re.I), 0, "30"), (re.compile(r"\b(\d{1,2})\s+heures?\s+et\s+demie\b", re.I), 0, "30"),
    (re.compile(r"(?:\bs(?:a|aa)[dr]?dh?[ea]|साढ़े|साढे|साडे|સાડા)\s+(\d{1,2})(?!\d)", re.I), 0, "30"),
)


def half_hours(text: str) -> str:
    """ "half past 5" as 5:30, also in German, Spanish, French, Hindi, Marathi and Gujarati."""
    text = re.sub(r"\bhalf\s+past\s+(midnight|noon)\b", lambda m: "00:30" if m[1].lower() == "midnight" else "12:30", text, flags=re.I)
    text = re.sub(r"\b(?:a\s+)?quarter\s+past\s+(midnight|noon)\b", lambda m: "00:15" if m[1].lower() == "midnight" else "12:15", text, flags=re.I)
    if re.search(r"\b(?:half|quarter)\s+(?:past|to)\s+[1-5]\b", text, re.I) and not re.search(r"\b(?:morning|night|afternoon|evening|a\.?m|p\.?m|midnight|early)\b", text, re.I):  # nobody asks an office about half past three in the night
        text = re.sub(r"\b(half|quarter)\s+(past|to)\s+([1-5])\b(?!\s*(?:a\.?m|p\.?m))", lambda m: f"{int(m[3]) + 12 - (m[2].lower() == 'to')}:{'30' if m[1].lower() == 'half' else '15' if m[2].lower() == 'past' else '45'}", text, flags=re.I)
    for pattern, hours, minutes in _HALF_PAST:
        text = pattern.sub(lambda m, more=hours, at=minutes: f"{(int(m[1]) + more) % 24 or 12}:{at}", text)  # type: ignore[misc]
    return text


def _minutes(said: Clock) -> int:
    hour = said.hour % 12 + (12 if said.half == "pm" else 0) if said.half and said.hour <= 12 else said.hour
    return hour * 60 + said.minute


_URGENT = re.compile(r"\b(?:emergenc\w+|urgent\w*|very\s+(?:ill|sick)|badly|dying|bleed\w*|accident|serious\w*|collapsed|unconscious|terrible\s+pain|can'?t\s+breathe|hit\s+by)\b", re.I)


def times_compared(question: str, sources: Sequence[str]) -> List[str]:
    """ "19:00 is later than 18:30", for "I bring it back at 7 in the evening, does that cost extra?". Only times that are clear: with am, pm, evening, or written 18:30."""
    text = half_hours(in_digits(question))  # "eleven in the morning" and "half past five in the afternoon" as well
    asked = [_minutes(c) for c in clocks(text) if c.half or re.search(rf"(?<!\d)0?{c.hour}[:.]{c.minute:02d}(?!\d)", text)]
    if not asked and (bare := re.search(r"\bat\s+(\d{1,2})\b(?=\s*(?:[,;?!]|\.(?!\d)|$)|\s+(?:and|or|will|is|can|on|in\s+the|tomorrow|today|but|so)\b)", text, re.I)) and int(bare[1]) in (1, 2, 3, 4, 5, 8, 9, 10, 11, 12):
        asked = [60 * (int(bare[1]) + (12 if int(bare[1]) < 6 else 0))]  # "I bring it on Wednesday at 11"
    if not asked or re.search(r"\b(?:start|begin|leave|go)\b[^.?!]*\bat\s+the\s+latest\b", text, re.I):  # that has to be worked out backwards
        return []
    said, seen = [], []
    for sentence in dict.fromkeys(re.sub(r"(?<![\d:])(\d:[0-5]\d)(?![\d:])", r"0\1", s) for s in sources):
        theirs = [int(h) * 60 + int(m) for h, m in re.findall(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])", sentence)]
        always = re.search(r"\b(emergenc\w+|urgent\s+\w+|accidents?)\b[^.;]{0,40}\b(?:at\s+any\s+(?:hour|time)|any\s+time|day\s+and\s+night|24\s+hours|around\s+the\s+clock)", sentence, re.I)
        if always and _URGENT.search(question):  # "My goat is very ill and it's 2 at night"
            return [f"{always[1].capitalize()} are not bound to these hours."]
        if not theirs or any(sentence in other or other in sentence for other in seen):
            continue
        seen.append(sentence)
        nights = [t for t in dict.fromkeys(theirs) if t < 5 * 60 and re.search(rf"\b(?:until|till|closes\s+at|to)\s+0?{t // 60}:{t % 60:02d}", sentence, re.I)]
        if nights and any(a > 12 * 60 for a in asked):  # open until 01:30: 23:00 is before that
            said.append((sentence, [f"{a // 60:02d}:{a % 60:02d} is before {t // 60:02d}:{t % 60:02d} of the next morning, so that is within the limit." for a in dict.fromkeys(asked) if a > 12 * 60 for t in nights][:3]))
            if len(said) == 2:
                break
            continue
        opens = min((t for t in theirs if t > 12 * 60), default=0)
        if nights and opens and all(a < 5 * 60 for a in asked):  # from 17:30 to 01:15: half past midnight is between them
            said.append((sentence, [f"{a // 60:02d}:{a % 60:02d} at night is {'after' if a > max(nights) else 'before'} {max(nights) // 60:02d}:{max(nights) % 60:02d} of the same night, so that is {'too late' if a > max(nights) else f'still between {opens // 60:02d}:{opens % 60:02d} and {max(nights) // 60:02d}:{max(nights) % 60:02d}'}." for a in dict.fromkeys(asked)][:3]))
            if len(said) == 2:
                break
            continue
        said.append((sentence, [f"{a // 60:02d}:{a % 60:02d} is {'later' if a > t else 'earlier'} than {t // 60:02d}:{t % 60:02d}{_so_at(sentence, f'{t // 60:02d}:{t % 60:02d}', a > t)}." for a in dict.fromkeys(asked) for t in dict.fromkeys(theirs) if a != t][:3]))
        if len(said) == 2:
            break
    if len(said) < 2:
        return said[0][1] if said else []
    # Two sentences with times: the model has to see which comparison belongs to which rule
    return [f"With \"{sentence[:160]}\": {' '.join(found)}" for sentence, found in said if found]
