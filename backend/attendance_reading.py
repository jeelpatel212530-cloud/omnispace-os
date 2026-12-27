"""
Understands sentences about attendance: "All present except 12, 15 and 31". Everything here is plain rules on this
server, on purpose: names and roll numbers of students never go to an AI service. See docs/attendance.md.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

MARKS = {"P": "present", "L": "late", "E": "excused", "A": "absent"}


@dataclass
class Heard:
    kind: str  # TAKE, START, WHO, HOW_MANY, MINE, STAFF_IN, STAFF_OUT, BELOW, COMPARE, OVER_TIME, NOTHING
    rest: Optional[str] = None  # the mark of everybody who is not named; None: they stay as they are
    named: Dict[str, List[str]] = field(default_factory=dict)  # mark: who, as it was said
    text: str = ""
    all_said: bool = False  # "everyone", "except", "only" or "the rest": the whole class was meant, not one correction


_ABOUT = re.compile(r"\battendance\b|\b(?:absent|absentees?|present)\b|\broll\s*(?:no|number|call)|\bclock(?:ing)?\s+(?:in|out)\b|\bpunch\s+(?:in|out)\b")
_NOT_ABOUT = re.compile(r"\bpresent\s+(?:the|a|an|my|our|your|me)\b|\b(?:projector|lamp|light|ac|fan|board|chair|table|mic|wi-?fi|speaker|screen)\b")
_STAFF_OUT = re.compile(r"\b(?:clock|punch)(?:ing)?\s+(?:me\s+)?out\b|\bi(?:'m| am)?\s+(?:leaving|going\s+home|going)\s+(?:for\s+)?(?:today|home|now)\b|\bmark\s+me\s+(?:out|as\s+gone)\b")
_STAFF_IN = re.compile(r"\b(?:clock|punch)(?:ing)?\s+(?:me\s+)?in\b|\bmark\s+me\s+(?:as\s+)?(?:present|in|here)\b|\bi(?:'m| am)\s+(?:present|here\s+(?:for\s+work|today))\b|\bmark\s+my\s+attendance\b")
_MINE = re.compile(r"\bmy\s+(?:own\s+)?(?:attendance|absences?|percentage)\b|\b(?:was|am)\s+i\s+(?:marked\s+)?(?:absent|present|late)\b|\bhow\s+(?:often|many\s+times)\s+(?:was|have)\s+i\b")
_WHO = re.compile(r"\b(?:who|which\s+students?|whom)\b.*\b(?:absent|missing|present|late|not\s+(?:here|there|come|came))\b|\b(?:list|show|name)\s+(?:me\s+)?(?:the\s+|all\s+)*(?:absent|absentees)|^(?:is|was|are|were)\b.*\b(?:absent|present|late)\b")
_HOW_MANY = re.compile(r"\bhow\s+many\b.*\b(?:absent|present|missing|late|came|here)\b|\battendance\s+(?:summary|percentage|today)\b")
_BELOW = re.compile(r"\b(?:below|under|less\s+than|short\s+of|not\s+enough|low|lowest|poor|shortage)\b")
_COMPARE = re.compile(r"\b(?:compar\w*|wise|which\s+(?:department|group|section|course|subject|teacher|weekday|day)|(?:by|per|each|every)\s+(?:department|group|section|course|subject|teacher|weekday|day))\b")
_OVER_TIME = re.compile(r"\b(?:trend\w*|forecast\w*|predict\w*|over\s+time|develop\w*|next\s+(?:weeks?|months?)|each\s+week|weekly|per\s+week|monthly)\b")
_NOT_TO = re.compile(r"\b(?:don't|do\s+not|dont|never|not\s+yet)\s+(?:mark|take|save|put|set)\b")
_EVERYONE = re.compile(r"\b(?:all|every(?:one|body)|sab(?:hi)?|the\s+(?:whole|entire|full)\s+class|whole\s+class|full\s+class)\b")
_NOBODY = re.compile(r"\b(?:nobody|no\s+one|noone|none)\b|\bkoi\b(?=.*\bnahin?\b)")
_ONLY = re.compile(r"\bonly\b")
_EXCEPT = re.compile(r"\b(?:except(?:\s+for)?|but\s+not|excluding|other\s+than|apart\s+from|besides|without|minus)\b")
_LEAVING_OUT = re.compile(r"\s*\b(?:ko\s+)?(?:chh?od\s*(?:kar|ke)|ke\s+(?:alawa|alava|siva(?:y)?))\b\s*")  # Hindi says it after the names
_WORDS = {"A": r"absent(?:ees?)?|missing|not\s+(?:here|there|present)|away|did\s*n(?:o|')t\s+come|(?:nahi|nahin)\s+(?:aaye|aaya|aayi|aye|aya|ayi|hai|hain)", "L": r"late", "E": r"excused|on\s+leave|has\s+leave|have\s+leave|leave|sick|medical|od|on\s+duty", "P": r"present|here|came(?!\s+late)|come(?!\s+late)|attended|aaye|aaya|aayi"}
_MARK = re.compile("|".join(f"(?P<{mark}>\\b(?:{words})\\b)" for mark, words in (("A", _WORDS["A"]), ("L", _WORDS["L"]), ("E", _WORDS["E"]), ("P", _WORDS["P"]))))
_FILLER = re.compile(
    r"\b(?:please|take|mark|marks?|make|put|set|save|the|a|an|as|is|are|was|were|has|have|be|been|today|now|yet|also|student|students|attendance|for|in|of|my|this|that|class|lecture|period"
    r"|roll|rolls|no|nos|number|numbers|num|hai|hain|aaj|ok|okay|hey|omnispace|only|rest|others?|remaining|came|with|call|it|they|them|who|just|all|everyone|everybody|sab|sabhi|whole|entire|full|on)\b\.?")
_ROLL = re.compile(r"[a-z]*\d[\w/-]*")


_ONES = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), 1)}
_TENS = {w: n * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_BELOW_100 = rf"(?:(?:{'|'.join(_TENS)})(?:[\s-](?:{'|'.join(list(_ONES)[:9])}))?|{'|'.join(sorted(_ONES, key=len, reverse=True))})"
_SPOKEN = re.compile(rf"\b(?:(?P<hundreds>{'|'.join(list(_ONES)[:9])})\s+hundred(?:\s+(?:and\s+)?(?P<rest>{_BELOW_100}))?|(?P<small>{_BELOW_100}))\b")
CLOCK = re.compile(r"\b(?:at\s+)?(\d{1,2})(?:[:.](\d{2}))?\s*(am\b|pm\b|o'?\s?clock\b)")


def _digits(m: "re.Match[str]") -> str:
    def value(words: str) -> int:
        return sum(_ONES.get(w) or _TENS[w] for w in re.split(r"[\s-]", words))

    return str(value(m["small"]) if m["small"] else _ONES[m["hundreds"]] * 100 + (value(m["rest"]) if m["rest"] else 0))


def plain(text: str) -> str:
    text = re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip(" .!")
    return _SPOKEN.sub(_digits, re.sub(r"\bno\s+one\b", "nobody", text))


def _people(text: str) -> List[str]:
    """'roll no 3 to 6, asha rao and 12' as ["3", "4", "5", "6", "asha rao", "12"]."""
    found: List[str] = []
    text = re.sub(r"\b(\d{1,3})\s*(?:-|to|till|through)\s*(\d{1,3})\b", lambda m: " , ".join(map(str, range(int(m[1]), int(m[2]) + 1))) if 0 < int(m[2]) - int(m[1]) < 200 else m[0], text)
    for part in re.split(r",|;|&|\+|:|\band\b|\baur\b|\bor\b|\.\s", text):
        part = re.sub(r"\s+", " ", _FILLER.sub(" ", part)).strip(" .-!?'\"")
        numbers = _ROLL.findall(part)
        if numbers:
            found += numbers
        elif part:
            found.append(part)
    return found


def _without(text: str, names: Sequence[str]) -> str:
    """The sentence without the names of courses, groups and rooms, and without times: what is left are people and marks."""
    said = CLOCK.sub(" ", plain(text)).rstrip("? ")
    for name in sorted({plain(n) for n in names if n}, key=len, reverse=True):
        if name in said:
            said = re.sub(rf"(?<!\w)(?:(?:for|in|of)\s+)?{re.escape(name)}(?!\w)\s*:?", " ", said)
    return re.sub(r"\s+", " ", said).strip(" ,:")


def _exceptions_last(said: str) -> str:
    """'except 2 all present' and '2 aur 3 chhodkar sab present' in the usual order: 'all present except 2'."""
    leaving = _LEAVING_OUT.search(said)
    if leaving:
        return f"{said[leaving.end():]} except {said[:leaving.start()]}"
    first = _EXCEPT.match(said)
    everyone = _EVERYONE.search(said) if first else None
    return f"{said[everyone.start():]} except {said[first.end():everyone.start()]}" if first and everyone else said


def more(text: str, last: str, names: Sequence[str] = ()) -> Optional[Heard]:
    """What is added to a draft: 'and 3 is late', or '15 too' (the same as those before: `last`)."""
    said = re.sub(r"^(?:and|also|but|then|plus|no)\b[\s,]*|\b(?:too|as\s+well)$", "", _without(text, names)).strip(" ,")
    said = _exceptions_last(said)
    if _MARK.search(said) or _EXCEPT.search(said):
        return _taking(said)
    people = _people(said)
    return Heard("TAKE", None, {last: people}, said) if people else None


def hear(text: str, names: Sequence[str] = ()) -> Optional[Heard]:
    """What a sentence wants, or None if it is not about attendance."""
    question = plain(text).endswith("?")
    said = _exceptions_last(_without(text, names))
    said = re.sub(r"\b(?:take\s+)?attendance\s+(?:for|of|in)\s+[^,:]+[,:]", " attendance ", said)
    if _STAFF_OUT.search(said):
        return Heard("STAFF_OUT", text=said)
    if _STAFF_IN.search(said):
        return Heard("STAFF_IN", text=said)
    marked = _MARK.search(said)
    names_people = bool(marked) and (bool(_EVERYONE.search(said) or _NOBODY.search(said) or _ONLY.search(said)) or bool(re.match(r"^(?:mark|put|set)\b", said)))
    leave = bool(re.search(r"^\W*(?:roll\D{0,8})?\d[\w/-]*(?:\W+(?:(?:and|aur)\W+)?\d[\w/-]*)*\W+(?:is|are|has|have|came|was|were)?\W*(?:late|nahin?\s+(?:aa?y[aei]|aay[ei])|on\s+leave|has\s+leave|leave|excused|sick)\b", said))
    if not (_ABOUT.search(said) or names_people or leave or _WHO.search(said)) or _NOT_ABOUT.search(said) and "attendance" not in said:
        return None
    if _NOT_TO.search(said):
        return Heard("NOTHING", text=said)
    if _MINE.search(said):
        return Heard("MINE", text=said)
    if "attendance" in said:  # about many classes, not about one
        for kind, words in (("BELOW", _BELOW), ("COMPARE", _COMPARE), ("OVER_TIME", _OVER_TIME)):
            if words.search(said):
                return Heard(kind, text=said)
    if _HOW_MANY.search(said):
        return Heard("HOW_MANY", text=said)
    if _WHO.search(said) or question and marked:
        return Heard("WHO", text=said)
    if not marked and not _EXCEPT.search(said):
        return Heard("START", text=said) if "attendance" in said or "roll call" in said else None
    return _taking(said)


def _taking(said: str) -> Heard:
    rest: Optional[str] = "P"
    named: Dict[str, List[str]] = {}

    def add(mark: str, words: str) -> None:
        people = _people(_MARK.sub(" ", words))
        if people:
            named.setdefault(mark, []).extend(p for p in people if p not in named.get(mark, []))

    if _NOBODY.search(said) and not _EXCEPT.search(said):
        mark = _MARK.search(said)
        return Heard("TAKE", "P" if mark and mark.lastgroup in ("A", "L") else "A", {}, said, True)
    before, _, after = said, "", ""
    split = _EXCEPT.search(said)
    if split:
        before, after = said[:split.start()], said[split.end():]
        first = _MARK.search(before)
        rest = first.lastgroup if first and first.lastgroup else "P"
        clauses, other = _clauses(after), {"P": "A", "A": "P", "L": "P", "E": "P"}[rest or "P"]
        for mark, words in clauses:
            add(mark or other, words)
        return Heard("TAKE", rest, named, said, True)
    everyone = bool(_EVERYONE.search(said))
    only = bool(_ONLY.search(said))
    for mark, words in _clauses(said):
        if mark is None:
            continue
        if _EVERYONE.search(words) and not _people(words):
            rest = mark
        elif only and mark == "P":
            rest = "A"
            add("P", words)
        else:
            add(mark, words)
    whole = everyone or only or bool(re.search(r"\b(?:rest|others|remaining)\b", said))
    if not whole and (set(named) == {"P"} or re.match(r"^(?:mark|put|set|change)\b", said) and "A" not in named):
        rest = None  # "mark asha late" changes only her
    return Heard("TAKE", rest, named, said, whole)


def _clauses(said: str) -> List[Tuple[Optional[str], str]]:
    """'roll 7 is late and 9 is absent' as [("L", "roll 7 is"), ("A", "and 9 is")]; also 'absent: 12, 15'."""
    said = re.sub(r"\bbut\b", " and ", said)
    marks = list(_MARK.finditer(said))
    if not marks:
        return [(None, said)]
    if not _people(said[:marks[0].start()]) and not _EVERYONE.search(said[:marks[0].start()]):  # the mark comes first
        ends = [m.start() for m in marks[1:]] + [len(said)]
        return [(m.lastgroup, said[m.end():end]) for m, end in zip(marks, ends, strict=True)]
    found: List[Tuple[Optional[str], str]] = []
    start = 0
    for m in marks:
        words = said[start:m.start()]
        if words.strip(" ,"):
            found.append((m.lastgroup, words))
        start = m.end()
    if _people(said[start:]):
        found.append((None, said[start:]))
    return found


class Pupils:
    """Finds a student of one group by what somebody said."""

    def __init__(self, students: Sequence[Dict[str, Any]]) -> None:
        self.by_roll = {s["roll"].lower(): s for s in students}
        self.students = list(students)

    def find(self, said: str) -> Tuple[Optional[str], str]:
        """(roll number, "") or (None, why not)."""
        said = said.strip().lower()
        if said in self.by_roll:
            return self.by_roll[said]["roll"], ""
        if said.isdigit():  # "12" for 21CS012: the end of exactly one number
            ends = [s for s in self.students if (m := re.search(r"(\d+)$", s["roll"])) and (int(m[1]) == int(said))]
            ends = ends or [s for s in self.students if len(said) >= 2 and s["roll"].endswith(said)]
            ends = ends or [s for s in self.students if s["roll"].endswith(said.zfill(3))]
            return self._one(ends, said)
        words = said.split()
        names = {s["roll"]: str(s.get("name") or "").lower() for s in self.students}
        hits = [s for s in self.students if names[s["roll"]] and all(w in names[s["roll"]].split() for w in words)]
        if not hits:  # a name heard slightly wrong
            hits = [s for s in self.students if names[s["roll"]] and difflib.SequenceMatcher(None, said, names[s["roll"]]).ratio() >= 0.8]
            hits = hits or [s for s in self.students if len(words) == 1 and difflib.get_close_matches(said, names[s["roll"]].split(), 1, 0.8)]
        return self._one(hits, said)

    @staticmethod
    def _one(hits: List[Dict[str, Any]], said: str) -> Tuple[Optional[str], str]:
        if len(hits) == 1:
            return hits[0]["roll"], ""
        if not hits:
            return None, f"There is nobody '{said}' in this group."
        return None, f"Who is '{said}'? " + " or ".join(f"{s.get('name') or 'roll'} ({s['roll']})" for s in hits[:4]) + "."
