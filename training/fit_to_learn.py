"""
Which right answers nobody should learn from. Codex and Gemini read the first 1,500 examples on 30 December 2026 and found about every sixth one bad, though
its number was right: a small model goes on after the answer, refuses in broken Gujarati, promises that somebody will come and repair it, or translates
"bookshop" into something else. No program can tell whether a sentence sounds right. But the good ones look alike, and only those are kept: short, in words that
the question or many other answers use too, and nothing after the answer. Nothing is ever rewritten.
"""

from __future__ import annotations

import collections
import hashlib
import json
import re
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Set, Tuple

ANSWERS = ("documents", "orders", "rooms", "nothing")
_THROWN_OUT = Path(__file__).with_name("thrown_out.txt")  # the lines that Codex or Gemini named, as fingerprints
_SCRIPT = {"hi": "\u0900-\u097f", "mr": "\u0900-\u097f", "gu": "\u0a80-\u0aff", "ta": "\u0b80-\u0bff", "bn": "\u0980-\u09ff"}
_WORD = re.compile("[\u0900-\u0963\u0966-\u0dff\u200c\u200d]+|[^\\W\\d_]+")  # Indian words with their vowel signs and without the danda
_SEATS = {"hi": "सीट|लोग|जगह|व्यक्ति", "gu": "સીટ|લોક|બેઠક|જગ્યા|વ્યક્તિ", "mr": "जागा|सीट|जण|लोक|आसन|व्यक्ती", "ta": "இருக்கை|பேர்|பேரு|சீட்|நபர்|மக்கள்", "bn": "আসন|সিট|জন|লোক|ব্যক্তি"}
# How somebody says honestly that it is not known. "There is no fee" is a claim, and it had been learned as if it was such an answer.
_NOT_KNOWN = re.compile(
    r"\b(?:do(?:es)?\s+not|don't|doesn't|cannot|can't)\s+(?:know|say|have|mention|find|tell)\b|\bno\s+(?:information|mention)\b|\bnot\s+(?:mentioned|known|available\s+in\s+the\s+documents)\b"
    r"|\b(?:weiß|weiss|kenne)\b[^.]*\bnicht\b|\bkeine?\s+(?:informationen|angaben|auskunft)|\bnicht\s+(?:bekannt|angegeben|erwähnt|genannt)|\bje\s+ne\s+(?:sais|connais|trouve)\s+pas|\baucune\s+information|\bpas\s+(?:mentionn|indiqu|précis|d'information|connu)"
    r"|\bno\s+(?:sé|lo\s+sé|tengo|se\s+menciona|se\s+especifica|se\s+indica|hay\s+información|conozco|dispongo|encuentro)\b|\b(?:pata|maloom|malum|jaankari|jankari|information|mention)\b[^.]*\bnah?i[n]?\b|\bnah?i[n]?\b[^.]*\b(?:pata|maloom|malum|jaankari|jankari)\b", re.I)
_OFFICE = re.compile(r"\b(?:office|büro|oficina|bureau|documents?|dokumente?n?|documentos?)\b", re.I)
_MACHINERY = re.compile(r"\b(?:tools?|search_\w+|ask_campus|provided|step\s+[12]|(?:the|die)\s+(?:number|zahl)\s+(?:is|ist)|button)\b", re.I)
_ENGLISH_LEFT = re.compile(r"\b(?:office|staff|student|students|room|floor|building|rupees?|working|days)\b", re.I)
_YES = re.compile(r"^\W*(?:yes|ja|s[íi]|oui|haa?n|ji|हाँ|हां|जी|હા|होय|हो|ஆம்|ஆமாம்|হ্যাঁ)(?![\w\u0900-\u0dff])", re.I)
_NO = re.compile(r"^\W*(?:no|nein|non|nah?i[n]?|नहीं|ના|नाही|இல்லை|না)(?![\w\u0900-\u0dff])", re.I)
_AT_MOST = re.compile(r"\b(?:l[íi]mite?|höchstens|maximal|maximum|au plus|máximo|at most|up to|only)\b|अधिकतम|વધુમાં|जास्तीत|அதிகபட்ச|সর্বোচ্চ|সর্বাধিক", re.I)


