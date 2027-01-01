"""
Sums for what is sold by an amount or in packs, charged more for the first day, priced by its size, or paid for in part: "300 millilitres of glaze" when it
is 45 rupees per 100, "40 kilos of clay" in blocks of 10. Each rule speaks only where the document and the question leave no doubt.
"""

from __future__ import annotations

import re
from math import ceil
from typing import List, Sequence

from backend.quantities import digits, in_digits

_ASKS = re.compile(r"\b(?:costs?|pay|price|charged?|owe|how\s+much|come\s+to|comes\s+to)\b", re.I)
_AMOUNT = {"millilitres": "ml", "millilitre": "ml", "ml": "ml", "litres": "l", "litre": "l", "liters": "l", "grams": "g", "gram": "g", "g": "g", "kilos": "kg", "kilo": "kg", "kilograms": "kg", "kilogram": "kg", "kg": "kg",
           "metres": "m", "metre": "m", "meters": "m", "centimetres": "cm", "centimetre": "cm", "cm": "cm"}
_OF_AMOUNT = "|".join(sorted(_AMOUNT, key=len, reverse=True))
_NO_THING = {"rupee", "cost", "what", "does", "need", "pay", "much", "many", "price", "want", "come", "that", "they", "have", "with", "each", "from", "block", "pack", "bag", "box", "piece"}


def _things(text: str) -> set[str]:
    return {re.sub(r"(?:es|s)$", "", w)[:7] for w in re.findall(r"[a-z]{4,}", text.lower())} - _NO_THING - {re.sub(r"(?:es|s)$", "", u)[:7] for u in _AMOUNT}


def _clauses(sources: Sequence[str]) -> List[str]:
    return [clause for s in sources for clause in re.split(r";\s+|(?<=[.!?])\s+", digits(s)) if "rupees" in clause]


def _by_amount(question: str, sources: Sequence[str]) -> List[str]:
    asked = re.findall(rf"\b(\d{{1,5}})\s*({_OF_AMOUNT})\b", in_digits(question), re.I)
    if len(asked) != 1 or re.search(r"\btwice\b|\btimes\b", question, re.I):
        return []
    n, unit = int(asked[0][0]), _AMOUNT[asked[0][1].lower()]
    for clause in _clauses(sources):
        if not _things(clause) & _things(question):
            continue
        single = re.search(rf"\b(\d+)\s*rupees\s+(?:for|per)\s+(?:every\s+|each\s+)?(\d+)\s*({_OF_AMOUNT})\b", clause, re.I)
        if single and _AMOUNT[single[3].lower()] == unit:
            price, step = int(single[1]), int(single[2])
            return [f"{n} {asked[0][1]} are {n // step} times {step} {single[3]}, so {n // step} times {price} rupees = {n // step * price} rupees."] if n % step == 0 else [f"{n} {asked[0][1]} of {step} {single[3]} for {price} rupees are {n * price / step:g} rupees."]
        pack = re.search(rf"\b(blocks|bags|packs|boxes|sacks|cans|bottles|rolls|tins|bundles)\s+of\s+(\d+)\s*({_OF_AMOUNT})\s+(?:at|for|cost(?:ing)?|each\s+at)\s+(\d+)\s*rupees", clause, re.I)
        if pack and _AMOUNT[pack[3].lower()] == unit:
            size, price, packs = int(pack[2]), int(pack[4]), ceil(n / int(pack[2]))
            one = re.sub(r"(?<=x)es$|s$", "", pack[1].lower())
            return [f"{n} {asked[0][1]} are {packs} {pack[1].lower() if packs > 1 else one} of {size} {pack[3]}, so {packs} times {price} rupees = {packs * price} rupees."]
    return []


