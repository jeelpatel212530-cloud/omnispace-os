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
    ("par?so|परसों|પરમ ?દિવસે?|param ?divase?", "the day after tomorrow"),
    ("kal|(?:aa?v[ti]i? ?)?kaa?le|कल|(?:આવતી ?|ગઈ ?|ગઇ ?)?કાલે|ga[iy]i? ?kaa?le?", "tomorrow"), ("aa?je?|आज|આજે?", "today"), ("abhi|अभी|હમણાં|અત્યારે|હાલ|hamna|atyare", "now"),
    ("som(?:vaa?re?)|सोमवार|સોમવારે?", "monday"), ("mangal(?:vaa?re?)|मंगलवार|મંગળવારે?", "tuesday"), ("budh(?:vaa?re?)|बुधवार|બુધવારે?", "wednesday"),
    ("guru(?:vaa?re?)|brihaspati(?:vaa?r)|गुरुवार|गुरूवार|ગુરુવારે?|ગુરૂવારે?", "thursday"), ("shukra(?:vaa?re?)|शुक्रवार|શુક્રવારે?", "friday"), ("shani(?:vaa?re?)|शनिवार|શનિવારે?", "saturday"),
    ("ravi(?:vaa?re?)|itvaa?r|रविवार|इतवार|રવિવારે?", "sunday"),
)
# Hindi has one word for yesterday and tomorrow, and Gujarati nearly: the verb tells which.
_BEFORE = {"tomorrow": "yesterday", "the day after tomorrow": "the day before yesterday", "today": "today"}
_DAYS = [(_word(p), e) for p, e in DAYS]
_YESTERDAY = _word("ગઈ ?કાલે?|ગઇ ?કાલે?|ga[iy]i? ?kaa?le?|बीते कल|beete kal")
_NEXT, _LAST = _word("agl[ei]|अगले|अगली|આવતા|આવતી|aa?vta"), _word("pi[ck]?c?hh?l[ei]|gaye?|पिछले|पिछली|ગયા|ગત|gaya")
_WEEK = _word("haft[ea]|saptaa?h|हफ़्ते|हफ्ते|हफ़्ता|हफ्ता|सप्ताह|અઠવાડિયે|અઠવાડિયા|અઠવાડિયું|athvadiye")
_DATE = re.compile(rf"{_BEGIN}(\d{{1,2}} (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*|\d{{4}}-\d\d-\d\d){_END}")
_HALF = (("morning", _word("subah|savere|savaa?re?|savarna|सुबह|सवेरे|સવારે?|સવારના")), ("afternoon", _word("dopa?har|bapore?|दोपहर|બપોરે?|બપોરના")), ("evening", _word("shaa?m|saa?nje?|शाम|સાંજે?|સાંજના")),
         ("night", _word("raat|raatre?|ratre|रात|રાત્રે|રાતે|રાતના")))
_BAJE = "(?:baje|बजे|vaa?gy?[ea]|વાગ્યે|વાગે|વાગ્યા|વાગ્યાના)"
_AT = r"(\d{1,2})(?:[:.](\d\d))?"
_FROM = "(?:se|से|થી|thi|-|to)"
_TO = re.compile(rf"{_BEGIN}{_AT}\s*(?:{_BAJE}\s*)?{_FROM}\s*{_AT}\s*{_BAJE}")
_ONE = re.compile(rf"{_BEGIN}{_AT}\s*{_BAJE}")
_HOURS = re.compile(rf"{_BEGIN}(\d)\s*(?:ghante?|ghanta|kalaa?k|घंटे|घंटा|घण्टे|કલાક){_END}")
_NUMBERS = {word: n for n, words in enumerate((
    "ek|एक|એક", "do|दो|બે|be", "teen|tin|तीन|ત્રણ|tran", "chaa?r|चार|ચાર", "paa?n?ch|पाँच|पांच|પાંચ", "chh?[ae]h?|छह|छः|छे|છ", "saa?t|सात|સાત", "aa?th|आठ|આઠ", "nau|nav|नौ|નવ", "das|दस|દસ|દશ",
    "gya?a?rah|agiyaa?r|ग्यारह|અગિયાર", "baa?rah?|बारह|બાર"), 1) for word in words.split("|")}
_NUMBER = "|".join(_NUMBERS)
_HALVES = (("sadhe|saa?dh?e|saa?da|साढ़े|साढे|સાડા", 30), ("savaa?|सवा|સવા", 15), ("pau?ne|pona|पौने|પોણા", -15))
_CLOCK_WORDS = re.compile(rf"{_BEGIN}(?:{_BAJE}|baj\w*|बज\w*|{'|'.join(words for words, _ in _HALVES)}|dedh|dhaa?i|adhaa?i|डेढ़|ढाई|દોઢ|અઢી){_END}")
_PLACE = _word("block|building|bhavan|floor|manzil|ब्लॉक|बिल्डिंग|भवन|मंज़िल|मंजिल|બ્લોક|બિલ્ડિંગ|ભવન|માળે?")
_PEOPLE = re.compile(rf"{_BEGIN}(\d{{1,4}})\s*(?:logo?n?|log|chhaa?tro?n?|students?|bacch?o?n?|लोगों|लोग|छात्रों|छात्र|विद्यार्थियों|विद्यार्थी|बच्चों|લોકો|વિદ્યાર્થીઓ|વિદ્યાર્થી|છાત્રો|જણ){_END}")
_CODE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{1,6}-?\d{1,4}[A-Za-z]?(?![A-Za-z0-9])")
_ROOM = _word("room|rooms|kamr[ae]|class ?rooms?|hall|lab|कमरा|कमरे|रूम|क्लासरूम|हॉल|लैब|રૂમ|ઓરડો|ઓરડા|ક્લાસરૂમ|હોલ|લેબ|વર્ગખંડ")
_FREE = _word("khaa?l[iy]|khaa?lee|free|खाली|फ्री|ખાલી|ફ્રી")
_WHEN = _word("kab|कब|ક્યારે")
_WHERE = _word("kahaa?n?|kidhar|कहाँ|कहां|किधर|ક્યાં")
_HOW = _word("kaise|कैसे|કેવી રીતે|કેમ")
_GO = _word("jaa?u?n?|jaaye?n?|jana|pahun?che?n?|pahunchu|जाऊँ|जाऊं|जाएं|जाएँ|जाना|पहुंचें|पहुँचे|જવું|જવાય|પહોંચવું|જાઉં")
_LESSON = _word("class|lecture|क्लास|कक्षा|लेक्चर|ક્લાસ|લેક્ચર|વર્ગ")
_HOLIDAY = _word("chh?utti|avkash|छुट्टी|अवकाश|રજા")
_BROKEN = _word("kharaa?b|toota|tuta|band pada|खराब|ख़राब|टूटा|टूटी|ખરાબ|તૂટેલું|બગડેલું")
_BOOK = _word("book(?: kar(?:o|na|do|iye)?)?|बुक(?: कर(?:ो|ना|ें)?)?|બુક(?: કરો)?")
_PAST = _word("tha|thi|the|thee|था|थी|थे|थीं|હતો|હતી|હતું|હતા|હતાં|hat[aio]|hatun?")
_DONE = _word("hua|hui|हुआ|हुई|થયું|થયો")
_THINGS = (("projector", _word("projector|प्रोजेक्टर|પ્રોજેક્ટર")), ("fan", _word("pankh?a|fan|पंखा|પંખો")), ("light", _word("light|batti|bulb|लाइट|बत्ती|बल्ब|લાઈટ|લાઇટ|બલ્બ")),
           ("air conditioner", _word("ac|a\\.c\\.|एसी|એસી")), ("microphone", _word("mike?|माइक|માઈક")), ("computer", _word("computer|कंप्यूटर|કમ્પ્યુટર")), ("door", _word("darwaa?za|दरवाज़ा|दरवाजा|દરવાજો")))
