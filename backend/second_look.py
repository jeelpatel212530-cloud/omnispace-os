"""
A model that can think before it answers (gemma4, qwen3:14b) works out a new sum far better that way, and takes several times as long. So the assistant
lets it answer at once, and has it think only where a sum or a date is asked for (`LOCAL_LLM_THINKING=sums`).
Also where the program has a line of its own: in new words that line is wrong more often than the model after thinking.
Measured on open sums without any help of the program, 1 January 2027, `gemma4:12b`: see docs/training_the_model.md.
"""

import re
from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Sequence, Set

from backend.knowledge import words
from backend.other_languages import weekdays_in
from backend.prompts import WORK_OUT
from backend.quantities import digits, in_digits
from backend.steps import dates_in

_NUMBER_WANTED = re.compile(r"\bhow\s+(?:much|many|long|late|early|often|far|old|big|high|large|heavy)\b|\b(?:when|until|till|deadline)\b|\b(?:what|which)\s+(?:time|days?|dates?|weekdays?|hours?|year|month|percentage|total|sum)\b"
                            r"|\bwhat\b[^?]*\b(?:costs?|pay|price|fee|deposit|rent|amount|refund|discount|owe|get|earn|left|come\s+to|charged?|day|date|time|bill|fine|spend|saves?|bring)\b"
                            r"|\bwhat(?:'s|\s+(?:is|are|does|do|would|will))\s+(?:that|it|this|they|the\s+(?:latest|earliest))\b", re.I)
_TO_RECKON = re.compile(r"\b(?:altogether|together|total|sum|more|less|fewer|cheaper|dearer|save[sd]?|difference|each|every|per|apiece|left|still|rest|remain\w*|over|ends?|finish\w*|back|again|both|all|enough|late|early|too|latest|earliest|last"
                        r"|twice|double|half|quarter|third|if|with|without|including|plus|and|than|longer|shorter|dozen|pair|couple|week|month|year|arriv\w*|reach\w*|get\s+(?:there|to|home)|return\w*|before|after|between|in\s+advance|ahead|whole|we|us|not|(?:mon|tues|wednes|thurs|fri|satur|sun)days?)\b|n't\b", re.I)

# A sentence of a document that says a number only by way of another one: "a fifth less", "ten days before", "two months' rent", "more than", "the first ... each further"
_RELATES = re.compile(r"%|\b(?:percent|per\s+cent|half|third|quarter|fifth|tenth|twice|double|less|more|off|extra|additional(?:ly)?|plus|on\s+top|cheaper|dearer|reduced|every|each|others?|everybody\s+else|instead|from\s+the\s+\w+\s+(?:on|one)|at\s+(?:least|most)|up\s+to|or\s+more|only\s+for"
                      r"|(?:minutes?|hours?|days?|weeks?|months?|years?)'?\s+(?:before|after|earlier|later|ahead|in\s+advance|rent|from)|(?:before|after)\s+(?:the|it|that|this|closing|opening))\b", re.I)


_A_ROOM = re.compile(r"\b[A-Z]{1,4}[ -]?\d{1,4}[A-Za-z]?\b")


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.:]\d+)?", in_digits(digits(text))))


def taken_from(told: List[str], answer: str, sources: Dict[str, str]) -> List[str]:
    """What the campus data said and the answer uses: a number, a time or a room that is in none of the documents."""
    given = " ".join(sources.values())
    said = (_numbers(answer) | set(_A_ROOM.findall(answer))) - _numbers(given) - set(_A_ROOM.findall(given))
    return [text for text in dict.fromkeys(told) if said & (_numbers(text) | set(_A_ROOM.findall(text)))]