def fingerprint(row: Dict[str, Any]) -> str:
    last = row["messages"][-1]
    return hashlib.sha256(json.dumps([row["ask"], last.get("content") or "", [c["function"] for c in last.get("tool_calls") or []]], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:20]


@lru_cache(maxsize=1)
def thrown_out() -> Set[str]:
    return set(_THROWN_OUT.read_text(encoding="utf-8").split()) if _THROWN_OUT.exists() else set()


def sentences(text: str) -> List[str]:
    return [s for s in re.split(r"(?<=[.!?।])\s+(?=\S)", text.strip()) if s]


def language(row: Dict[str, Any]) -> str:
    """The language that is read and written there. Where the app asks once more in English, everything is English, whatever the person speaks."""
    from backend.other_languages import language_of
    return "en" if row["kind"] in ANSWERS and language_of(row["ask"]) == "en" else str(row["language"])


def was_named(row: Dict[str, Any]) -> bool:
    """Whether Codex or Gemini named this line. To be asked before anything is cut off."""
    return fingerprint(row) in thrown_out()


def cut_to_what_is_learned(row: Dict[str, Any]) -> Dict[str, Any]:
    """After a button the app always says the same sentence itself. What the model says there is never shown, so it is not learned, and it cannot promise anything."""
    if row["kind"] != "wishes":
        return row
    calls = [n for n in row["learn"] if row["messages"][n].get("tool_calls")]
    return {**row, "messages": row["messages"][:calls[0] + 1], "learn": calls[:1]} if calls else row


def _pairs(text: str) -> List[Tuple[str, str]]:
    """Which word stands behind which, with every number as the same one."""
    said = [w.lower() for w in _WORD.findall(re.sub(r"[A-Z]{1,3}-?\d+|\d+(?:[:.,]\d+)*", " nnn ", text))]
    return list(zip(said, said[1:]))  # noqa: B905 - one less on purpose


class Judge:
    """Reads all candidates first: a word that stands in the answers to several different questions is an ordinary word, one that stands in one of them only may be nonsense."""

    def __init__(self, rows: Iterable[Dict[str, Any]]) -> None:
        from training.colleges import FREE_ASKS, LIMIT_ASKS, ROOM_ASKS, SUM_ASKS, TOPICS, UNKNOWN
        self.asked: Dict[str, Set[str]] = collections.defaultdict(set)
        for ways in (*(t.asks for t in TOPICS), *LIMIT_ASKS.values(), *SUM_ASKS.values(), UNKNOWN, FREE_ASKS, *ROOM_ASKS.values()):
            for of, texts in ways.items():
                for text in texts:
                    self.asked[of] |= {w.lower() for w in _WORD.findall(re.sub(r"\{\w+\}", " ", text))}
        where: Dict[str, Dict[str, Set[str]]] = collections.defaultdict(lambda: collections.defaultdict(set))
        for row in rows:
            if row["kind"] in ANSWERS:
                form = re.sub(r"[A-Z]{1,3}-?\d+|\d+", "#", row["ask"])
                for w in {w.lower() for w in _WORD.findall(str(row["messages"][-1].get("content") or ""))}:
                    where[language(row)][w].add(form)
        beside: Dict[str, collections.Counter[Tuple[str, str]]] = collections.defaultdict(collections.Counter)
        for row in {(r["ask"], str(r["messages"][-1].get("content") or "")): r for r in rows if r["kind"] in ANSWERS}.values():
            beside[language(row)].update(set(_pairs(str(row["messages"][-1].get("content") or ""))))
        self.beside = {of: {p for p, n in found.items() if n >= 3} for of, found in beside.items()}
        self.usual = {of: {w for w, forms in words.items() if len(forms) >= 3} for of, words in where.items()}

    def strange_words(self, text: str, of: str, read: str) -> List[str]:
        """Words that neither the questions of this language nor the answers to three different ones have. A name that the document has is no strange word."""
        asked, there = self.asked[of], {w.lower() for w in _WORD.findall(read)}
        return [w for w in (w.lower() for w in _WORD.findall(text)) if len(w) > 2 and w not in asked and w not in self.usual.get(of, ()) and w not in there
                and not any(len(a) > 3 and w.startswith(a[:max(4, len(a) - 2)]) for a in asked)]

    def why_not(self, row: Dict[str, Any]) -> str:
        if why := badly_said(row):
            return why
        of, text = language(row), str(row["messages"][-1].get("content") or "")
        if row["kind"] not in ANSWERS or of == "en":
            return ""
        if self.strange_words(text, of, " ".join(str(m.get("content") or "") for m in row["messages"] if m["role"] == "tool")):
            return "words that no other answer uses"
        both = [p for p in _pairs(text) if "nnn" not in p]
        if any(a == b for a, b in both):
            return "a word twice"
        return "an order of words that hardly any other answer has" if of in _SCRIPT and set(both) - self.beside.get(of, set()) - set(_pairs(row["ask"])) else ""


def badly_said(row: Dict[str, Any]) -> str:
    """What can be seen in the line alone. training/make_examples.py asks this at once, so that the model gets another try."""
    kind = row["kind"]
    if kind == "into their language":  # Gemini found most of them bad, and there are too few to learn anything from
        return "a finished answer in another language"
    return _form(row) if kind == "forms" else _button(row) if kind == "wishes" else _translation(row) if kind == "into English" else _answer(row)


def _answer(row: Dict[str, Any]) -> str:
    from backend.assistant_model import _without_a_doubtful_yes
    from backend.other_languages import language_of, weekdays_in, with_its_day
    text, of, question = str(row["messages"][-1].get("content") or ""), language(row), row["ask"]
    if row["messages"][-1]["role"] != "assistant" or not text:
        return "no answer"
    if len(row["learn"]) > 1 and any(str(row["messages"][n].get("content") or "").strip() for n in row["learn"][:-1]):
        return "talks before it looks"
    read = " ".join(str(m.get("content") or "") for m in row["messages"] if m["role"] == "tool")
    parts = sentences(text)
    if _MACHINERY.search(text) or len(text) > 260:
        return "speaks of its tools, or too long"
    if any(ord(c) >= 0x900 and not re.search(f"[{_SCRIPT.get(of, '')}।\u200c\u200d]", c) for c in text if ord(c) < 0xe00) or of == "mr" and "।" in text or of in _SCRIPT and language_of(text) == "en":
        return "letters of another language"
    if of == "hinglish" and language_of(text) == "en" and re.search(r"[a-z]{3}", text) or of in ("es", "fr", "de", "hinglish") and of != "hinglish" and _ENGLISH_LEFT.search(re.sub(r"[“\"][^”\"]*[”\"]", "", text)):
        return "English words"
    if row["kind"] == "nothing":
        if of in _SCRIPT:
            return "a refusal in an Indian language"
        if not _NOT_KNOWN.search(parts[0]) or re.search(r"\d", text):
            return "a claim where nothing is known"
        if len(parts) > 2 or len(parts) == 2 and not _OFFICE.search(parts[1]):
            return "goes on after the answer"
    elif len(parts) > (2 if of == "en" else 1) or any(not re.search(r"\d", s) or _NOT_KNOWN.search(s) for s in parts[1:]):
        return "goes on after the answer"
    if row["kind"] != "nothing" and of != "en" and re.sub(r"\W+$", "", question).lower() in text.lower():  # "Until when can the music room be used 20:15"
        return "the question once more"
    if row["kind"] == "rooms":
        if "There is no room" in read and not re.search(r"\b[A-Z]{1,4}-?\d", question):
            return "the question was misread"
        meant = with_its_day(question, "Is it free?")
        today = re.search(r"\b(\d{1,2} [A-Z][a-z]+ \d{4})\b", str(row["messages"][0].get("content")))
        if today and "tomorrow" in meant:
            day = datetime.strptime(today[1], "%d %B %Y") + timedelta(days=2 if "after" in meant else 1)
            if not re.search(rf"\b{day.day} {day:%b}", read):
                return "the wrong day was looked up"
        if of in _SCRIPT and re.search(r"\b(?:seats|people)\b", read) and re.search(r"(?<![\w-])\d{2,3}(?!\w)", text) and not re.search(_SEATS[of], text):
            return "a number without what it counts"
    if weekdays_in(text) - weekdays_in(read) - weekdays_in(question):
        return "another day of the week"
    if of == "en" and _without_a_doubtful_yes(text, question) != text:
        return "yes and no"
    against, enough = re.search(r"over the limit|not enough|too (?:late|early)", read), re.search(r"within the limit|that is enough", read)
    if bool(against) != bool(enough) and (_YES if against else _NO).match(text):
        return "yes where it is no"
    if re.search(r"\b(?:needs?|at least)\b\s+(?:\w+\s+){0,2}?\d", read) and not re.search(r"\b(?:at most|up to|maximum|only|not later|within)\b", read, re.I) and _AT_MOST.search(text):
        return "at least became at most"
    return ""


def _form(row: Dict[str, Any]) -> str:
    from backend.supervisor import _TOO_BIG, _TROUBLE
    try:
        said = json.loads(str(row["messages"][-1]["content"]))
    except ValueError:
        return "no form"
    if any(v in (None, "", [], {}) for v in said.values()):
        return "a form with empty entries"
    if said.get("only_trouble") and (not _TROUBLE.search(row["ask"]) or _TOO_BIG.search(row["ask"])):
        return "a form that leaves classes out"
    return "more in the form than was said" if set(said) - {"task", "students", "day", "start", "end", "first_day", "last_day", "minutes", "only_trouble"} else ""


def _button(row: Dict[str, Any]) -> str:
    call = (row["messages"][-1].get("tool_calls") or [{"function": {"name": "", "arguments": {}}}])[0]["function"]
    said = str((call["arguments"] or {}).get("instruction", "")) if call["name"] == "propose_instruction" else ""
    if not said:
        return "no button"
    if said.lower().startswith("book"):
        return ""  # the room, the day, the times and the number were checked when it was made
    lock = re.search(r"\block\b|Schloss|serrure|cerradura|பூட்டு|তালা|ताला|कुलूप|કડી|તાળ", row["ask"], re.I)
    return "" if re.search(r"\block" if lock else r"\bleak|\bwater\b|\bdripp", said, re.I) else "another fault than the person named"


# Words that a good translation may bring in although no English question of the program has them. Everything else is a mistake of the model more often than not.
_MAY_COME_IN = frozenset((
    "room peopl leak sit suffici sufficient roof tim pric last build pool one paid between together need wooden dripp laboratory used long start kept fit shop look requir identification us extra guesthous creat each use percent "
    "percentag until maximum minimum get many week offer allow train admit simultaneously woodwork chang exchang delay late day can much").split())


def _translation(row: Dict[str, Any]) -> str:
    from backend.other_languages import _HOUSE
    from training.gather import _meaning, same_in_english
    question, said = row["ask"], str(row["messages"][-1].get("content") or "")
    ways = same_in_english(question)
    if not ways or len(ways) > 6:
        return "a translation that nothing can be held against"
    if _HOUSE.search(question) and not re.search(r"\b(?:building|block)\b", said, re.I):
        return "a translation without the building"
    code = re.search(r"\b[A-Z]{1,4}-?\d{1,4}\b", question)
    if any("It would be great to have" in w for w in ways):
        return "" if re.match(r"(?:Please |Can you |Could you )?(?:book|reserve)\b", said, re.I) and code and code[0] in said and "tomorrow" in said else "a wish that became a question"
    if any(re.search(r"\bfree\b|somewhere to sit", w) for w in ways):  # looking for a free room
        return "" if re.search(r"\b(?:free|available)\b", said, re.I) and re.search(r"\broom\b", said, re.I) and not re.search(r"\b(?:book|reserve|how many)\b", said, re.I) and not re.search(r"\b[A-Z]{1,4}-?\d|\broom \d", said) else "a question that became something else"
    meanings, here = [_meaning(w) for w in ways], _meaning(said)
    lost = {w for w in set.intersection(*meanings) - here if not re.search(r"\d", w)}
    came = {w for w in here - set().union(*meanings) - _MAY_COME_IN if not re.search(r"\d", w)}
    if lost or came:
        return "a translation that lost something" if lost else "a translation with words of its own"
    return "a translation without the unit" if all(re.search(r"\bminutes?\b", w) for w in ways) and "minute" not in said else ""