# Words that only these languages have. Without one of them the sentence is not looked at.
_THEIRS = re.compile(r"[\u0900-\u097f\u0a80-\u0aff]|" + _word("hai|hain|kya|kaun(?: ?s[aei])?|kab|kahaa?n?|kidhar|kaise|baje|khaa?l[iy]|kamr[ae]|chh?utti|kharaa?b|kal|aaj|abhi|karo|mein|koi|chh?e|kayo|kaya|vaa?gye|baje").pattern)


def _digits(text: str) -> str:
    return "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c for c in text)


def _with_digits(text: str) -> str:
    """'sadhe teen baje' as '3:30 baje', and 'teen baje' as '3 baje'."""
    text = re.sub(rf"{_BEGIN}(?:dedh|डेढ़|દોઢ)(?=\s*{_BAJE})", "1:30", text)
    text = re.sub(rf"{_BEGIN}(?:dhaa?i|adhaa?i|ढाई|અઢી)(?=\s*{_BAJE})", "2:30", text)
    text = re.sub(rf"{_BEGIN}({_NUMBER})(?=\s*(?:{_BAJE}|{_FROM}\s+(?:\d|{_NUMBER})))", lambda m: _number(m[1]), text)
    for words, minutes in _HALVES:
        def told(m: "re.Match[str]", minutes: int = minutes) -> str:
            hour = int(_number(m[1]))
            return f"{hour}:{minutes}" if minutes > 0 else f"{hour - 1 or 12}:{60 + minutes}"
        text = re.sub(rf"{_BEGIN}(?:{words})\s+(\d{{1,2}}|{_NUMBER})(?=\s*(?:{_BAJE}|{_FROM}\s))", told, text)
    return text


def _number(word: str) -> str:
    return word if word.isdigit() else str(next(n for pattern, n in _NUMBERS.items() if re.fullmatch(pattern, word)))


class _Unclear(Exception):
    """The day or the time could mean something else than what would be answered."""


def _clock(hour: str, minute: Optional[str], half: str, after: int = 0) -> Tuple[str, int]:
    """The time in English, and its hour. `after`: the hour at which it begins, for the end of a time."""
    n = int(hour)
    if n > 24 or half == "night" and n < 5:
        raise _Unclear
    if n > 12 or n == 0:
        return f"{n}:{minute or '00'}", n
    if half == "night" and n == 12 and not minute:
        return "midnight", 24
    pm = {"morning": n == 12, "afternoon": n not in (10, 11), "evening": True, "night": True}.get(half, not 7 <= n <= 11)  # a campus is open from seven in the morning
    if after and n % 12 + (12 if pm else 0) <= after:
        pm = True
    return f"{n}{f':{minute}' if minute else ''} {'pm' if pm else 'am'}", n % 12 + (12 if pm else 0)


def _when(low: str, code: str) -> Tuple[str, str]:
    """The day and the time in English. Every word about them must be understood: a wrong day looks as sure as the right one."""
    past = bool(_PAST.search(low))
    days = list(dict.fromkeys(english for pattern, english in _DAYS if pattern.search(low)))
    halves = [half for half, pattern in _HALF if pattern.search(low)]
    if len(days) > 1 or len(halves) > 1 or _PLACE.search(low):
        raise _Unclear
    day, half = "".join(days), "".join(halves)
    rest = low.replace(code.lower(), " ") if code else low
    following, last = _NEXT.search(low), _LAST.search(low)
    if _YESTERDAY.search(low):
        day = "yesterday"
    elif _WEEK.search(low):
        if day or half:
            raise _Unclear
        day = "last week" if last else "next week" if following else "this week"
    elif day in ("today", "tomorrow", "the day after tomorrow"):
        day = _BEFORE[day] if past else day
    elif day and day != "now":
        day = f"last {day}" if past or last else f"next {day}" if following else day
    if m := _DATE.search(rest):
        if day:
            raise _Unclear
        day, rest = f"on {m[1]}", rest.replace(m[0], " ")
    if m := _PEOPLE.search(rest):
        rest = rest.replace(m[0], " ")
    length = ""
    if m := _HOURS.search(rest):
        length, rest = f" for {m[1]} hour{'s' if m[1] != '1' else ''}", rest.replace(m[0], " ")
    time = ""
    if m := _TO.search(rest):
        begin, hour = _clock(m[1], m[2], half)
        time = f" from {begin} to {_clock(m[3], m[4], half, hour)[0]}"
    elif m := _ONE.search(rest):
        time = f" at {_clock(m[1], m[2], half)[0]}"
    if time and m:
        rest = rest.replace(m[0], " ")
    elif half:  # only "tomorrow in the evening"
        if day.startswith("last ") or day.endswith("week"):
            raise _Unclear
        time, day = (" tonight", "") if day in ("", "today") and half == "night" else (f" this {half}", "") if day in ("", "today") else (f" {half}", day)
    if re.search(r"\d", rest) or _CLOCK_WORDS.search(rest) or past and (not day or day == "now"):
        raise _Unclear
    return day, f"{f' {day}' if day else ''}{time}{length}"


def what_is_unclear(text: str) -> Optional[str]:
    """What to ask back when the sentence is a question about rooms, but not every word about its time was understood."""
    try:
        _read(text)
    except _Unclear:
        return ("I am not sure which day and time you mean, so I looked up nothing. Please say the day and the time with numbers, like 'kal 3 baje' or 'કાલે 3 વાગ્યે', "
                "or ask in English: 'Which rooms are free on 30 December from 3 to 4 pm?'")
    return None


_BY_SIZE = re.compile(r"(?:sabse|सबसे|सर्वात|સૌથી)\s+(?:(bad[aie]|बड़|बड|मोठ|મોટ)|chh?ot[aie]|छोट|लहान|નાન)")


