"""
Sums that are asked for in few words, after all the other rules had nothing to say: a room with internet, the difference between two prices, all three
prizes, how many tours a large group needs, what is left to pay on the day, and the deposit for several things.
Only what stands clearly in one document is worked out. Otherwise nothing is said, and the model answers by itself.
"""

import re
from math import ceil
from typing import List, Sequence, Set, Tuple

from backend.quantities import digits, in_digits

_NO_THING = frozenset("what does cost costs much more less cheaper dearer with without have from your that this will would when where which about month year "
                      "rupees price prices together altogether total need want take takes each every another extra other normal still must should could".split())
_SENTENCES = re.compile(r"(?<=[.!?])\s+")


def _stems(text: str) -> Set[str]:
    return {w.removesuffix("s")[:6] for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in _NO_THING}


def _prices(text: str) -> List[Tuple[int, Set[str]]]:
    """Each price of a sentence with the words that stand around it, as far as the next comma: "on waterproof paper 190 rupees"."""
    found = []
    for clause in re.split(r",\s+|;\s*|\.\s+|\s+and\s+(?=[^,.;]*\d+\s*rupees)", digits(in_digits(text))):
        money = re.findall(r"(\d+)\s*rupees\b", clause, re.I)
        if len(money) == 1:
            found.append((int(money[0]), _stems(clause)))
    return found


def how_many_groups(question: str, passages: Sequence[str]) -> List[str]:
    """ "We are 30 visitors. How many tours do we need?", when a tour is for up to 15 people."""
    wanted = re.search(r"\bhow\s+many\s+([a-z]{4,}?)s\b(?:\s+\w+){0,2}\s+(?:need|book|have\s+to|must|order|rent)\b", question, re.I)
    people = re.findall(r"\b(\d{1,3})\s+(?:\w+\s+)?(?:people|persons|visitors|students|guests|children|adults|friends|of\s+us)\b|\bwe\s+are\s+(\d{1,3})\b", in_digits(question), re.I)
    heads = {int(a or b) for a, b in people}
    if not wanted or len(heads) != 1:
        return []
    n = heads.pop()
    for text in passages:
        for s in _SENTENCES.split(in_digits(text)):
            holds = re.search(rf"\b{wanted[1]}s?\b[^.;]*?\b(?:for|sleeps?|holds?|takes?|seats?)\s+(?:up\s+to\s+|at\s+most\s+)?(\d{{1,3}})\s+(?:people|persons|visitors|students|guests)\b", s, re.I)
            if holds and int(holds[1]) > 0:
                many = ceil(n / int(holds[1]))
                return [f"{n} people with at most {holds[1]} in each {wanted[1].lower()} need {many} {wanted[1].lower()}{'s' if many != 1 else ''}."]
    return []


def _with_something(question: str, passages: Sequence[str]) -> List[str]:
    """ "What does a place in a double room with internet cost a month?", when internet is another 180 rupees a month."""
    what = re.search(r"\b(?:with|including|plus)\s+(?:an?\s+|the\s+)?([a-z]{4,})\b", question, re.I)
    if not what or re.search(r"\d|\bwithout\b|\b(?:more|less|cheaper|save|difference)\b", in_digits(re.sub(r"\b(?:an?|one)\b", "", question, flags=re.I)), re.I):
        return []
    for text in passages:
        extra = re.findall(rf"\b{what[1]}s?\b(?:\s+\w+){{0,4}}?\s+(?:another|an?\s+extra|an?\s+additional|an?\s+further)\s+(\d+)\s*rupees|\b{what[1]}s?\b(?:\s+\w+){{0,3}}?\s+(\d+)\s*rupees\s+(?:more|extra)\b", digits(text), re.I)
        asked = _stems(question) - _stems(what[1])
        main = [(len(asked & words), price) for price, words in _prices(text) if asked & words and what[1].lower()[:6] not in words]
        best = {price for n, price in main if n == max(k for k, _ in main)}
        if len(extra) == 1 and len(best) == 1:
            more, price = int(extra[0][0] or extra[0][1]), best.pop()
            return [f"{price} rupees and {more} rupees are {price + more} rupees."]
    return []


