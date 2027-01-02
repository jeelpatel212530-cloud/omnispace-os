"""
Questions about rooms in nine languages beside English, put into the English that backend/assistant.py understands, without a language model: how many people fit,
where a room is, whether it is free, what goes on in it, the largest and the smallest one, the rooms of a building, and which are free at a time. Only what is
clear: "" for everything else, and then the model translates. backend/room_words.py puts the answer back into the language.
"""

from __future__ import annotations

import re
from typing import List, Sequence, Tuple

from backend.other_languages import _DAY_NAMED, _FROM_TO, _SO_MANY, _WISHED, _digits, _with_digits, hours_of, language_of

_ROOM = re.compile(r"\b(?:räum\w*|raum\w*|zimmer|hörsaal\w*|hörsäl\w*|saal|säle|salles?|pièces?|amphi\w*|aulas?|salas?|salón|salones|habitaci\w+|rooms?|kamr\w+|hall|class\s?rooms?)\b"
                   r"|कमर|रूम|हॉल|कक्ष|खोली|खोल्या|રૂમ|ઓરડ|હોલ|அறை|ஹால்|ঘর|রুম|কক্ষ|হল(?=\s|$)", re.I)
_LARGEST = re.compile(r"\b(?:größte\w*|meisten\s+(?:plätze|leute|sitz\w*|personen)|plus\s+grande?s?|le\s+plus\s+de\s+(?:places|monde|sièges)|más\s+grandes?|mayor(?:es)?|más\s+(?:plazas|asientos|gente|sillas|personas)|sabse\s+(?:bada|badi|bade|baray|zyada))\b"
                      r"|सबसे\s+(?:बड़|बड|ज़्यादा|ज्यादा|अधिक)|सर्वात\s+(?:मोठ|जास्त)|સૌથી\s+(?:મોટ|વધુ|વધારે)|(?:மிகப்|மிக)\s?பெரிய|அதிக\s+(?:இருக்கை|பேர்|இடம்)|সব\s?(?:চেয়ে|থেকে)\s+(?:বড়|বেশি)", re.I)
_SMALLEST = re.compile(r"\b(?:kleinste\w*|wenigsten\s+(?:plätze|sitz\w*)|plus\s+petite?s?|le\s+moins\s+de\s+places|más\s+pequeñ\w+|menos\s+(?:plazas|asientos)|menor(?:es)?|sabse\s+(?:chh?ot[aie]|kam))\b"
                       r"|सबसे\s+(?:छोट|कम)|सर्वात\s+(?:लहान|छोट|कमी)|સૌથી\s+(?:નાન|ઓછ)|(?:மிகச்|மிக)\s?சிறிய|குறைந்த\s+இருக்கை|সব\s?(?:চেয়ে|থেকে)\s+(?:ছোট|কম)", re.I)
_HOW_MANY = re.compile(r"\b(?:wie\s?viele\w*|combien\s+(?:de|d['’])|cuánt[ao]s|cuant[ao]s|capacidad|capacité|kapazität|kitn[eai]|wie\s+gro(?:ß|ss)|cómo\s+de\s+grande|qué\s+tan\s+grande|quelle\s+taille)(?!\w)"
                       r"|कितन|क्षमता|किती|કેટલ|ક્ષમતા|எத்தனை|எவ்வளவு|কত|ধারণক্ষমতা", re.I)
_SEATS = re.compile(r"\b(?:plätze|sitzplätze|leute|personen|menschen|studierende|stühle|hinein|rein|passen|sitzen|places|personnes|étudiants|sièges|gens|tenir|asseoir|plazas|asientos|personas|sillas|gente|alumnos|caben|sentar\w*|seats?|log|logon|students|baith|kapazität|capacidad|capacité|gro(?:ß|ss)|grande|bad[aie])\b"
                    r"|बड़|बड|मोठ|મોટ|பெரி|বড়|सीट|लोग|छात्र|बैठ|क्षमता|जागा|लोक|विद्यार्थी|बस(?:ू|तात|वू)|બેઠક|લોકો|બેસી|સીટ|વિદ્યાર્થી|ક્ષમતા|இருக்கை|பேர்|அமர|மாணவர்|আসন|লোক|জন|সিট|বস|ধারণক্ষমতা", re.I)