def in_english(text: str) -> Optional[str]:
    try:
        return _read(text)
    except _Unclear:
        return None


# "not", but not "or not": "કોઈ રૂમ ખાલી છે કે નહીં?"
_IS_NOT = re.compile(r"(?<!या )(?<!કે )(?<!की )(?<!ya )(?<!ke )(?<!ki )(?<!कि )(?:नहीं|नही|નથી|નહીં|नाही|नाहीत|\bnahi\w*|\bnathi)")


def _read(text: str) -> Optional[str]:
    said = re.sub(r"\s+", " ", _digits(text or "")).strip()
    low = _with_digits(said.lower())
    if not said or not _THEIRS.search(low) or _DONE.search(low):
        return None
    codes = _CODE.findall(said)
    code = codes[0].upper() if len(codes) == 1 else ""
    past = bool(_PAST.search(low))
    if _BROKEN.search(low) and code and not past:
        thing = next((name for name, pattern in _THINGS if pattern.search(low)), "")
        return f"report a broken {thing} in {code}" if thing else None
    if _BOOK.search(low) and code and not past:
        when = _when(low, code)[1]
        return f"book {code}{when}" if _TO.search(low) or _ONE.search(low) else None
    if _HOLIDAY.search(low) and (day := _when(low, code)[0]) and not past:
        return f"is {day} a holiday?"
    if _FREE.search(low):
        if not code and _IS_NOT.search(low):
            return None  # "अभी कौन से कमरे खाली नहीं हैं?" asks for the others
        people = f" for {m[1]} people" if (m := _PEOPLE.search(low)) else ""
        if not (code or people or _ROOM.search(low)):
            return None
        day, when = _when(low, code)
        if code:
            return f"when is {code} free{f' {day}' if day and day != 'now' else ''}?" if _WHEN.search(low) else f"is {code} free{when}?"
        if not people and _ROOM.search(low) and (size := _BY_SIZE.search(low)):
            return f"which is the {'largest' if size[1] else 'smallest'} room that is free{when or ' now'}?"
        return f"which rooms are free{when or ' now'}{people}?"
    if code and _WHERE.search(low) and not past:
        return f"where is {code}?"
    if code and _HOW.search(low) and _GO.search(low) and not past:
        return f"directions to {code}"
    if code and _LESSON.search(low):
        return f"what is on in {code}{_when(low, code)[1] or ' now'}?"
    return None


# ---- Which language a sentence is in, and the two sentences that the assistant says without a language model ----
_LATIN = {  # (words that only this language has, words that English has as well or that two of them share, letters)
    "de": (r"der|das|dem|des\s+\w+s|ist|sind|ein|eine[nmrs]?|und|für|wie|wo|wer|wann|warum|wieso|wieviel|wohin|welche[rsnm]?|viele?|nicht|ich|wir|gibt|uhr|bitte|kann|kannst|können|könnte[nst]?|darf|dürfen|kostet|kosten|bis|zum|zur|zu|vom|von|werden|wird|wurden?|mir|mich"
           r"|mein(?:e[nmrs]?)?|unser(?:e[nmrs]?)?|ihr(?:e[nmrs]?)?|sie|es|habe[nt]?|sein|auch|nur|noch|schon|mit|ohne|nach|vor|bei|auf|aus|über|unter|oder|aber|wenn|weil|dass|dann|hier|dort|heute|gestern|übermorgen|montags?|dienstags?|mittwochs?|donnerstags?|freitags?|samstags?|sonntags?"
           r"|stunden?|tage?n?|wochen?|minuten|monate?|jahre?|zimmern?|raum|räume[ns]?|gebühr(?:en)?|öffnet|öffnen|geöffnet|geschlossen|erlaubt|verboten|muss|müssen|soll|sollen|möchte|jemand|niemand|keine?[nmrs]?|alle[nrs]?|etwas|nichts|prüfung(?:en)?|bibliothek|fahrr[aä]d(?:er)?|studierende[nr]?|gern|bezahlen|bekomme[nt]?|brauche[nt]?|passt|passen|reicht|reichen|leuten?|personen|läuft|gerade|belegt|frei|plätzen?|sitzplätze|stühle", r"die|was|den|im|am|hat|man|war|mal|morgen|so|will", r"[äöüß]"),
    "fr": (r"le|les|du|est|sont|une|que|qui|quoi|quelle?s?|combien|où|quand|comment|pourquoi|je|nous|vous|tu|dans|pour|puis|peut|peux|pouvons|ne|il|elle|demain|hier|aujourd|au|aux|mes|ses|ces|cet(?:te)?|son|sa|votre|vos|notre|nos|leurs?|avec|sans|chez|sous|vers|très|aussi|être|avoir|avez|avons|suis|est-ce|peut-on|puis-je|y\s+a-t-il"
           r"|sommes|dois|doit|faut|autorisée?s?|interdite?s?|ouverte?s?|fermée?s?|ouvre|ferme|ouvrir|coûtent?|heures?|jours?|semaines?|salles?|chambres?|clé|étudiante?s?|examens?|bibliothèque|cantine|gratuite?s?|vélos?|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|si|s'il|pleut|animaux|personnes|gens|chaises|cours|moment|maintenant|[ldjnmcsq]['’]\w+", r"la|des|un|et|pas|mon|ma|sur|de|plus|on|se|y|en|a", r"[çèêëœùûîïâ]"),
    "es": (r"el|los|las|del|es|está|están|son|una|que|qué|cuánt[oa]s?|cuál(?:es)?|cuándo|quién(?:es)?|dónde|cómo|hay|para|por|puedo|puedes?|pueden?|podemos|mañana|mi|mis|al|tengo|tiene[ns]?|tenemos|ser|estar|con|sin|sobre|entre|hasta|desde|muy|más|menos|también|como|pero|ya|su|sus|tus|este|esta|estos|estas"
           r"|lo|horas?|días?|semanas?|aulas?|habitaci(?:ón|ones)|llaves?|cuestan?|abren?|cierran?|abiert[oa]s?|cerrad[oa]s?|permit(?:id[oa]s?|en?)|exámenes|biblioteca|comedor|bicicletas?|estudiantes?|necesito|quiero|hoy|ayer|personas|gente|caben?|sillas|lunes|martes|miércoles|jueves|viernes|sábado|domingo|mascotas?|llueve|si", r"la|un|de|no|se|y|en|me|gratis|examen|a", r"[¿¡ñáíóú]"),
    "hinglish": (r"hai|hain|ka|ki|ke|kitn[aei]|kaun(?:s[aei])?|kya|kaise|kyun?|kab|kahan?|mein|nahin?|liye|kal|aaj|tak|karo|karna|karte|kar|chahiye|baje|mera|meri|mere|mujhe|hum|humko|aap|tum|yeh|ye|woh|wo|kuch|raha|rahi|rahe|sab|sabse|hoga|hogi|honge|hota|hoti|sakt[aei]|mileg[aei]|milt[aei]|lagt[aei]|lagenge|lageg[aei]"
                 r"|khul[aei]|khult[aei]|khuleg[aei]|gaya|gayi|gaye|jaldi|abhi|wal[aei]|bhi|agar|toh|paisa|paise|rupaye|din|ghante|kamra|kamre|dena|dene|deni|lena|lene", r"ko|se|ho|band|me|pe|par|do|to|ya|hum|koi", ""),
}
_FOUND = {name: (re.compile(rf"(?<![\w'’])(?:{own})(?![\w-])", re.I), re.compile(rf"(?<![\w'’])(?:{shared})(?![\w-])", re.I), re.compile(letters, re.I) if letters else None) for name, (own, shared, letters) in _LATIN.items()}
_MARATHI = re.compile(r"आहे|नाही|किती|कधी|कोण(?:ता|ती|ते|त्या)|दिवशी|वाजता|उद्या|(?:^|\s)मी(?=\s)|येईल|घेतल|(?:^|\s)काय(?=[\s?]|$)|पर्यंत|पाहिजे|(?:हो|जा|अस|शक|लाग|मिळ|दे|ये)त(?:ो|ात)(?=[\s?।.]|$)|असते|शकते|मला|माझ|तुम्ही|आम्ही|कुठे|मध्ये|साठी|आणि|(?:चा|ची|चे|च्या)(?=[\s,.?!।]|$)|ळ")
_HINDI = re.compile(r"(?<!\S)(?:है|हैं|हूँ|हूं|हो|था|थी|थे|क्या|में|मैं|मुझे|मेर[ािीे]|हम|हमें|का|के|की|को|से|और|कब|कहाँ|कहां|कौन|कौनसा|कितन[ािीे]|कैसे|नहीं|सकत[ािीे]|होगा|होगी|रह[ािीे]|कर|करना|चाहिए|चाहता|चाहती|तक|पर|यह|वह|कोई|बिना|लिए)(?=[\s?।.,!]|$)")  # "पर्ची" ends like a word of Marathi and is none
_ENGLISH = re.compile(
    r"\b(?:the|is|are|what|which|how|who|when|where|why|does|did|can|could|may|for|with|my|and|or|of|you|your|it|we|our|there|this|that|has|have|had|from|to|an|at|i|i'm|please|if|not|any|much|many|will|would|should|must|get|need|open|closed|cost|room|rooms|after|before|until|today|tomorrow|day|days|be|been|free|student|students)\b", re.I)