def _the_difference(question: str, passages: Sequence[str]) -> List[str]:
    """ "How much more is a waterproof map than a normal one?", and "how much do I save with my own rope?"."""
    if not re.search(r"\bhow\s+much\b[^?]*\b(?:more|less|cheaper|dearer|save|saves)\b|\bdifference\b", question, re.I) or re.search(r"\d", in_digits(re.sub(r"\b(?:an?|one|first|second)\b", "", question, flags=re.I))):
        return []
    asked = _stems(question)
    for text in passages:
        for s in _SENTENCES.split(text):
            prices = _prices(s)
            if len(prices) != 2 or len(re.findall(r"\d+\s*rupees", digits(s), re.I)) != 2 or prices[0][0] == prices[1][0]:
                continue
            (a, words), (b, others) = prices
            if asked & (others - words) and re.search(r"^\s*(?:or\s+)?(?:with|on|for|in|if|without|members|students)\b", re.split(r",\s+|;\s*|\s+and\s+(?=[^,.;]*\d+\s*rupees)", digits(s))[-1], re.I):
                return [f"{max(a, b)} rupees minus {min(a, b)} rupees are {abs(a - b)} rupees."]
    return []


def _all_prizes(question: str, passages: Sequence[str]) -> List[str]:
    """ "How much money do all three prizes come to?", when the first is 20,000 rupees, the second 12,000 and the third 6,000."""
    if not re.search(r"\b(?:all|together|altogether|total)\b", question, re.I) or not re.search(r"\b(?:prizes|awards|winners)\b", question, re.I):
        return []
    for text in passages:
        money = re.findall(r"\b(?:first|second|third|fourth)\b(?:\s+(?:prize|place|one))?(?:\s+(?:is|gets|wins|brings))?\s+(\d{3,})\b", digits(text), re.I)
        if len(money) > 1 and len(money) == len(re.findall(r"\b(?:first|second|third|fourth)\b[^.;,]{0,30}?\d{3,}", digits(text), re.I)) and "rupee" in text:
            return [f"{' and '.join(money)} rupees are {sum(map(int, money))} rupees."]
    return []


def _the_rest(question: str, passages: Sequence[str]) -> List[str]:
    """ "How much do I still pay on the bus?", when it costs 3,900 rupees and 1,200 are paid at once."""
    if not re.search(r"\b(?:still|rest|remainder|remaining|left)\b", question, re.I) or re.search(r"\d", question):
        return []
    for text in passages:
        flat = digits(text)
        whole, now = re.findall(r"\b(?:costs?|price\s+is|fee\s+is)\s+(\d+)\s*rupees\b", flat, re.I), re.findall(r"\b(?:pay|paying|payment\s+of|paid)\s+(\d+)\s*rupees\b[^.;]*?,?\s+(?:and\s+)?the\s+(?:rest|remainder|balance)\b", flat, re.I)
        if len(whole) == 1 and len(now) == 1 and int(now[0]) < int(whole[0]):
            return [f"{whole[0]} rupees minus {now[0]} rupees are {int(whole[0]) - int(now[0])} rupees."]
    return []


def _deposit_for_several(question: str, passages: Sequence[str]) -> List[str]:
    """ "We need five hammers. How much deposit is that?", when it is 400 rupees for each hammer."""
    if not re.search(r"\bdeposit\b", question, re.I):
        return []
    for text in passages:
        each = re.search(r"\bdeposit\s+(?:of\s+|is\s+)(\d+)\s*rupees\b[^.;]*?\b(?:for\s+)?(?:each|per|every)\s+([a-z]{3,})\b", digits(text), re.I)
        many = re.findall(rf"\b(\d{{1,2}})\s+(?:\w+\s+)?{each[2]}s\b", in_digits(question), re.I) if each else []
        if each and len(many) == 1:
            return [f"{many[0]} times {each[1]} rupees is {int(many[0]) * int(each[1])} rupees."]
    return []


def one_more_rule(question: str, passages: Sequence[str]) -> List[str]:
    """All of it, for a question in English."""
    return _deposit_for_several(question, passages) or _with_something(question, passages) or _the_difference(question, passages) or _all_prizes(question, passages) or _the_rest(question, passages)