def is_worth_it(question: str, answer: str, sources: Dict[str, str], before: str = "", told: Sequence[str] = ()) -> bool:
    """Whether something has to be worked out. `question` in English, `before`: the one it goes on from, `told`: what the campus data said. What only has to be looked up is answered at once, and stays."""
    known = " ".join(sources.values())
    if not re.search(r"\d", known):
        return False
    asked, wanted = _numbers(question), bool(_NUMBER_WANTED.search(f"{before} {question}"))
    if _numbers(answer) - _numbers(known) - _numbers(" ".join(told)) - asked:  # it has reckoned itself
        return True
    if wanted and not re.search(r"\d", answer):
        return True
    if asked or wanted and (before or _TO_RECKON.search(question)):
        return True
    said, about = _numbers(answer), set(words(question))  # "How much deposit do I pay for a single room?": "The deposit is two months' rent"
    return wanted and any(_RELATES.search(s) and (said & _numbers(s) or about & set(words(s))) for s in re.split(r"(?<=[.!?])\s+", known))


def to_work_out(question: str, before: str, sources: Dict[str, str], name: str, now: str) -> List[Dict[str, Any]]:
    """What the model is asked: only the documents and the question, and nothing of its first answer."""
    documents = "\n\n".join(f"[{source}]\n{text}" for source, text in sources.items())
    sooner = f"Before this the same person asked: {before}\n" if before else ""
    return [{"role": "system", "content": WORK_OUT.text.format(name=name, now=now)}, {"role": "user", "content": f"{documents}\n\n{sooner}Question: {question}"}]


def showed_its_sum(first: str, question: str, sources: Dict[str, str]) -> bool:
    """"You save 50 rupees by paying 400 for five workshops instead of 90 each time": one new number, and two or more of the documents that it comes from. Nothing known after thinking does not take that away."""
    said, known, asked = _numbers(first), _numbers(" ".join(sources.values())), _numbers(question)
    return len(said - known - asked) == 1 and len(said & known) >= 2


def _days(text: str) -> set[str]:
    """The days of the week, and every number with the word after it: "13 March", "6 de febrero", "13. März"."""
    return weekdays_in(text) | {f"{n} {word.lower()}" for n, word in re.findall(r"(\d+)\.?\s+(?:de\s+|of\s+)?([^\W\d_]{3,})", digits(text))}


def says_the_same(one: str, other: str, question: str = "") -> bool:
    """The same numbers and the same days, and no yes against a no: then the first answer stays. What only the question says need not be said again."""
    yes, no = r"\W*(?:yes|ja|oui|s[íi])\b", r"\W*(?:no|nein|non)\b"
    against = re.match(yes, one, re.I) and re.match(no, other, re.I) or re.match(no, one, re.I) and re.match(yes, other, re.I)
    days, others = _days(one), _days(other)  # "on 13 March" from "6 February", and after thinking "on 6 March"
    return not against and bool(_numbers(other)) and _numbers(other) - _numbers(question) == _numbers(one) - _numbers(question) and others <= days


def _spans(text: str) -> Set[int]:
    return {int(n) * (7 if unit.startswith("w") else 1) for n, unit in re.findall(r"(?<![\d.,:])(\d{1,3})\s+(days?|weeks?)\b", text)}


def _moved(starts: Iterable[date], spans: Iterable[int]) -> Set[date]:
    return {start + timedelta(days=way * span) for start in starts for span in spans for way in (1, -1)}


def showed_its_day(first: str, thought: str, sources: Dict[str, str]) -> bool:
    """"Five weeks before it begins on 10 May, so by 5 April", and after thinking only "by 3 April": that day is no step away from any day of the documents. So the first answer stays.
    A day more or less is no mistake, because it can be counted in two ways. Only for days that are written as in English."""
    one, other, given = (in_digits(digits(text)).lower() for text in (first, thought, " ".join(sources.values())))
    known, spans = set(dates_in(given)), _spans(given)
    shown, said = set(dates_in(one)) - known, set(dates_in(other)) - known
    if len(shown) != 1 or len(said) != 1 or shown == said or not shown <= _moved(set(dates_in(one)) & known, _spans(one) & spans):
        return False
    once = _moved(known, spans)
    return all(abs((day - possible).days) > 1 for day in said for possible in once | _moved(once, spans))