_ENGLISH_TOO = re.compile(r"\b(?:a|in|on|am|was|no|so|do|me|die|hat|man|war)\b", re.I)


def language_of(text: str) -> str:
    """hi, mr, gu, ta, bn, de, fr, es, hinglish, or en for everything else."""
    scripts = [unicodedata.name(c, "").split(" ")[0] for c in text if c.isalpha()]
    for script, language in (("GUJARATI", "gu"), ("TAMIL", "ta"), ("BENGALI", "bn"), ("DEVANAGARI", "mr" if len(_MARATHI.findall(text)) > len(_HINDI.findall(text)) else "hi")):
        if scripts.count(script) > 0.3 * len(scripts):
            return language
    best, sure = _latin_language(text)
    return best if sure > 0 else "en"


def _latin_language(text: str) -> Tuple[str, int]:
    """The language that the small words speak for, and by how much more than for English."""
    counts = {name: 2 * len(own.findall(text)) + len(shared.findall(text)) + (2 * len(set(letters.findall(text.lower()))) if letters else 0) for name, (own, shared, letters) in _FOUND.items()}
    best = max(counts, key=lambda name: counts[name])
    own, _, letters = _FOUND[best]
    only_shared = not own.search(text) and not (letters and letters.search(text.lower()))
    return best, counts[best] - only_shared - 2 * len(_ENGLISH.findall(text)) - len(_ENGLISH_TOO.findall(text))


def surely_foreign(text: str) -> bool:
    """Whether a sentence is surely not English. One word that English has as well is not enough."""
    return language_of(text) in ("hi", "mr", "gu", "ta", "bn") or _latin_language(text)[1] >= 2


NAMES = {"hi": "Hindi", "mr": "Marathi", "gu": "Gujarati", "ta": "Tamil", "bn": "Bengali", "es": "Spanish", "fr": "French", "de": "German", "hinglish": "Hindi written with Latin letters (Hinglish)", "en": "English"}
SAY = {
    "unknown": {
        "en": "I do not know that: neither the data of the campus nor the documents say it. The office can help.",
        "hi": "यह मुझे नहीं पता: यह न कैंपस के डेटा में है, न दस्तावेज़ों में। कार्यालय मदद कर सकता है।",
        "mr": "हे मला माहीत नाही: कॅम्पसच्या माहितीत किंवा कागदपत्रांत ते नाही. कार्यालय मदत करू शकेल.",
        "gu": "આ મને ખબર નથી: કેમ્પસની માહિતીમાં કે દસ્તાવેજોમાં તે નથી. કાર્યાલય મદદ કરી શકે છે.",
        "ta": "இது எனக்குத் தெரியவில்லை: வளாகத்தின் தரவிலோ ஆவணங்களிலோ இது இல்லை. அலுவலகம் உதவ முடியும்.",
        "bn": "এটা আমার জানা নেই: ক্যাম্পাসের তথ্যে বা নথিতে এটি নেই। অফিস সাহায্য করতে পারে।",
        "es": "No lo sé: no está ni en los datos del campus ni en los documentos. La oficina puede ayudar.",
        "fr": "Je ne le sais pas : ce n'est ni dans les données du campus ni dans les documents. Le secrétariat peut vous aider.",
        "de": "Das weiß ich nicht: Es steht weder in den Daten des Campus noch in den Dokumenten. Das Büro kann helfen.",
        "hinglish": "Yeh mujhe nahi pata: yeh na campus ke data mein hai, na documents mein. Office madad kar sakta hai.",
    },
    "press": {
        "en": "I have not done anything yet. If this is what you want, press it.",
        "hi": "मैंने अभी कुछ नहीं किया है। अगर आप यही चाहते हैं, तो इसे दबाएँ।",
        "mr": "मी अजून काहीही केलेले नाही. तुम्हाला हेच हवे असेल तर ते दाबा.",
        "gu": "મેં હજી કંઈ કર્યું નથી. જો તમારે આ જ જોઈતું હોય તો તેને દબાવો.",
        "ta": "நான் இன்னும் எதுவும் செய்யவில்லை. இதுதான் வேண்டுமென்றால், இதை அழுத்துங்கள்.",
        "bn": "আমি এখনও কিছু করিনি। এটাই চাইলে, এটি চাপুন।",
        "es": "Todavía no he hecho nada. Si es esto lo que quieres, púlsalo.",
        "fr": "Je n'ai encore rien fait. Si c'est bien ce que vous voulez, appuyez dessus.",
        "de": "Ich habe noch nichts getan. Wenn du das möchtest, drücke darauf.",
        "hinglish": "Maine abhi kuch nahi kiya hai. Agar yahi chahiye, to ise dabaiye.",
    },
}