def _packs(question: str, sources: Sequence[str]) -> List[str]:
    """ "Three blocks of porcelain", when porcelain is 620 rupees a block and clay comes in blocks of 10 kilos at 380 rupees."""
    asked = re.search(r"\b(\d{1,3}|an?|one)\s+(block|bag|pack|box|sack|can|bottle|roll|tin|bundle)(?:e?s)?\s+of\s+([a-z]{3,})", in_digits(question), re.I)
    for clause in _clauses(sources) if asked else []:
        if not _things(asked[3]) & _things(clause):  # type: ignore[index]
            continue
        price = re.search(rf"\b{asked[2]}(?:e?s)?\s+of\s+\d+\s*(?:{_OF_AMOUNT})\s+(?:at|for|cost(?:ing)?|each\s+at)\s+(\d+)\s*rupees|\b(\d+)\s*rupees\s+(?:an?|per|each|for\s+(?:an?|each))\s+{asked[2]}\b", clause, re.I)  # type: ignore[index]
        if price:
            n, each = int(asked[1]) if asked[1].isdigit() else 1, int(price[1] or price[2])  # type: ignore[index]
            return [f"{n} times {each} rupees is {n * each} rupees."]
    return []


def _with_what_is_off(question: str, said: List[str], sources: Sequence[str]) -> List[str]:
    """ "First-years have 5 percent off", for somebody who says so."""
    who = r"first[\s-]years?(?:\s+students?)?" if re.search(r"\bfirst[\s-]year", question, re.I) else r"students?(?:\s+of\s+the\s+college)?" if re.search(r"\b(?:i'?m|i\s+am|as|does|do|for)\s+an?\s+student\b|\bi\s+study\b", question, re.I) else ""
    total = re.search(r"(\d+(?:\.\d+)?) rupees\.$", said[0]) if said else None
    for s in sources if who and total else []:
        off = re.search(rf"\b{who}\s+(?:have|get|pay|receive)\s+(?:(\d{{1,2}})\s*percent|an?\s+(half|third|quarter|fifth|tenth))\s+(?:off|less)\b", digits(s), re.I)
        if off:
            share = int(off[1]) / 100 if off[1] else 1 / {"half": 2, "third": 3, "quarter": 4, "fifth": 5, "tenth": 10}[off[2].lower()]
            less = round(float(total[1]) * (1 - share), 2)  # type: ignore[index]
            return [f"{said[0][:-1]}, and with {off[1] + ' percent' if off[1] else 'a ' + off[2].lower()} off {less:g} rupees."]
    return said


def _a_fee_with_something_off(question: str, sources: Sequence[str]) -> List[str]:
    """ "I study at the college. What does an evening class cost me?", when the fee is 3,150 rupees and students get a third off."""
    if not re.search(r"\b(?:me|i|we|students?|members?)\b", question, re.I) or re.search(r"\d", in_digits(re.sub(r"\b(?:an?|one|first)\b", " ", question, flags=re.I))):
        return []
    for k, s in enumerate(sources):
        if not re.search(r"\b(?:off|less)\b", s, re.I) or "rupees" in s:
            continue
        before = [digits(one) for one in sources[max(0, k - 2):k] if "rupees" in one]
        if before and re.search(r"\bstudents\b", s, re.I) and re.search(r"\bstudent\b", question, re.I):  # "a printed map costs 110 rupees, on waterproof paper 190 rupees": the one that is asked for
            named = {w[:5] for w in re.findall(r"[a-z]{4,}", question.lower())} - {"what", "does", "stude", "cost", "costs"}
            clauses = [c for c in re.split(r",\s+|;\s*", before[-1]) if "rupees" in c]
            best = max(clauses, key=lambda c: len(named & {w[:5] for w in re.findall(r"[a-z]{4,}", c.lower())}))
            before = [*before[:-1], best] if named & {w[:5] for w in re.findall(r"[a-z]{4,}", best.lower())} else before
        prices = set(re.findall(r"\b(\d+)\s*rupees\b", before[-1])) if before else set()
        own = {w[:5] for w in re.findall(r"[a-z]{4,}", question.lower())} & {w[:5] for w in re.findall(r"[a-z]{4,}", before[-1].lower())} if before else set()
        if len(prices) == 1 and (own or re.search(r"\bfee\b", before[-1], re.I)):
            plain = [f"The price is {min(prices)} rupees."]
            less = _with_what_is_off(question, plain, [s])
            if less != plain:
                return less
    return []


