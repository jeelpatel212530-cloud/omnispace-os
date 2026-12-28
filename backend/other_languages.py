"""
Questions about rooms in Hindi and Gujarati, also written with Latin letters ("kal 3 baje kaunsa room khali hai"), as the English
sentence that the assistant understands. Without a language model, and only for what people ask most: which room is free, when, where it
is, what is on, holidays, faults and bookings. Everything else gives None, and a language model answers if the institution has one.

Used by backend/assistant.py. A sentence that would change something is never carried out
from here: the person sees the English sentence and presses it.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Optional, Tuple

Words = Tuple[Tuple[str, str], ...]  # (pattern, English)



# Marks of vowels are not letters for \w in every case, so words end where a space or a sign is.
_END = r"(?=[\s,.?!।]|$)"
_BEGIN = r"(?:(?<=[\s,.?!।])|^)"


def _word(text: str) -> "re.Pattern[str]":
    return re.compile(rf"{_BEGIN}(?:{text}){_END}")


DAYS: Words = (
    ("par?so|परसों|પરમ ?દિવસે?", "the day after tomorrow"), ("kal|कल|કાલે|આવતી ?કાલે", "tomorrow"), ("aa?j|आज|આજે", "today"), ("abhi|अभी|હમણાં|અત્યારે|હાલ", "now"),
    ("som(?:vaa?r)|सोमवार|સોમવારે?", "monday"), ("mangal(?:vaa?r)|मंगलवार|મંગળવારે?", "tuesday"), ("budh(?:vaa?r)|बुधवार|બુધવારે?", "wednesday"),
    ("guru(?:vaa?r)|brihaspati(?:vaa?r)|गुरुवार|गुरूवार|ગુરુવારે?|ગુરૂવારે?", "thursday"), ("shukra(?:vaa?r)|शुक्रवार|શુક્રવારે?", "friday"), ("shani(?:vaa?r)|शनिवार|શનિવારે?", "saturday"),
    ("ravi(?:vaa?r)|itvaa?r|रविवार|इतवार|રવિવારે?", "sunday"),
)
_DAYS = [(_word(p), e) for p, e in DAYS]
_HALF = (("am", _word("subah|savere|सुबह|सवेरे|સવારે|સવારના")), ("pm", _word("dopa?har|shaa?m|raat|दोपहर|शाम|रात|બપોરે|બપોરના|સાંજે|સાંજના|રાત્રે")))
_AT = r"(\d{1,2})(?:[:.](\d\d))?"
_TO = re.compile(rf"{_BEGIN}{_AT}\s*(?:baje\s+)?(?:se|से|થી|-|to)\s*{_AT}\s*(?:baje|बजे|વાગ્યે|વાગે|વાગ્યા)")
_ONE = re.compile(rf"{_BEGIN}{_AT}\s*(?:baje|बजे|વાગ્યે|વાગે|વાગ્યા)")
_PEOPLE = re.compile(rf"{_BEGIN}(\d{{1,4}})\s*(?:logo?n?|log|chhaa?tro?n?|students?|bacch?o?n?|लोगों|लोग|छात्रों|छात्र|विद्यार्थियों|विद्यार्थी|बच्चों|લોકો|વિદ્યાર્થીઓ|વિદ્યાર્થી|છાત્રો|જણ){_END}")
_CODE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{1,6}-?\d{1,4}[A-Za-z]?(?![A-Za-z0-9])")
_ROOM = _word("room|rooms|kamr[ae]|class ?rooms?|hall|lab|कमरा|कमरे|रूम|क्लासरूम|हॉल|लैब|રૂમ|ઓરડો|ઓરડા|ક્લાસરૂમ|હોલ|લેબ|વર્ગખંડ")
_FREE = _word("khaa?l[iy]|free|खाली|फ्री|ખાલી|ફ્રી")
_WHEN = _word("kab|कब|ક્યારે")
_WHERE = _word("kahaa?n?|kidhar|कहाँ|कहां|किधर|ક્યાં")
_HOW = _word("kaise|कैसे|કેવી રીતે|કેમ")
_GO = _word("jaa?u?n?|jaaye?n?|jana|pahun?che?n?|pahunchu|जाऊँ|जाऊं|जाएं|जाएँ|जाना|पहुंचें|पहुँचे|જવું|જવાય|પહોંચવું|જાઉં")
_LESSON = _word("class|lecture|क्लास|कक्षा|लेक्चर|ક્લાસ|લેક્ચર|વર્ગ")
_HOLIDAY = _word("chh?utti|avkash|छुट्टी|अवकाश|રજા")
_BROKEN = _word("kharaa?b|toota|tuta|band pada|खराब|ख़राब|टूटा|टूटी|ખરાબ|તૂટેલું|બગડેલું")
_BOOK = _word("book(?: kar(?:o|na|do|iye)?)?|बुक(?: कर(?:ो|ना|ें)?)?|બુક(?: કરો)?")
_PAST = _word("tha|thi|the|hua|था|थी|थे|हुआ|હતો|હતી|હતું")
_THINGS = (("projector", _word("projector|प्रोजेक्टर|પ્રોજેક્ટર")), ("fan", _word("pankh?a|fan|पंखा|પંખો")), ("light", _word("light|batti|bulb|लाइट|बत्ती|बल्ब|લાઈટ|લાઇટ|બલ્બ")),
           ("air conditioner", _word("ac|a\\.c\\.|एसी|એસી")), ("microphone", _word("mike?|माइक|માઈક")), ("computer", _word("computer|कंप्यूटर|કમ્પ્યુટર")), ("door", _word("darwaa?za|दरवाज़ा|दरवाजा|દરવાજો")))
# Words that only these languages have. Without one of them the sentence is not looked at.
_THEIRS = re.compile(r"[\u0900-\u097f\u0a80-\u0aff]|" + _word("hai|hain|kya|kaun(?: ?s[aei])?|kab|kahaa?n?|kidhar|kaise|baje|khaa?l[iy]|kamr[ae]|chh?utti|kharaa?b|kal|aaj|abhi|karo|mein|koi").pattern)


def _digits(text: str) -> str:
    return "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c for c in text)


def _clock(hour: str, minute: Optional[str], half: str) -> str:
    n = int(hour)
    if n > 12:
        return f"{n}:{minute or '00'}"
    half = half or ("am" if 7 <= n <= 11 else "pm")  # a campus is open from seven in the morning
    if half == "pm" and n == 12:
        half = "pm"
    return f"{n}{f':{minute}' if minute else ''} {half}"


def in_english(text: str) -> Optional[str]:
    said = re.sub(r"\s+", " ", _digits(text or "")).strip()
    low = said.lower()
    if not said or not _THEIRS.search(low) or _PAST.search(low):
        return None
    codes = _CODE.findall(said)
    code = codes[0].upper() if len(codes) == 1 else ""
    day = next((english for pattern, english in _DAYS if pattern.search(low)), "")
    half = next((h for h, pattern in _HALF if pattern.search(low)), "")
    time = ""
    if m := _TO.search(low):
        end = _clock(m[3], m[4], half)
        time = f" from {_clock(m[1], m[2], half)} to {end}"
    elif m := _ONE.search(low):
        time = f" at {_clock(m[1], m[2], half)}"
    people = f" for {m[1]} people" if (m := _PEOPLE.search(low)) else ""
    when = f"{f' {day}' if day else ''}{time}"
    if _BROKEN.search(low) and code:
        thing = next((name for name, pattern in _THINGS if pattern.search(low)), "")
        return f"report a broken {thing} in {code}" if thing else None
    if _BOOK.search(low) and code and time:
        return f"book {code}{when}"
    if _HOLIDAY.search(low) and day:
        return f"is {day} a holiday?"
    if _FREE.search(low):
        if code:
            return f"when is {code} free{f' {day}' if day and day != 'now' else ''}?" if _WHEN.search(low) else f"is {code} free{when}?"
        return f"which rooms are free{when or ' now'}{people}?" if _ROOM.search(low) or people else None
    if code and _WHERE.search(low):
        return f"where is {code}?"
    if code and _HOW.search(low) and _GO.search(low):
        return f"directions to {code}"
    if code and _LESSON.search(low):
        return f"what is on in {code}{when or ' now'}?"
    return None