_PLACE_IS = {
    "hi": "कमरा {room} {house} इमारत में है, मंज़िल {floor}।", "mr": "खोली {room} {house} इमारतीत आहे, मजला {floor}.", "gu": "રૂમ {room} {house} મકાનમાં છે, માળ {floor}.", "ta": "அறை {room} {house} கட்டிடத்தில் உள்ளது, தளம் {floor}.",
    "bn": "ঘর {room} {house} ভবনে আছে, তলা {floor}।", "es": "{room} está en {house}, planta {floor}.", "fr": "{room} se trouve dans {house}, étage {floor}.", "de": "{room} ist in {house}, Etage {floor}.",
    "hinglish": "{room} {house} mein hai, floor {floor}.",
}


def place_in_words(answer: str, question: str) -> str:
    """Where a room is, in the language of the question and without a language model. "" if the answer says anything else."""
    found = re.fullmatch(r"(?:Directions to [^:]+: )?(?P<room>[\w-]+) is (?:an? [\w /-]+ for \d+ people(?:, with [^,]+)?, )?in (?P<house>[^.,]+), Floor (?P<floor>-?\w+)\.", answer.strip())
    form = _PLACE_IS.get(language_of(question))
    return form.format(**found.groupdict()) if found and form else ""


# The words that a small model mixes up when it writes in an Indian language: it made a Saturday of almost every Friday. In the order of _WRITTEN.
_WRITTEN = ("hi", "gu", "mr", "ta", "bn")
_WORDS_FOR: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ("Monday", r"mon(?:days?)?", ("सोमवार", "સોમવાર", "सोमवार", "திங்கட்கிழமை", "সোমবার")), ("Tuesday", r"tue(?:s(?:days?)?)?", ("मंगलवार", "મંગળવાર", "मंगळवार", "செவ்வாய்க்கிழமை", "মঙ্গলবার")),
    ("Wednesday", r"wed(?:nesdays?)?", ("बुधवार", "બુધવાર", "बुधवार", "புதன்கிழமை", "বুধবার")), ("Thursday", r"thu(?:rs(?:days?)?)?", ("गुरुवार", "ગુરુવાર", "गुरुवार", "வியாழக்கிழமை", "বৃহস্পতিবার")),
    ("Friday", r"fri(?:days?)?", ("शुक्रवार", "શુક્રવાર", "शुक्रवार", "வெள்ளிக்கிழமை", "শুক্রবার")), ("Saturday", r"sat(?:urdays?)?", ("शनिवार", "શનિવાર", "शनिवार", "சனிக்கிழமை", "শনিবার")),
    ("Sunday", r"sun(?:days?)?", ("रविवार", "રવિવાર", "रविवार", "ஞாயிற்றுக்கிழமை", "রবিবার")),
    ("today", r"today", ("आज", "આજે", "आज", "இன்று", "আজ")), ("tomorrow", r"tomorrow", ("कल", "આવતીકાલે", "उद्या", "நாளை", "আগামীকাল")),
    ("room", r"rooms?", ("कमरा", "રૂમ", "खोली", "அறை", "ঘর")), ("seats", r"seats?", ("सीटें", "બેઠકો", "जागा", "இருக்கைகள்", "আসন")), ("floor", r"floors?", ("मंज़िल", "માળ", "मजला", "தளம்", "তলা")),
    ("class", r"class(?:es)?|lessons?", ("क्लास", "વર્ગ", "वर्ग", "வகுப்பு", "ক্লাস")),
    ("at most", r"at most|up to", ("ज़्यादा से ज़्यादा", "વધુમાં વધુ", "जास्तीत जास्त", "அதிகபட்சம்", "সর্বাধিক")), ("at least", r"at least", ("कम से कम", "ઓછામાં ઓછા", "कमीत कमी", "குறைந்தபட்சம்", "কমপক্ষে")),
    ("at the same time", r"at the same time|together", ("एक साथ", "એક સાથે", "एकाच वेळी", "ஒரே நேரத்தில்", "একসঙ্গে")),
    ("is free (nobody is in it)", r"rooms? (?:is|are) free|(?-i:[A-Z]{1,4}-?\d+) is free", ("खाली है", "ખાલી છે", "रिकामी आहे", "காலியாக உள்ளது", "খালি আছে")),
    ("is taken", r"is (?:taken|booked)", ("बुक है", "બુક છે", "बुक आहे", "பதிவு செய்யப்பட்டுள்ளது", "বুক করা আছে")),
)


_DAYS_IN = {
    **{language: tuple(theirs[at] for _, _, theirs in _WORDS_FOR[:7]) for at, language in enumerate(_WRITTEN)},
    "es": ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"), "fr": ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"),
    "de": ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"),
}


def words_for(english: str, language: str, only_days: bool = False) -> str:
    """ "Friday = शुक्रवार, seats = सीटें" for the words of this text that a small model gets wrong in this language, or nothing."""
    if language in _DAYS_IN and language not in _WRITTEN:
        return ", ".join(f"{name} = {theirs}" for (name, pattern, _), theirs in zip(_WORDS_FOR, _DAYS_IN[language]) if re.search(rf"\b(?:{pattern})\b", english, re.I))  # noqa: B905 - only the days
    if language not in _WRITTEN:
        return ""
    at = _WRITTEN.index(language)
    return ", ".join(f"{name} = {theirs[at]}" for name, pattern, theirs in (_WORDS_FOR[:7] if only_days else _WORDS_FOR) if re.search(rf"\b(?:{pattern})\b", english, re.I))


def say(what: str, question: str) -> str:
    """One of the sentences above, in the language of the question."""
    return SAY[what][language_of(question)]