_SOMEBODY = re.compile(r"\b(?:jemand|wer\s+drin|quelqu['’]un|alguien|koi)\b|कोई|कोणी|કોઈ|யாராவது|யாரும்|কেউ", re.I)
_SEEK = re.compile(r"\b(?:such\w*|gibt\s+es|hätten?|cherch\w*|trouver|y\s+a[-\s]t[-\s]il|il\s+y\s+a|busc\w*|hay|encontrar|dhoo?n\w*)\b|ढूँढ|ढूंढ|शोध|શોધ|தேடு|খুঁজ", re.I)
_FIT = re.compile(r"\b(?:pass(?:en|t)|haben\b.*\bplatz|reicht|genug|genügend|groß\s+genug|platz\s+für|sitzen|tiennent|tenir|assez|rentrent|place\s+pour|y\s+a[-\s]t[-\s]il|suffi\w*|caben|cabrían|cabría|suficiente|bastante|sitio\s+para|entran|fit|aa\s+sak\w+|aa\s+jaye\w*|baith\s+sak\w+|baith\s+payenge|bade?\s+hai)\b"
                  r"|आ\s+सक|आ\s+जाए|बैठ\s+(?:सक|पा)|समा|पर्याप्त|काफ़ी|काफी|बसू\s+शक|मावतील|मावू|पुरेश|બેસી\s+શક|સમાઈ|સમાય|આવી\s+શક|પૂરત|அமர\s?முடியுமா|அமரலாமா|போதுமா|பொருந்து|বসতে\s+পার|ধরবে|আঁটবে|যথেষ্ট", re.I)
_WHERE = re.compile(r"\b(?:wo|wohin|welche[mrs]?\s+(?:gebäude|haus|stockwerk|etage)|où|ou\s+se\s+trouve|quel(?:le)?\s+(?:bâtiment|immeuble|étage|maison)|dónde|donde|qué\s+(?:edificio|piso|planta|casa)|kahaa?n?|kidhar|kaun\s?s[ie]\s+(?:building|bhavan|imarat|floor|manzil)|kis\s+(?:building|bhavan|imarat|floor|manzil))\b"
                    r"|कहाँ|कहां|किधर|(?:किस|कौन\s?सी|कौन\s?से)\s+(?:इमारत|बिल्डिंग|भवन|मंज़?िल|ब्लॉक)|कुठे|कोणत्या\s+(?:इमारती|बिल्डिंग|मजल्या)|ક્યાં|(?:કયા|કઈ|ક્યા|કયી)\s+(?:બિલ્ડિંગ|મકાન|ઇમારત|ઈમારત|માળ|બ્લોક)|எங்கே|எங்கு|எந்த\s+(?:கட்டிட|கட்டட|தள|மாடி)|কোথায়|কোন\s+(?:ভবন|বিল্ডিং|বাড়ি|তলা)", re.I)
_WHAT_IS_ON = re.compile(r"\b(?:was\s+(?:läuft|findet|ist\s+(?:gerade\s+|jetzt\s+)?(?:los|in))|welche[rs]?\s+(?:kurs|klasse|vorlesung|unterricht|veranstaltung|seminar)|quel(?:le)?\s+(?:cours|classe|leçon|séance)|qu['’]est-ce\s+qu\w*\s+(?:se\s+passe|il\s+y\s+a)|que\s+se\s+passe|qué\s+(?:clase|curso|hay|pasa|se\s+da|lección)|kaun\s?s[aie]\s+(?:class|lecture|course)|kya\s+(?:chal|ho)\s+rah[aie]|koi\s+(?:class|lecture)|(?:läuft|ist)\s+.{0,20}\b(?:unterricht|ein\s+kurs|eine\s+(?:vorlesung|klasse))|y\s+a[-\s]t[-\s]il\s+(?:un\s+)?cours|hay\s+(?:alguna\s+)?clase)\b"
                         r"|(?:कौन\s?सी|कौन\s?सा|कौन)\s+(?:क्लास|कक्षा|लेक्चर|कोर्स)|क्या\s+(?:चल|हो)\s+रह|कोई\s+(?:क्लास|कक्षा|लेक्चर)|कोणता\s+(?:वर्ग|तास|कोर्स)|काय\s+(?:चालू|सुरू|चालले)|(?:કયો|કયું|કઈ|ક્યો)\s+(?:ક્લાસ|વર્ગ|લેક્ચર|કોર્સ)|શું\s+(?:ચાલ|થઈ)|என்ன\s+(?:வகுப்பு|நடக்க|நடை)|எந்த\s+வகுப்பு|(?:কোন|কী|কি)\s+(?:ক্লাস|হচ্ছে|চলছে)", re.I)
