"""
A model that can think before it answers (gemma4, qwen3:14b) works out a new sum far better that way, and takes several times as long. So the assistant
lets it answer at once, and has it think only where a sum or a date is asked for and the program itself has worked out nothing, or perhaps only a part (`LOCAL_LLM_THINKING=sums`).
Measured on open sums without any help of the program, 1 January 2027, `gemma4:12b`: see docs/training_the_model.md.
"""

import re
from typing import Any, Dict, List

from backend.prompts import WORK_OUT
from backend.quantities import digits, in_digits

_NUMBER_WANTED = re.compile(r"\bhow\s+(?:much|many|long|late|early|often|far|old|big|high|large|heavy)\b|\b(?:when|until|till|deadline)\b|\b(?:what|which)\s+(?:time|day|date|weekday|hour|year|month|percentage|total|sum)\b"
                            r"|\bwhat\b[^?]*\b(?:costs?|pay|price|fee|owe|get|earn|left|come\s+to|charged?)\b", re.I)
_TO_RECKON = re.compile(r"\b(?:altogether|together|total|sum|more|less|fewer|cheaper|dearer|save[sd]?|difference|each|every|per|apiece|left|still|rest|remain\w*|over|ends?|finish\w*|back|again|both|all|enough|late|early|too|latest|earliest|last"
                        r"|twice|double|half|quarter|third|if|with|without|including|plus|and|than|longer|shorter|before|after|between|in\s+advance|ahead|whole|my|we|i|us|me)\b", re.I)
_WHETHER = re.compile(r"^\W*(?:is|are|am|may|can|could|do|does|did|will|would|should|have|has|was|were)\b|[,.]\s*(?:is|are|am|may|can|could|do|does|did|will|would|should|have|has)\s+(?:i|we|it|that|this|they|he|she|there)\b", re.I)


_SEVERAL_THINGS = re.compile(r"\b(?:and|with|without|plus|including|included|also|both|together|altogether|then|but|if|or|after|before)\b", re.I)


def in_one_step(question: str) -> bool:
    """One thing is asked for, and what the program has worked out is all of it: "What do 3 nights cost?", and not "with breakfast for two"."""
    return not _SEVERAL_THINGS.search(question)


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.:]\d+)?", in_digits(digits(text))))


def is_worth_it(question: str, answer: str, sources: Dict[str, str]) -> bool:
    """Whether something has to be worked out. `question` in English. What only has to be looked up is answered at once, and stays."""
    known = " ".join(sources.values())
    if not re.search(r"\d", known):
        return False
    asked, wanted = _numbers(question), bool(_NUMBER_WANTED.search(question))
    if _numbers(answer) - _numbers(known) - asked:  # it has reckoned itself
        return True
    if wanted and not re.search(r"\d", answer):
        return True
    return bool(asked) and (wanted or bool(_WHETHER.search(question))) or wanted and bool(_TO_RECKON.search(question))


def to_work_out(question: str, before: str, sources: Dict[str, str], name: str, now: str) -> List[Dict[str, Any]]:
    """What the model is asked: only the documents and the question, and nothing of its first answer."""
    documents = "\n\n".join(f"[{source}]\n{text}" for source, text in sources.items())
    sooner = f"Before this the same person asked: {before}\n" if before else ""
    return [{"role": "system", "content": WORK_OUT.text.format(name=name, now=now)}, {"role": "user", "content": f"{documents}\n\n{sooner}Question: {question}"}]


def says_the_same(one: str, other: str) -> bool:
    """The same numbers, and no yes against a no: then the first answer stays."""
    yes, no = r"\W*(?:yes|ja|oui|s[íi])\b", r"\W*(?:no|nein|non)\b"
    against = re.match(yes, one, re.I) and re.match(no, other, re.I) or re.match(no, one, re.I) and re.match(yes, other, re.I)
    return not against and bool(_numbers(other)) and _numbers(other) <= _numbers(one)