# The words for a day, because a small model leaves them out when it translates ("कल 3 बजे" became "at 3 o'clock"), and then the wrong day would be booked.
# कल and কাল also mean yesterday, so they count only where nothing speaks of the past.
_DAY_IN = (
    ("the day after tomorrow", r"übermorgen|après-demain|pasado\s+mañana|परसों|परवा|પરમ\s?દિવસે|நாளை\s?மறுநாள்|নাளை\s?மறுதினம்|পরশু|parso|parson"),
    ("tomorrow", r"morgen(?!s)|demain|(?<!la )(?<!pasado )mañana|कल|उद्या|(?:આવતી\s?)?(?<!ગઈ )(?<!ગઈ)કાલે|நாளை|আগামী\s?কাল|কাল|kal|kaale"),
    ("on Monday", r"montag|lundi|lunes|सोमवार\w*|સોમવાર\w*|திங்கட்?\w*|সোমবার\w*|somvaa?r"), ("on Tuesday", r"dienstag|mardi|martes|मंगलवार\w*|मंगळवार\w*|મંગળવાર\w*|செவ்வாய்\w*|মঙ্গলবার\w*|mangalvaa?r"),
    ("on Wednesday", r"mittwoch|mercredi|miércoles|बुधवार\w*|બુધવાર\w*|புதன்\w*|বুধবার\w*|budhvaa?r"), ("on Thursday", r"donnerstag|jeudi|jueves|गुरुवार\w*|गुरूवार\w*|ગુરુવાર\w*|வியாழ\w*|বৃহস্পতিবার\w*|guruvaa?r"),
    ("on Friday", r"freitag|vendredi|viernes|शुक्रवार\w*|શુક્રવાર\w*|வெள்ளி\w*|শুক্রবার\w*|shukravaa?r"), ("on Saturday", r"samstag|sonnabend|samedi|sábado|शनिवार\w*|શનિવાર\w*|சனிக்?\w*|শনিবার\w*|shanivaa?r"),
    ("on Sunday", r"sonntag|dimanche|domingo|रविवार\w*|રવિવાર\w*|ஞாயிறு?\w*|রবিবার\w*|ravivaa?r"),
)
_DAY_NAMED = [(english, re.compile(rf"(?<![\w])(?:{words})(?![\w])", re.I)) for english, words in _DAY_IN]
_A_DAY = re.compile(r"\b(?:today|tonight|tomorrow|yesterday|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|\d{4}-\d\d-\d\d|\d{1,2}(?:st|nd|rd|th)?\s+(?:january|february|march|april|may|june|july|august|september|october|november|december))\b", re.I)
_IT_WAS = re.compile(r"\b(?:was|were|did|had|went|yesterday|ago|last)\b", re.I)


def with_its_day(question: str, english: str) -> str:
    """The translation, with the day in it if the question names one and the translation lost it."""
    meant = [day for day, words in _DAY_NAMED if words.search(question)]
    if "the day after tomorrow" in meant and re.search(r"(?<!after )\btomorrow\b", english):
        return re.sub(r"(?<!after )\btomorrow\b", "the day after tomorrow", english, count=1)
    if "the day after tomorrow" in meant:
        meant = [day for day in meant if day != "tomorrow"]
    if len(meant) == 1 and "tomorrow" in meant[0] and not _IT_WAS.search(english):  # "परसों" became "on Saturday", and nobody spoke of a Saturday
        english = re.sub(r"\bon\s+(?:mon|tues|wednes|thurs|fri|satur|sun)day\b", meant[0], english, count=1, flags=re.I)
        if not re.search(r"\baaj\b|आज|આજ|இன்று|আজ|\b(?:heute|hoy|aujourd'hui)\b", question, re.I):  # and "tomorrow" may not become today
            english = re.sub(r"\btoday\b", meant[0], english, count=1, flags=re.I)
    if len(meant) != 1 or _A_DAY.search(english) or meant[0] == "tomorrow" and _IT_WAS.search(english):
        return english
    end = re.search(r"[\s.?!]*$", english)
    at = end.start() if end else len(english)
    return f"{english[:at]} {meant[0]}{english[at:].strip()}"


_AFTER_NOON = re.compile(r"\b(?:nachmittags?|abends?|après-midi|soir|tarde|noche|dopahar|shaam|sham|raat)\b|दोपहर|शाम|रात|दुपार|संध्याकाळ|सायंकाळ|બપોર|સાંજ|રાત|மதிய|மாலை|இரவு|দুপুর|বিকেল|বিকাল|সন্ধ্যা|রাত", re.I)
_BEFORE_NOON = re.compile(r"\b(?:morgens|vormittags?|matin|(?:de|por|en)\s+la\s+mañana|subah|savere|frühs?)\b|सुबह|सवेरे|सकाळ|સવાર|காலை|সকাল|ভোর", re.I)


def with_its_half(question: str, english: str) -> str:
    """ "from 02:00 to 03:00" as "from 14:00 to 15:00", if the question says that it is in the afternoon or evening. "13 Uhr nachmittags" has it already."""
    if not _AFTER_NOON.search(question) or _BEFORE_NOON.search(question) or re.search(r"\b(?:1[3-9]|2[0-3])\s*(?:[:.h]|uhr)|\bafternoon|\bevening|\bnight|\bpm\b", f"{question} {english}", re.I):
        return english
    return re.sub(r"(?<![\d:])0?([1-9]|1[01]):([0-5]\d)(?![\d:])", lambda m: f"{int(m[1]) + 12}:{m[2]}", english)


_HOUSE = re.compile(r"\b(?:building|block|imaa?rat|gebäude|haus|edificio|bâtiment|immeuble)\b|इमारत|बिल्डिंग|भवन|બિલ્ડિંગ|ઇમારત|મકાન|கட்டிட|கட்டட|ভবন|বিল্ডিং|দালান", re.I)
_A_ROOM = re.compile(r"\b[A-Z]{1,4}-?\d{1,4}[A-Z]?\b")


def with_its_place(question: str, english: str) -> str:
    """The question for the building of one room, if the translation asks something else about that room ("R20 kaun si building mein aata hai?")."""
    rooms = set(_A_ROOM.findall(question))
    if len(rooms) != 1 or not _HOUSE.search(question) or re.search(r"\b(?:where|building|block|house|floor|directions?|way)\b", english, re.I) or len(question.split()) > 9:
        return english
    return f"In which building is {rooms.pop()}?"


_LOST = re.compile(r"\bkho\s+(?:ga|di)|\bgum\s+(?:ho|ga)|\bperd(?:ido|ida|í|u|ue)\b|\bverloren\b|खो\s?(?:ग|दि)|गुम|हरव|ખોવા|ખોઈ|தொலை|হারি", re.I)


def with_what_is_lost(question: str, english: str) -> str:
    """ "bus pass kho gaya, naya kitne ka?" became "How much is a new bus pass?", and a new one costs something else than one for a lost one."""
    if not _LOST.search(question) or re.search(r"\b(?:lost|lose|loses|losing|missing|misplaced|gone)\b", english, re.I):
        return english
    return f"I have lost it. {english}"


