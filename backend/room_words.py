"""
What the rules say about rooms, in nine more languages, without a language model: which rooms are free, whether one is, how big it is and where. A small
model needs a minute for that on a computer without a graphics card, and now and then it writes another number.
"""

from __future__ import annotations

import re
from typing import Dict, List

from backend.other_languages import language_of

_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
_SAID: Dict[str, Dict[str, str]] = {
    "hi": {"labs": " इनकी गिनती नहीं है, क्योंकि इनके बारे में इन्हें चलाने वाले तय करते हैं: {labs}।", "list": "{day} को {start} से {end} तक ये कमरे खाली हैं: {rooms}।", "list now": "अगले एक घंटे के लिए ये कमरे खाली हैं: {rooms}।", "largest": "सबसे बड़ा कमरा {rooms} है।", "smallest": "सबसे छोटा कमरा {rooms} है।",
           "free": "{room} {day} को {start} से {end} तक खाली है।", "taken": "{room} {day} को {start} से {end} तक बुक है: {title}।", "free now": "{room} अभी खाली है।", "free until": "{room} अभी खाली है, {end} बजे तक।", "in use": "{room} में अभी {title} चल रहा है, {end} बजे तक।",
           "facts": "{room} में {seats} सीटें हैं, प्रोजेक्टर {projector}। यह {house} में है, मंज़िल {floor}।", "seats": "{n} सीटें", "with": "है", "without": "नहीं है", "yes": "हाँ, ", "no": "नहीं, ", "more": "और {n} अन्य"},
    "gu": {"labs": " આ ગણાયા નથી, કારણ કે તેમના વિશે તેમને ચલાવનારા નક્કી કરે છે: {labs}.", "list": "{day} ના રોજ {start} થી {end} સુધી આ રૂમ ખાલી છે: {rooms}.", "list now": "આગામી એક કલાક માટે આ રૂમ ખાલી છે: {rooms}.", "largest": "સૌથી મોટો રૂમ {rooms} છે.", "smallest": "સૌથી નાનો રૂમ {rooms} છે.",
           "free": "{room} {day} ના રોજ {start} થી {end} સુધી ખાલી છે.", "taken": "{room} {day} ના રોજ {start} થી {end} સુધી બુક છે: {title}.", "free now": "{room} અત્યારે ખાલી છે.", "free until": "{room} અત્યારે ખાલી છે, {end} વાગ્યા સુધી.", "in use": "{room} માં અત્યારે {title} ચાલે છે, {end} વાગ્યા સુધી.",
           "facts": "{room} માં {seats} બેઠકો છે, પ્રોજેક્ટર {projector}. તે {house} મકાનમાં છે, માળ {floor}.", "seats": "{n} બેઠકો", "with": "છે", "without": "નથી", "yes": "હા, ", "no": "ના, ", "more": "અને બીજા {n}"},
    "mr": {"labs": " या मोजल्या नाहीत, कारण त्यांच्याबद्दल त्या चालवणारे ठरवतात: {labs}.", "list": "{day} रोजी {start} ते {end} या वेळेत या खोल्या रिकाम्या आहेत: {rooms}.", "list now": "पुढील एक तासासाठी या खोल्या रिकाम्या आहेत: {rooms}.", "largest": "सर्वात मोठी खोली {rooms} आहे.", "smallest": "सर्वात लहान खोली {rooms} आहे.",
           "free": "{room} {day} रोजी {start} ते {end} या वेळेत रिकामी आहे.", "taken": "{room} {day} रोजी {start} ते {end} या वेळेत बुक आहे: {title}.", "free now": "{room} आता रिकामी आहे.", "free until": "{room} आता रिकामी आहे, {end} वाजेपर्यंत.", "in use": "{room} मध्ये आता {title} सुरू आहे, {end} वाजेपर्यंत.",
           "facts": "{room} मध्ये {seats} जागा आहेत, प्रोजेक्टर {projector}. ती {house} इमारतीत आहे, मजला {floor}.", "seats": "{n} जागा", "with": "आहे", "without": "नाही", "yes": "हो, ", "no": "नाही, ", "more": "आणि आणखी {n}"},
    "ta": {"labs": " இவை கணக்கிடப்படவில்லை, ஏனெனில் அவற்றை நடத்துபவர்களே முடிவு செய்கிறார்கள்: {labs}.", "list": "{day} அன்று {start} முதல் {end} வரை இந்த அறைகள் காலியாக உள்ளன: {rooms}.", "list now": "அடுத்த ஒரு மணி நேரத்திற்கு இந்த அறைகள் காலியாக உள்ளன: {rooms}.", "largest": "மிகப் பெரிய அறை {rooms}.", "smallest": "மிகச் சிறிய அறை {rooms}.",
           "free": "{room} அறை {day} அன்று {start} முதல் {end} வரை காலியாக உள்ளது.", "taken": "{room} அறை {day} அன்று {start} முதல் {end} வரை பதிவு செய்யப்பட்டுள்ளது: {title}.", "free now": "{room} அறை இப்போது காலியாக உள்ளது.", "free until": "{room} அறை இப்போது காலியாக உள்ளது, {end} மணி வரை.",
           "in use": "{room} அறையில் இப்போது {title} நடக்கிறது, {end} மணி வரை.", "facts": "{room} அறையில் {seats} இருக்கைகள் உள்ளன, புரொஜெக்டர் {projector}. இது {house} கட்டிடத்தில் உள்ளது, தளம் {floor}.", "seats": "{n} இருக்கைகள்", "with": "உள்ளது", "without": "இல்லை", "yes": "ஆம், ", "no": "இல்லை, ", "more": "மேலும் {n}"},
    "bn": {"labs": " এগুলি গোনা হয়নি, কারণ যাঁরা চালান তাঁরাই সিদ্ধান্ত নেন: {labs}।", "list": "{day} তারিখে {start} থেকে {end} পর্যন্ত এই ঘরগুলি খালি আছে: {rooms}।", "list now": "আগামী এক ঘণ্টার জন্য এই ঘরগুলি খালি আছে: {rooms}।", "largest": "সবচেয়ে বড় ঘর {rooms}।", "smallest": "সবচেয়ে ছোট ঘর {rooms}।",
           "free": "{room} ঘর {day} তারিখে {start} থেকে {end} পর্যন্ত খালি আছে।", "taken": "{room} ঘর {day} তারিখে {start} থেকে {end} পর্যন্ত বুক করা আছে: {title}।", "free now": "{room} ঘর এখন খালি আছে।", "free until": "{room} ঘর এখন খালি আছে, {end} পর্যন্ত।", "in use": "{room} ঘরে এখন {title} চলছে, {end} পর্যন্ত।",
           "facts": "{room} ঘরে {seats}টি আসন আছে, প্রজেক্টর {projector}। এটি {house} ভবনে আছে, তলা {floor}।", "seats": "{n} আসন", "with": "আছে", "without": "নেই", "yes": "হ্যাঁ, ", "no": "না, ", "more": "এবং আরও {n}"},
    "es": {"labs": " No se cuentan, porque deciden sus responsables: {labs}.", "list": "Estas aulas están libres el {day} de {start} a {end}: {rooms}.", "list now": "Estas aulas están libres durante la próxima hora: {rooms}.", "largest": "El aula más grande es {rooms}.", "smallest": "El aula más pequeña es {rooms}.",
           "free": "{room} está libre el {day} de {start} a {end}.", "taken": "{room} está ocupada el {day} de {start} a {end}: {title}.", "free now": "{room} está libre ahora.", "free until": "{room} está libre ahora, hasta las {end}.", "in use": "{room} está ocupada ahora: {title}, hasta las {end}.",
           "facts": "{room} tiene {seats} plazas, {projector}. Está en {house}, planta {floor}.", "seats": "{n} plazas", "with": "con proyector", "without": "sin proyector", "yes": "Sí, ", "no": "No, ", "more": "y {n} más"},
    "fr": {"labs": " Non comptées, car leurs responsables en décident : {labs}.", "list": "Ces salles sont libres le {day} de {start} à {end} : {rooms}.", "list now": "Ces salles sont libres pendant la prochaine heure : {rooms}.", "largest": "La plus grande salle est {rooms}.", "smallest": "La plus petite salle est {rooms}.",
           "free": "{room} est libre le {day} de {start} à {end}.", "taken": "{room} est occupée le {day} de {start} à {end} : {title}.", "free now": "{room} est libre maintenant.", "free until": "{room} est libre maintenant, jusqu'à {end}.", "in use": "{room} est occupée maintenant : {title}, jusqu'à {end}.",
           "facts": "{room} a {seats} places, {projector}. Elle se trouve dans {house}, étage {floor}.", "seats": "{n} places", "with": "avec un projecteur", "without": "sans projecteur", "yes": "Oui, ", "no": "Non, ", "more": "et {n} autres"},
    "de": {"labs": " Nicht mitgezählt, weil ihre Betreuer darüber entscheiden: {labs}.", "list": "Diese Räume sind am {day} von {start} bis {end} Uhr frei: {rooms}.", "list now": "Diese Räume sind in der nächsten Stunde frei: {rooms}.", "largest": "Der größte Raum ist {rooms}.", "smallest": "Der kleinste Raum ist {rooms}.",
           "free": "{room} ist am {day} von {start} bis {end} Uhr frei.", "taken": "{room} ist am {day} von {start} bis {end} Uhr belegt: {title}.", "free now": "{room} ist jetzt frei.", "free until": "{room} ist jetzt frei, bis {end} Uhr.", "in use": "{room} ist jetzt belegt: {title}, bis {end} Uhr.",
           "facts": "{room} hat {seats} Plätze, {projector}. Der Raum ist in {house}, Etage {floor}.", "seats": "{n} Plätze", "with": "mit Beamer", "without": "ohne Beamer", "yes": "Ja, ", "no": "Nein, ", "more": "und {n} weitere"},
    "hinglish": {"labs": " Inhe nahi gina, kyunki inke baare mein inhe chalane wale tay karte hain: {labs}.", "list": "{day} ko {start} se {end} tak ye rooms khaali hain: {rooms}.", "list now": "Agle ek ghante ke liye ye rooms khaali hain: {rooms}.", "largest": "Sabse bada room {rooms} hai.", "smallest": "Sabse chhota room {rooms} hai.",
                 "free": "{room} {day} ko {start} se {end} tak khaali hai.", "taken": "{room} {day} ko {start} se {end} tak booked hai: {title}.", "free now": "{room} abhi khaali hai.", "free until": "{room} abhi khaali hai, {end} baje tak.", "in use": "{room} mein abhi {title} chal raha hai, {end} baje tak.",
                 "facts": "{room} mein {seats} seats hain, projector {projector}. Ye {house} mein hai, floor {floor}.", "seats": "{n} seats", "with": "hai", "without": "nahi hai", "yes": "Haan, ", "no": "Nahi, ", "more": "aur {n} aur"},
}
_SPAN = r"\w{3} (?P<d>\d{1,2}) (?P<m>\w{3}), (?P<start>\d\d:\d\d) to (?P<end>\d\d:\d\d)"
_NOTES = r"(?: (?:Any size, because you did not say for how many people|I looked at one hour(?:, because you gave no end)?|I read [\w:]+ as [\d:]+|I took the \w+ as [\d:]+ to [\d:]+|Nobody has checked in yet)\.)*"
_LABS = r"(?: Not counted, because the people who run (?:it|them) decide about (?:it|them): (?P<labs>[^.]+)\.)?"  # labs that nobody may take just because they are empty
_ROOM = r"(?P<sure>Yes, |No, )?(?P<room>[\w-]+)"
_FORMS = (
    ("list", re.compile(rf"\d+ rooms?(?: with at least \d+ seats)?(?: in [^:.]+?)? (?:is|are) free {_SPAN}: (?P<rooms>.+?)\.{_NOTES}{_LABS}{_NOTES}")),
    ("list now", re.compile(rf"\d+ rooms?(?: with at least \d+ seats)?(?: in [^:.]+?)? (?:is|are) free for the next hour: (?P<rooms>.+?)\.{_NOTES}{_LABS}{_NOTES}")),
    ("largest", re.compile(r"The largest rooms? (?:is|are:?) (?P<rooms>[\w-]+ \(\d+ seats\)).*")), ("smallest", re.compile(r"The smallest rooms? (?:is|are:?) (?P<rooms>[\w-]+ \(\d+ seats\)).*")),
    ("free", re.compile(rf"{_ROOM} is free {_SPAN}\.{_NOTES}")), ("taken", re.compile(rf"{_ROOM} is taken {_SPAN}: (?P<title>[^,;]+?) in [\w-]+, [^;]*?\.{_NOTES}")),
    ("free now", re.compile(rf"{_ROOM} is free now; nothing is booked in the next 24 hours\.")), ("free until", re.compile(rf"{_ROOM} is free now until (?P<end>\d\d:\d\d)(?:, then [^.]+)?\.")),
    ("in use", re.compile(rf"{_ROOM} is (?:in use|booked) now: (?P<title>[^.;]+?) until (?P<end>\d\d:\d\d)\.{_NOTES}")),
    ("facts", re.compile(r"(?P<room>[\w-]+) is an? [\w /-]+ for (?P<seats>\d+) people, (?P<projector>with|without) a projector, in (?P<house>[^.,]+), Floor (?P<floor>-?\w+)\.")),
)