def _what_is_left_of_it(question: str, sources: Sequence[str]) -> List[str]:
    """ "I join after the first three evenings": whoever joins late pays only for the evenings that are left."""
    gone = re.search(r"\bafter\s+(?:the\s+first\s+)?(\d{1,2})\s+(evenings|lessons|weeks|sessions|classes|meetings|months)\b", in_digits(question), re.I)
    text = in_digits(digits(" ".join(sources)))
    if not gone or not re.search(rf"\bonly\s+for\s+the\s+(?:{gone[2]}\s+)?(?:that\s+are\s+left|remaining\s+{gone[2]}|rest)|\bonly\s+for\s+the\s+{gone[2]}\s+(?:that\s+)?(?:are\s+)?(?:left|remain)", text, re.I):
        return []
    many, fee = re.search(rf"\b(\d{{1,2}})\s+{gone[2]}\b", text, re.I), re.findall(r"\b(?:fee|costs?|price)\b[^.;\d]{0,20}?(\d+)\s*rupees", text, re.I)
    if not many or len(set(fee)) != 1 or not 0 < int(gone[1]) < int(many[1]):
        return []
    n, left, whole = int(many[1]), int(many[1]) - int(gone[1]), int(fee[0])
    return [f"{whole} rupees for {n} {gone[2].lower()} are {whole / n:g} rupees each, and {left} are left, so {left} times {whole / n:g} rupees = {left * whole / n:g} rupees."]


def _first_and_then(question: str, sources: Sequence[str]) -> List[str]:
    """ "25 rupees for the first day and 10 rupees for each day after that", for four days."""
    for clause in _clauses(sources):
        rule = re.search(r"\b(\d+)\s*rupees\s+for\s+the\s+first\s+(day|hour|week|night|month)\b[^.;]*?\b(\d+)\s*rupees\s+(?:for\s+)?(?:each|every|a|an|per)\s+(?:further\s+|more\s+|additional\s+|other\s+|extra\s+)?\2\b", clause, re.I)
        asked = re.findall(rf"\b(\d{{1,2}})\s+{rule[2]}s?\b", in_digits(question), re.I) if rule else []
        if rule and len(asked) == 1 and int(asked[0]) > 1 and not re.search(r"\b(?:late|lost|broken|deposit|and)\b", question, re.I):
            first, each, n = int(rule[1]), int(rule[3]), int(asked[0])
            return [f"The first {rule[2].lower()} is {first} rupees, and {n - 1} more at {each} rupees are {(n - 1) * each} rupees, together {first + (n - 1) * each} rupees."]
    return []


def _by_size(question: str, sources: Sequence[str]) -> List[str]:
    """ "Eight small bowls and one large vase", when small pieces are 15 rupees each and large ones 60; and whether the whole kiln for 900 rupees is cheaper."""
    asked = [(int(n), size.lower()) for n, size in re.findall(r"\b(\d{1,3})\s+(small|large|big|medium|short|long)\b", in_digits(re.sub(r"\b(?:an?|one)\s+(?=(?:small|large|big|medium)\b)", "1 ", question, flags=re.I)), re.I)]
    for clause in _clauses(sources) if asked else []:
        prices = {size.lower().replace("big", "large"): int(n) for size, n in re.findall(r"\b(small|large|big|medium|short|long)\b[^.;,\d]{0,40}?(\d+)\s*rupees(?:\s+(?:each|a\s+piece|per\s+piece))?\b", clause, re.I)}
        if len(prices) < 2 or any(size.replace("big", "large") not in prices for _, size in asked):
            continue
        parts = [(n, size, prices[size.replace("big", "large")]) for n, size in asked]
        total = sum(n * each for n, _, each in parts)
        said = " and ".join(f"{n} {size} at {each} rupees are {n * each} rupees" for n, size, each in parts) + (f", together {total} rupees" if len(parts) > 1 else "")
        if re.search(r"\b(?:cheaper|better|worth|save)\b", question, re.I):
            whole = [int(n) for c in _clauses(sources) for n in re.findall(r"\b(?:a|the)\s+whole\b[^.;,\d]{0,40}?(\d+)\s*rupees", c, re.I)]
            if len(set(whole)) != 1 or "whole" not in question.lower():
                return []
            apart = total - whole[0]
            return [f"{said}, and the whole one is {whole[0]} rupees, so the whole one is {'cheaper' if apart > 0 else 'dearer'} by {abs(apart)} rupees."] if apart else [f"{said}, and the whole one costs the same."]
        return [said + "."]
    return []