# "Ich hätte gern W21 morgen von 13 bis 15 Uhr", in all these languages: a wish for one room at one time. Whoever may book gets the button for it, without a model.
_WISHED = re.compile(
    r"\b(?:trag\w*\s+(?:mich|uns)|nutzen|apúnt\w+|apunta\w*|podr[ií]a\w*|puedo|podemos|puis-je|(?:peux|peut|pouvons|pourrai[st]|pourrions)\s+(?:avoir|prendre|utiliser|réserver)|mil\s+sakt[aei]|de\s+d(?:o|ijiye)|dijiye|karwa\s+d(?:o|ijiye)|h[aä]tten?\b.{0,12}\bgern\w*|könnte\w*|kann\s+ich|können\s+wir|brauch(?:e|en|t)|möchten?|bitte|reservier\w*|buch(?:en?|t)|quisi[eé]ra\w*|quiero|queremos|necesit\w+|me\s+gustaría|reserv[ae]\w*|resérv\w+|por\s+favor|voudrai[st]|voudrions|aimerai[st]|aimerions|besoin|réserv\w+|faudrait|il\s+(?:me|nous)\s+faut|s['’]il\s+(?:vous|te)\s+pla[iî]t"
    r"|chahiye|chaiye|chaahiye|chahie|book|reserve|joiye|joie|havi|hava|pahije)\b|चाहिए|बुक|दे\s?(?:दो|दीजिए)|मिल\s+सकत|राखून|आरक्षित|हवी|हवा|हवे|पाहिजे|જોઈએ|બુક|வேண்டும்|தேவை|பதிவு|முன்பதிவு|দরকার|চাই|লাগবে|বুক", re.I)
_NOT_WISHED = re.compile(
    r"\b(?:nicht|kein\w*|no|nunca|ne|pas|nahi\w*|nahin|mat|frei|libres?|khaa?li|free|cancel\w*|stornier\w*|absag\w*|cancelar?|anul\w+|annul\w+|kaputt|roto|rota|cass[ée]\w*|kharaa?b|wer|wann|warum|wo|wie|quién|cuándo|dónde|cuánt\w+|qui|quand|combien|kitn\w+|kaun\w*|kab|kahaa?n?|kya|passt|schon|ya\s+está|déjà|statt|hier)\b"
    r"|नहीं|नही|मत|नको|नाही|खाली|रद्द|ख़राब|खराब|कौन|कब|कहाँ|कहां|कितन|क्या|कोण|कधी|कुठे|किती|का\?|નથી|નહીં|ખાલી|રદ|ખરાબ|કોણ|ક્યારે|ક્યાં|કેટલ|શું|இல்லை|வேண்டாம்|காலி|ரத்து|யார்|எப்போது|எங்கே|எத்தனை|না(?=[\s.?!।]|$)|নেই|নয়|খালি|বাতিল|(?<![\u0980-\u09ff])কে\s|কখন|কোথায়|কত", re.I)
_MAY_I_HAVE = re.compile(r"मिल\s+सकत|\bmil\s+sakt[aei]\b|\b(?:est-ce\s+que|puis-je|kann\s+ich|können\s+wir|puedo|podr[ií]a)\b", re.I)
_SO_LONG = re.compile(r"\s*,?\s*(?:(?:für|por|durante|pour|pendant)\s+)?(?<!\w)(?P<n>\d|eine|una|une|ek|एक|એક|एका|ஒரு|এক|zwei|dos|deux|do|दो|બે|दोन|இரண்டு|দুই)\s*(?:stunden?|horas?|heures?|ghante?|ghanta|kalaa?k|घंटे|घंटा|घण्टे|तास\w*|તાસ|કલાક|மணி\s?நேர\w*|ঘণ্টা\w*|ঘন্টা\w*)(?![^\W\d_])", re.I)
_TWO = ("zwei", "dos", "deux", "do", "दो", "બે", "दोन", "இரண்டு", "দুই")
_STARTS = re.compile(r"(?:um|ab|a\s+las?|à|dès)\s+(\d{1,2})(?:\s?[:.h]\s?([0-5]\d))?(?:\s*(?:uhr|h|heures?))?(?![\w:])|(?<![\w:.])(\d{1,2})(?:[:.]([0-5]\d))?\s*(?:baje|बजे|वाजता|વાગ્યે|વાગે|மணிக்கு|মণি|টায়|টার\s?সময়)", re.I)
_HOUR_WORD = r"(?:uhr|heures?|horas?|hrs?|h|baje|baj[ey]|vaa?gy?[ea]|बजे|वाजता|वाजल्या|वाजे|વાગ્યા|વાગ્યે|વાગે|மணிக்கு|மணி|টার|টায়|টা)"
_CLOCK_TOLD = rf"(\d{{1,2}})(?:\s?[:.h]\s?([0-5]\d))?(?:\s*{_HOUR_WORD}(?=पासून|पर्यंत|થી|[\W\d_]|$))?"
_UNTIL = r"(?:bis|à|a|al|hasta|jusqu['’]\s?à|se|से|थी|થી|ते|पासून|முதல்|থেকে|to|till|-|–)"
_HALF_WORD = (r"(?:de\s+la\s+(?:mañana|tarde|noche)|por\s+la\s+(?:mañana|tarde|noche)|du\s+(?:matin|soir)|de\s+l['’]après-midi|morgens|vormittags|nachmittags|abends|mittags|subah|savere|dopa?har|shaa?m|raat"
              r"|सुबह|सवेरे|दोपहर|शाम|रात|सकाळी|दुपारी|संध्याकाळी|सायंकाळी|સવારે|સવારના|બપોરે|બપોરના|સાંજે|સાંજના|காலை|மதியம்|பிற்பகல்|மாலை|সকাল|দুপুর|বিকেল|বিকাল|সন্ধ্যা)")
_FROM_TO = re.compile(rf"(?<![\w:.])(?:({_HALF_WORD})\s+)?{_CLOCK_TOLD}\s*(?:({_HALF_WORD})\s*)?{_UNTIL}\s*(?:(?:las?|les)\s+)?(?:({_HALF_WORD})\s+)?{_CLOCK_TOLD}(?:\s*({_HALF_WORD}))?(?![\w:])", re.I)
_SO_MANY = re.compile(
    r"\d{1,4}\s*(?:personen|person|leuten?|studierende\w*|studenten|teilnehmer\w*|gästen?|personas|alumn[oa]s|estudiantes|invitad[oa]s|personnes|étudiant\w*|élèves|invité\w*|people|students?|logo?n?|log|bacch?o\w*|chhaa?tr\w*|jan"
    r"|लोगों|लोग|छात्रों|छात्र|विद्यार्थियों|विद्यार्थ्यांसाठी|विद्यार्थी|बच्चों|जणांसाठी|जणांना|जण|लोकांसाठी|લોકો|વિદ્યાર્થીઓ|વિદ્યાર્થી|જણ|பேருக்கு|பேர்|மாணவர்\w*|நபர்\w*|জনের|জন|ছাত্র\w*)(?![^\W\d_])|(?:somos|sommes|sind|est)\s+(?:unos\s+|environ\s+|etwa\s+)?\d{1,4}", re.I)