def _listed(rooms: str, words: Dict[str, str]) -> str:
    found: List[str] = [f"{code} ({words['seats'].format(n=n)})" for code, n in re.findall(r"([\w-]+) \((\d+) seats", rooms)]
    more = re.search(r"\band (\d+) more\b", rooms)
    return ", ".join(found) + (f" {words['more'].format(n=more[1])}" if more else "")


def _codes(labs: str, words: Dict[str, str]) -> str:
    """ "L1 and L2", "L1, L2, L3 and 4 more"."""
    more = re.search(r"\s+and (\d+) more$", labs)
    return ", ".join(re.split(r", | and ", labs[: more.start()] if more else labs)) + (f" {words['more'].format(n=more[1])}" if more else "")


def room_in_words(answer: str, question: str) -> str:
    """One of the sentences of backend/assistant.py about rooms, in the language of the question. "" if it says anything else, or more."""
    words = _SAID.get(language_of(question))
    for name, form in _FORMS if words else ():
        found = form.fullmatch(answer.strip())
        if not found:
            continue
        assert words is not None
        given = {k: v or "" for k, v in found.groupdict().items()}
        if "rooms" in given:
            given["rooms"] = _listed(given["rooms"], words)
        if "m" in given:
            if given["m"] not in _MONTHS:
                return ""
            month = _MONTHS.index(given["m"]) + 1
            given["day"] = f"{given['d']}.{month}." if words is _SAID["de"] else f"{given['d']}/{month}"
        labs = _codes(given.pop("labs", ""), words)
        if "projector" in given:
            given["projector"] = words[given["projector"]]
        return words.get({"Yes, ": "yes", "No, ": "no"}.get(given.get("sure", ""), ""), "") + words[name].format(**given) + (words["labs"].format(labs=labs) if labs else "")
    return ""