_FREE = re.compile(r"\b(?:freie?[nmrs]?|leer|verfügbar|unbesetzt|libres?|vides?|disponibles?|vací[ao]s?|desocupad[ao]s?|khaa?l[iy]|khaa?lee|free|available)\b|खाली|फ्री|रिकाम|मोकळ|ખાલી|ફ્રી|(?<!நாற்)காலி|খালি|ফাঁকা", re.I)
_BUSY = re.compile(r"\b(?:belegt|besetzt|in\s+benutzung|gebucht|occupée?s?|prises?|réservée?s?|utilisée?s?|ocupad[ao]s?|en\s+uso|reservad[ao]s?|book(?:ed)?(?!\s+(?:kar\w*|kr\w*|ho\s+sak\w*))|busy|bhar[ai])\b|बुक(?!\s*(?:कर|हो\s+सक))|भरा|भरी|व्यस्त|વ્યસ્ત|બુક(?!\s*કર)|ભરેલ|பயன்பாட்டில்|பதிவு\s+செய்யப்பட்ட|বুক(?!\s*কর(?:ো|ুন|তে|ব))|ব্যস্ত|দখল", re.I)
_NOW = re.compile(r"\b(?:jetzt|gerade|momentan|aktuell|im\s+moment|derzeit|maintenant|actuellement|en\s+ce\s+moment|là|ahora|actualmente|en\s+este\s+momento|abhi|is\s+waqt|is\s+samay|filhaal)\b|अभी|इस\s+समय|इस\s+वक़?्त|फिलहाल|आत्ता|आता|सध्या|અત્યારે|હમણાં|હાલ|இப்போது|இப்ப|தற்போது|এখন|এই\s+মুহূর্তে|বর্তমানে", re.I)
_NOT = re.compile(r"\b(?:nicht|kein\w*|ne|pas|no|nahi\w*|mat|nunca|warum|pourquoi|por\s+qué|kyun|kaputt|defekt|cass\w+|en\s+panne|roto|rota|averiad\w+|kharab|schlüssel|clé|llave|chaa?bi|kostet|coûte|cuesta|kitne\s+(?:ka|paise|rupaye|baje)|wann|quand|cuándo|kab|wem|wer|qui|quién|kaun(?!\s?s[aeio]))\b"
                  r"|नहीं|नही|क्यों|ख़राब|खराब|चाबी|कब(?=\s)|कौन(?!\s?(?:सा|सी|से))|नाही|का\s+नाही|केव्हा|कधी|चावी|નથી|કેમ|ખરાબ|ચાવી|ક્યારે|કોણ|ஏன்|பழுது|சாவி|எப்போது|யார்|உடைந்த|கெட்டு|কেন|নষ্ট|ভাঙা|চাবি|কখন|রুপ|रुप|રૂપિય|ரூபா|টাকা", re.I)
_WEEKEND = re.compile(r"\b(?:wochenende\w*|week-?ends?|fin\s+de\s+(?:semana|semaine)|saptaa?h\s?a+nt)\b|सप्ताहांत|वीकेंड|वीकएंड|શનિ-?રવિ|વીકએન્ડ|வார\s?இறுதி|সপ্তাহান্ত|উইকএন্ড", re.I)  # two days: the model translates
_PROJECTOR = re.compile(r"\b(?:beamer|projekt\w*|projecteur|vidéoprojecteur|proyector|projector)\b|प्रोजेक्टर|પ્રોજેક્ટર|ப்ரொஜெக்டர்|புரொஜெக்டர்|প্রজেক্টর", re.I)
_LIST = re.compile(r"\b(?:welche[rnms]?|was\s+für|zeig\w*|quelles?|quels|montre\w*|liste|qué|cuáles|muestra|kaun\s?(?:kaun\s)?s[aeio]|kaunse|dikhao|batao|wo\s+können|où\s+(?:peuvent|pouvons)|dónde\s+(?:pueden|podemos))\b"
                   r"|कौन\s?(?:कौन\s)?(?:सा|से|सी)|दिखाओ|बताओ|कोणत|दाखव|કયા|કયો|ક્યા|બતાવો|எந்த|என்ன|காட்டு|কোন|দেখাও", re.I)


def _code_of(text: str, codes: Sequence[str]) -> Tuple[str, str]:
    """The one room of this institution in a sentence, and the sentence without it. "D24", "D-24" and "d 24" are the same."""
    found = {}
    for code in codes:
        letters = re.escape(code).replace(r"\-", r"[\s-]?")
        letters = re.sub(r"(?<=[A-Za-z])(?=\d)", r"[\\s-]?", letters)
        if m := re.search(rf"(?<![A-Za-z0-9-]){letters}(?![A-Za-z0-9])", text, re.I):
            found[code] = m[0]
    return (next(iter(found.items()))) if len(found) == 1 else ("", "")