def _a_part_is_paid(question: str, sources: Sequence[str]) -> List[str]:
    """ "The college pays 60 percent of what you spend, up to 3,000 rupees", "the college keeps 20 percent of every sale"."""
    spent = re.findall(r"\b(\d+)\s*rupees\b", digits(question), re.I)
    if more := re.search(r"\b(\d+)\s+and\s+(\d+)\s*rupees\b", digits(question), re.I):  # "for 4,000 and 1,500 rupees"
        spent = [str(int(more[1]) + int(more[2]))]
    for clause in _clauses([s for s in sources]) + [digits(s) for s in sources if "percent" in s and "rupees" not in s]:
        if len(set(spent)) != 1:
            return []
        n = int(spent[0])
        pays = re.search(r"\b(?:pays?|refunds?|covers?|gives?|reimburses?)\s+(?:back\s+)?(\d{1,2})\s*percent\s+of\b[^.;]*?\b(?:spend|spent|costs?|expenses|bill|price)\b(?:[^.;\d]*?\b(?:up\s+to|at\s+most|no\s+more\s+than)\s+(\d+)\s*rupees)?", clause, re.I)
        if pays and re.search(r"\b(?:spent|spend|paid|cost|bought)\b", question, re.I) and _things(clause) & _things(question):
            part, most = n * int(pays[1]) / 100, int(pays[2]) if pays[2] else None
            return [f"{pays[1]} percent of {n} rupees are {part:g} rupees" + (f", but it is at most {most} rupees, so {most} rupees." if most is not None and part > most else ".")]
        keeps = re.search(r"\bkeeps?\s+(\d{1,2})\s*percent\s+of\b[^.;]*?\b(?:sales?|sold|price|income)\b", clause, re.I)
        if keeps and re.search(r"\b(?:sell|sold|sale)\b", question, re.I):
            theirs = n * int(keeps[1]) / 100
            return [f"{keeps[1]} percent of {n} rupees are {theirs:g} rupees, so {n - theirs:g} rupees are left for whoever sells it."]
    return []


def _still_to_pay(question: str, sources: Sequence[str]) -> List[str]:
    """ "The price is 4,600 rupees, of which 1,500 rupees are due on booking and the remainder by 8 February"."""
    if not re.search(r"\b(?:still|rest|remainder|remaining|left|later)\b", question, re.I):
        return []
    for s in sources:
        due = re.search(r"\b(\d+)\s*rupees,?\s+of\s+which\s+(\d+)\s*rupees\b[^.;]*\b(?:rest|remainder|balance)\b", digits(s), re.I)
        if due and int(due[2]) < int(due[1]):
            return [f"{due[1]} rupees minus {due[2]} rupees are {int(due[1]) - int(due[2])} rupees."]
    return []


def by_amount(question: str, sources: Sequence[str]) -> List[str]:
    """All of it, for a question in English."""
    if not _ASKS.search(question) and not re.search(r"\b(?:cheaper|get\s+back|is\s+mine|do\s+i\s+(?:get|keep))\b", question, re.I):
        return []
    return _with_what_is_off(question, _by_amount(question, sources) or _packs(question, sources), sources) or _what_is_left_of_it(question, sources) or _a_fee_with_something_off(question, sources) or _first_and_then(question, sources) or _by_size(question, sources) or _a_part_is_paid(question, sources) or _still_to_pay(question, sources)