_IN_THE = {"morning": r"mañana|matin|morgens|vormittags|subah|savere|सुबह|सवेरे|सकाळी|સવાર|காலை|সকাল", "afternoon": r"tarde|après-midi|nachmittags|mittags|dopa?har|दोपहर|दुपारी|બપોર|மதியம்|பிற்பகல்|দুপুর|বিকেল|বিকাল",
           "evening": r"noche|soir|abends|shaa?m|शाम|संध्याकाळी|सायंकाळी|સાંજ|மாலை|সন্ধ্যা", "night": r"raat|रात"}


def _half_of(word: Optional[str]) -> str:
    return next((half for half, words in _IN_THE.items() if word and re.search(words, word, re.I)), "")


def _days_named(rest: str) -> List[str]:
    """The days of a sentence in one of these languages: "today", "tomorrow", "on Monday"."""
    days = [day for day, words in _DAY_NAMED if words.search(re.sub(r"(?:de|por)\s+la\s+mañana", " ", rest, flags=re.I))]
    if "the day after tomorrow" in days:
        days = [day for day in days if day != "tomorrow"]
    return [*days, *(["today"] if re.search(r"\b(?:heute|hoy|aujourd['’]hui|aaj)\b|आज|આજે|இன்று|আজ", rest, re.I) else [])]


def _day_and_hours(rest: str) -> Optional[str]:
    """ "tomorrow from 13:00 to 15:00". None unless every number of the sentence is understood."""
    days = _days_named(rest)
    span, long = _FROM_TO.search(rest), _SO_LONG.search(rest)
    if not span and long and (at := _STARTS.search(rest)) and at.end() <= long.start():  # "um 10 Uhr für eine Stunde"
        n = int(long["n"]) if long["n"].isdigit() else 2 if long["n"].lower() in _TWO else 1
        hour, minute = at[1] or at[3], at[2] or at[4]
        rest = rest.replace(long[0], " ").replace(at[0], f" {hour}:{minute or '00'} - {(int(hour) + n - 1) % (12 if int(hour) <= 12 else 24) + 1}:{minute or '00'} ")
        span = _FROM_TO.search(rest)
    if not span or len(days) != 1 or re.search(r"\d", rest.replace(span[0], " ")):
        return None
    before, hour, minute, between, half, until, last, after = span.groups()
    first, second = _half_of(before or between), _half_of(half or after)
    anywhere = {h for h, words in _IN_THE.items() if re.search(words, re.sub(r"(?<!la )mañana", " ", rest), re.I)}
    if not first and not second and len(anywhere) == 1:
        first = second = anywhere.pop()
    try:
        _, start = _clock(hour, minute, first or (second if int(hour) <= int(until) else ""))
        _, end = _clock(until, last, second or (first if int(hour) <= int(until) else ""), start)
    except _Unclear:
        return None
    begins, ends = start * 60 + int(minute or 0), end * 60 + int(last or 0)
    if not begins < ends <= begins + 10 * 60 or ends > 24 * 60:
        return None
    return f"{days[0]} from {start:02d}:{int(minute or 0):02d} to {end:02d}:{int(last or 0):02d}"


def hours_of(rest: str) -> Tuple[str, bool]:
    """ "tomorrow from 13:00 to 15:00" or "tomorrow at 10:30", and whether there is a number that was not understood."""
    rest = _SO_MANY.sub(" ", rest)
    if when := _day_and_hours(rest):
        return when, False
    days, at = _days_named(rest), _STARTS.search(rest)
    if at and len(days) == 1 and not re.search(r"\d", rest.replace(at[0], " ")):
        anywhere = {h for h, words in _IN_THE.items() if re.search(words, re.sub(r"(?<!la )mañana", " ", rest), re.I)}
        try:
            _, hour = _clock(at[1] or at[3], at[2] or at[4], anywhere.pop() if len(anywhere) == 1 else "")
        except _Unclear:
            return "", True
        return f"{days[0]} at {hour:02d}:{int(at[2] or at[4] or 0):02d}", False
    return "", bool(re.search(r"\d", rest))


def a_booking(text: str) -> Optional[str]:
    """ "Book W21 tomorrow from 13:00 to 15:00" for a wish in one of these languages, if its room, day and hours are all clear. Every number in it must be understood."""
    said = _with_digits(re.sub(r"\s+", " ", _digits(text or "")).strip())
    language = language_of(text or "")
    codes = list(dict.fromkeys(re.findall(r"(?<![A-Za-z0-9-])(?!(?<=\d )h\d\d)[A-Za-z]{1,6}-?\d{1,4}[A-Za-z]?(?![A-Za-z0-9-])", said)))
    codes = codes or list(dict.fromkeys(re.findall(rf"(?<![A-Za-z0-9-])\d{{1,2}}-\d{{2,3}}(?![A-Za-z0-9-]|\s*{_HOUR_WORD})", said)))  # rooms like 3-17, but not "14-16 Uhr"
    if language == "en" or len(codes) != 1 or not _WISHED.search(said):
        return None
    rest = said.replace(codes[0], " ")
    many = re.search(r"\d+", people[0]) if (people := _SO_MANY.search(rest)) else None
    rest = _SO_MANY.sub(" ", rest)
    not_wished = re.sub(r"\bkya\b|क्या", " ", rest) if _MAY_I_HAVE.search(rest) else rest
    when = None if _NOT_WISHED.search(not_wished) else _day_and_hours(rest)
    return f"Book {codes[0].upper()} {when}{f' for {many[0]} people' if many else ''}" if when else None


_SHORT_DAYS = {"mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday", "fri": "Friday", "sat": "Saturday", "sun": "Sunday"}


def weekdays_in(text: str) -> set[str]:
    """The days of the week that a text names, in English."""
    return {day.removeprefix("on ") for day, words in _DAY_NAMED if day.startswith("on ") and words.search(text)} | {f"{d}day".capitalize() for d in re.findall(r"\b(mon|tues|wednes|thurs|fri|satur|sun)days?\b", text.lower())} | {
        _SHORT_DAYS[d] for d in re.findall(r"\b(mon|tue|wed|thu|fri|sat|sun) \d{1,2}\b", text.lower())}  # "Thu 31 Dec"


def with_right_day(said: str, english: str, language: str) -> str:
    """ "los martes y viernes" for "on Tuesdays and Saturdays": if exactly one day is wrong and exactly one is missing, it is that one."""
    there, wanted = weekdays_in(said), weekdays_in(english)
    wrong, missing = there - wanted, wanted - there
    if len(wrong) != 1 or len(missing) != 1 or language not in _DAYS_IN:
        return said
    pattern = next(words for day, words in _DAY_NAMED if day == f"on {next(iter(wrong))}")
    right = _DAYS_IN[language][[name for name, _, _ in _WORDS_FOR[:7]].index(next(iter(missing)))]

    def put(m: re.Match[str]) -> str:
        many = language == "es" and right[-1] == "o" and re.search(r"\blos\s[^.]{0,30}$", said[:m.start()])
        return right + ("s" if many else "")
    return pattern.sub(put, said)