def room_question(text: str, codes: Sequence[str], houses: Sequence[str]) -> str:
    """ "Passen 50 Leute in D24?" becomes "Do 50 people fit into D24?"."""
    if language_of(text or "") == "en" or len(text) > 160 or len(re.findall(r"[.!?।]\s+\S", text)) > 0:
        return ""
    text = re.sub(r"(कौन|कोण\w+|કયા|કઈ|எந்த|কোন|kaun)[\s-]+\1", r"\1", text, flags=re.I)  # "कौन-कौन से" asks for a list
    said = _with_digits(re.sub(r"\s+", " ", _digits(text)).strip())
    code, as_said = _code_of(said, codes)
    rest = said.replace(as_said, " ") if code else said
    house = next((h for h in houses if re.search(rf"(?<!\w){re.escape(h)}(?!\w)", said, re.I)), "")
    people = [int(n) for n in re.findall(r"\d+", m[0])][:1] if (m := _SO_MANY.search(rest)) else []
    if _NOT.search(rest) or _WEEKEND.search(rest):
        return ""
    if code:
        return _about_one(code, rest, people)
    if re.search(r"(?<![A-Za-z0-9])(?:[A-Z]{1,3}[\s-]?|[a-z]{1,2}-?)\d{2,4}(?![A-Za-z0-9])", _SO_MANY.sub(" ", _FROM_TO.sub(" ", rest))):  # a room that is not in the list
        return ""
    when, unread = hours_of(rest)
    if _FREE.search(rest) and not unread and not people and bool(_LARGEST.search(rest)) != bool(_SMALLEST.search(rest)) and _ROOM.search(rest) and (when or not any(w.search(rest) for _, w in _DAY_NAMED)):
        return f"Which is the {'largest' if _LARGEST.search(rest) else 'smallest'} room{f' in {house}' if house else ''} that is free {when or 'now'}?"  # "Quelle est la plus grande salle libre ?"
    if not when and not unread and not people and bool(_LARGEST.search(rest)) != bool(_SMALLEST.search(rest)) and _ROOM.search(rest):
        return f"Which is the {'largest' if _LARGEST.search(rest) else 'smallest'} room{f' in {house}' if house else ''}?"
    inside = f" in {house}" if house else ""
    wants = _LIST.search(rest) or _WISHED.search(rest) or _SEEK.search(rest)
    if when and wants and (people or _FREE.search(rest)):
        return f"Which rooms{inside} are free {when}{f' for {people[0]} people' if people else ''}{' with a projector' if _PROJECTOR.search(rest) else ''}?"
    if not when and not unread and _FREE.search(rest) and _LIST.search(rest) and _ROOM.search(rest) and (_NOW.search(rest) or not any(w.search(rest) for _, w in _DAY_NAMED)):
        return f"Which rooms{inside} are free now{f' for {people[0]} people' if people else ''}{' with a projector' if _PROJECTOR.search(rest) else ''}?"
    if people and not when and not unread and _ROOM.search(rest) and wants and not _FREE.search(rest) and not _BUSY.search(rest) and not any(w.search(rest) for _, w in _DAY_NAMED):
        return f"Which rooms{inside} have at least {people[0]} seats?"
    if seats := re.search(r"\b(?:mehr\s+als|plus\s+de|más\s+de|(\d+)\s*(?:से|se|થી|पेक्षा|এর|க்கு)\s*(?:ज़्यादा|ज्यादा|अधिक|zyada|વધુ|વધારે|जास्त|বেশি|மேல்|மேற்பட்ட))\s*(\d+)?", rest, re.I):
        n = seats[1] or seats[2]
        if n and not when and _ROOM.search(rest) and _SEATS.search(rest) and wants and len(re.findall(r"\d+", rest)) == 1:
            return f"Which rooms{inside} have at least {int(n) + 1} seats?"
    if house and not when and not unread and not people and _ROOM.search(rest) and _LIST.search(rest) and not _FREE.search(rest) and not _BUSY.search(rest):
        return f"Which rooms are there in {house}?"
    return ""


def _about_one(code: str, rest: str, people: List[int]) -> str:
    when, unread = hours_of(rest)
    free, busy = bool(_FREE.search(rest)), bool(_BUSY.search(rest))
    if when:
        return f"Is {code} {'free' if free else 'taken'} {when}?" if free != busy and not people else ""
    if unread or re.search(r"\d", _SO_MANY.sub(" ", rest)):
        return ""
    if any(words.search(rest) for _, words in _DAY_NAMED):  # a day without hours
        return ""
    if people:
        return f"Do {people[0]} people fit into {code}?" if _FIT.search(rest) and not free and not busy else ""
    if _HOW_MANY.search(rest) and _SEATS.search(rest) and not free and not busy and not _NOW.search(rest):
        return f"How many people fit into {code}?"
    if _WHAT_IS_ON.search(rest) and not _WHERE.search(rest):
        return f"What is on in {code} now?"
    if _SOMEBODY.search(rest) and _NOW.search(rest) and not free and not busy and not _WHERE.search(rest) and len(rest.split()) <= 8:
        return f"Is {code} in use now?"
    if free != busy and not _WHERE.search(rest) and not _HOW_MANY.search(rest) and len(rest.split()) <= 9:
        return f"Is {code} {'free' if free else 'in use'} now?"
    if _WHERE.search(rest) and not free and not busy and len(rest.split()) <= 9:
        return f"Where is {code}?"
    return ""
