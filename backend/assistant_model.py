"""
Open questions, answered by the language model on the institution's own server (backend/local_llm.py). A service outside is never
asked this way: what the tools say can hold names of classes and teachers.

The model decides which of the tools below to ask, and puts what they say into words. It has no tool that changes
anything: at most it proposes an instruction, which the person sees and presses, and which then goes the same way as if
they had typed it. Its answer is thrown away when it holds a number that no tool gave, or claims that something was done.
What a document says is never proved by the question: "is the fine 50?" does not make 50 a number that the document gave. It gets one
more try when a number is wrong or when it did not look at a document that fits.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from itertools import combinations
from time import monotonic
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Sequence, Tuple

from backend.campus_words import meant, not_there, written
from backend.knowledge import Passage, words
from backend.local_llm import LocalModelError
from backend.other_languages import NAMES, language_of, say, surely_foreign, weekdays_in, with_its_day, with_its_half, with_its_place, with_right_day, with_what_is_lost, words_for
from backend.prompts import CAMPUS, HINDI_WORDS, SAY_IN, TRANSLATE
from backend.one_more_rule import how_many_groups
from backend.over_time import by_time
from backend.second_look import is_worth_it, says_the_same, showed_its_day, showed_its_sum, taken_from, to_work_out
from backend.price_list import from_the_list, limits_of_things, waited_long_enough
from backend.put_together import IS_IT_THEN, in_the_time_before, put_together, right_end, within_the_hours
from backend.steps import follows, steps_corrected, until_then
from backend.quantities import _PRICE, attempts, can_be_worked_out, compared, counted, dates_compared, days_ahead, days_between, days_compared, digits, full_marks, how_long, in_digits, last_of_them, lengths, made_of, next_ones, one_more, part_needed, quantities, saved, sums_corrected, sums_that_are_right, the_rest, times_compared, usual_day, without_it, worked_out, years_on
from backend.what_is_left import in_these_months, notice_until, on_which_date, what_is_left
from backend.worked_times import at_the_end, up_and_down, worked_times

if TYPE_CHECKING:
    from backend.ai_models import AiModel

ROUNDS, TOOL_TEXT = 4, 2_400


def _tool(name: str, what: str, **fields: str) -> Dict[str, Any]:
    needed = [f for f, text in fields.items() if not text.startswith("Optional")]
    return {"type": "function", "function": {"name": name, "description": what, "parameters": {
        "type": "object", "properties": {f: {"type": "string", "description": text} for f, text in fields.items()}, "required": needed}}}


TOOLS = [
    _tool("search_documents", "Search the institution's own documents: rules, handbooks, opening hours, deadlines, contacts of offices.", query="What to look for: a few words in English, as such a document would put it"),
    _tool("find_free_rooms", "Which rooms are free at a time.", day="today, tomorrow, a weekday or a date like 14 January", start="Start, like 15:00", end="End, like 16:00",
          people="Optional: how many people", building="Optional: name of a building", with_projector="Optional: yes if a projector is needed"),
    _tool("ask_campus", "Live facts about rooms, classes, bookings of this person, holidays, repairs and directions. Ask one short question in English that names the room or the day, "
          "like 'What is on in A101 tomorrow?', 'When is A101 free?', 'Where is A101?', 'Which room has the most seats?', 'Which room has the fewest seats?', 'What is on tomorrow at 10?', 'What are my bookings?', 'When is the next holiday?'", question="The question"),
    _tool("coming_problems", "What will go wrong in the coming week, and what the operations agent proposes: closed rooms, two classes in one room, too few seats, equipment due for service."),
    _tool("propose_instruction", "When the person wants something booked, cancelled, released or reported: propose the instruction. It is NOT carried out; the person has to press it.",
          instruction="Like 'Book A101 tomorrow 3 to 4 pm for Physics' or 'Report a broken projector in A101'"),
]
NO_TOOL_YET = "You answered without a tool. Call the tool that fits this question now: {question}"
NOT_GIVEN = "Your answer holds a number or a day that no tool gave: {numbers}. Say your answer once more, in whole sentences and with the numbers of the tools only."
IN_STEPS = " For a time or a date write every step with its result, like '9:30 + 40 minutes = 10:10, 10:10 + 15 minutes = 10:25' or '11 January + 7 weeks = 1 March', and then say what it comes to."
SHOW_THE_SUM = " If you add or multiply, write both numbers too, like '3 days at 7 are 21'."
OTHER_LANGUAGE = "Answer once more, in the language of the question: {question}"
CODES = "Write the codes of rooms exactly as they are, in Latin letters: {codes}. Say it once more in the language of the question."
STILL_IN_TIME = "You said no. But this was worked out and is right: {times} Say your answer once more, and start with yes if that answers the question."
NOT_THERE = "The tools never used the word: {words}. Read again what they said. If it means the same thing in other words, say your answer once more. If it is about something else, say that you do not know."
UNHEARD = "No tool said anything about: {words}. If what the tools said still answers the question, say your answer once more. If it is about another thing, say that you do not know."
_EVERYDAY = frozenset("both served serve possible arrive arriving leave leaving stay staying reach place much does already keep half year month week hour minute late early there where which about would could should today tomorrow yesterday please somebody someone anybody anything something still after before during until while their these those myself friend friends tell know think happens happen possible allowed wear whole every other again first extra right college campus university people person students student minutes hours weeks months years rupees price costs charge cheap expensive money payment owing three four seven eight eleven twelve twenty left remain remains remaining deducted altogether together total begin begins beginning start starts ends finish finished happen take takes taken need needs want wants pass passed fail failed bring bought order ordered return keep many sign signed join joined come comes coming visit used using work works working cost paid owe missed evening morning afternoon night whole single".split())
FREE = "No tool said that this is free of charge. If a tool gives a price for exactly this, say it. If not, say that you do not know the price."
_COSTS_NOTHING = re.compile(r"\b(?:costs?\s+nothing|free\s+of\s+charge|for\s+free|coûte(?:nt)?\s+rien|gratuite?s?|kostenlos\w*|kosten?t?\s+nichts|gratis|cuestan?\s+nada|muft)\b|मुफ़्त|मुफ्त|निःशुल्क|મફત|मोफत|இலவச|বিনামূল্য", re.I)
_SAID_TO_BE_FREE = re.compile(r"\b(?:free|included?|includes|nothing|no\s+(?:costs?|charges?|fees?)|gratis|kostenlos|gratuit\w*)\b", re.I)
_IS_IT_FREE = re.compile(r"\b(?:[Ii]s|[Aa]re|[Ww]ill)\b.*\b[A-Z]{1,4}[ -]?\d{1,4}[A-Za-z]?\b.*\b(?:free|available|empty|booked|taken|occupied|in\s+use)\b")
READ_AGAIN = "Read this sentence again: {sentence} If it answers the question, say your answer once more with it, in the language of the question. If it does not, repeat your answer."
CLOSE, SURELY_CLOSE = 0.55, 0.7  # how close a sentence has to be to count; where nothing is known the closest one has 0.68 at most (tests/closest_exam.py)
CONTRADICTS = "Your answer begins with yes, and then says that it is not allowed or not possible. Say it once more in the same language, and begin with the word that is right."
_FORBIDS = re.compile(r"\b(?:(?:is|are|may|can|must)\s+not|cannot|can't|mustn't|never|nobody|no\s+one|forbidden|prohibited|not\s+allowed|(?:is|are)\s+[a-z]+\s+in\s+the\s+[a-z]+\s+only)\b(?!\s+(?:have|need)\b)", re.I)
FORBIDS = 'A document says: "{sentence}" Is it allowed after that? Say your answer once more, and begin with yes only if this sentence allows it.'
FITS = 'A document says: "{sentence}" Does your answer fit that? Say it once more, and begin with yes only if it does.'
_YES_AND_NO = re.compile(
    r"^\W*(?:yes\b.*\b(?:not\s+(?:allowed|possible|permitted)|cannot|can't|must\s+not|forbidden|not\s+(?:with|in)\s+an?|(?:is|are)\s+not\s+(?:to|for|at)\s+the|however,?\s[^.]*\b(?:only|no|not))\b|yes\b[^.]*\b(?:do(?:es)?\s+not|don't|doesn't)\s+(?:need|have)\s+to\b|ja\b.*\b(?:nicht\s+(?:erlaubt|möglich|gestattet)|darfst?\s+(?:\w+\s+){0,2}nicht|dürfen\s+(?:\w+\s+){0,2}nicht|verboten)\b"
    r"|s[íi]\b.*\b(?:no\s+(?:está|se)\s+permit\w+|no\s+(?:se\s+)?puedes?\b(?![^.]*\bsi\b)|prohibid\w+|(?:y|pero)\s+no\s+se\s+\w+)\b|oui\b.*(?:pas\s+(?:permis|autorisé|possible)|interdit|ne\s+p(?:eut|ouvez|eux)\s+pas)"
    r"|(?:जी,?\s?)?(?:हाँ|हां).*(?:अनुमति\s+नहीं|नहीं\s+अनुमत|नहीं\s+(?:\S+\s+){0,3}सकत|मना\s+है|वर्जित)|હા\b.*(?:મંજૂરી\s+નથી|મનાઈ|શકતા\s+નથી)|haa?n\b[^.?!]*\bnah?[iy]n?\b|(?:हो|होय)\b.*(?:परवानगी\s+नाही|शकत\s+नाही|मनाई))", re.I | re.S)
OVER = "This was worked out and is right: {sizes} So your yes cannot be right. Say your answer once more in the same language, and give the limit."
_MAY_I = re.compile(r"\b(?:is\s+there\s+an?(?:other)?\s+(?:second|third|fourth|fifth)?\s*(?:try|attempt|chance)|may|can|could|will\s+(?:you|they|i|we|it|my|this|that)|am\s+i|are\s+we|is\s+(?:it|that)|do\s+(?:i|we)\s+(?:still|get)|allowed|possible|let\s+(?:me|us)|still)\b(?!\s+(?:already\s+)?(?:late|overdue|over)\b|[^?]*\btoo\s+(?:late|early|much|many|long|big)\b)", re.I)  # "Am I late?" - "Yes, by 2 days" is right
_MUST_I = re.compile(r"(?:may|can|must|should|do|does|am|are|is)\s+(?:i|we|my|it\s+(?:allowed|permitted|all\s+right|ok|okay|possible|forbidden))\b(?!\s+(?:have\s+(?:a|an|any)|booked|teach|use\s+(?:it|this)))", re.I)
_YES = r"\W*(?:yes|ja|s[íi]|oui|haan?|हाँ|हां|જી\s+હા|હા|होय|हो|ஆம்|ஆமாம்|হ্যাঁ)(?![\w\u0900-\u0dff])"
_NO_FOR = {r"^(?:जी,?\s?)?(?:हाँ|हां)(?=[\s,])": "नहीं", r"^હા(?=[\s,])": "ના", r"^(?:हो|होय)(?=[\s,])": "नाही", r"^(?:ji\s+)?haa?n(?=[\s,])": "Nahi", r"^s[íi](?=[\s,])": "No", r"^oui(?=[\s,])": "Non", r"^ja(?=[\s,])": "Nein"}  # "हां, ... नहीं अनुमत है"
_ASKS_BACK = re.compile(r"\b(?:depends\s+on\s+what\s+you|need\s+to\s+know\s+(?:what|which)|(?:let\s+me\s+know|tell\s+me|please\s+(?:specify|clarify))\s*(?:what|which|whether)?\s+(?:you(?:'re|\s+are)\s+(?:asking|referring)|you\s+mean|specific|service|item))\b", re.I)
ONLY_ASKED = "That is the question again. Answer it with what the tools said, in the same language."
CHOOSE = "The tools named rooms that are free. Choose one of them for this person and say in one sentence why, for example because its seats fit the number of people best."
_NOT_KNOWN = re.compile(r"\b(?:do not|don't|cannot|can't) (?:know|say|tell|choose|recommend)\b", re.I)
_NOTHING = re.compile(r"\b(?:do not|don't|cannot|can't|does not|doesn't) (?:know|say|tell|have(?!\s+to\b)|find|see|mention)\b|\bno (?:information|details|mention)\b|\bnot (?:known|mentioned|listed|given|stated)\b|\bno\b[^.;]{1,40}\b(?:is|are) (?:mentioned|listed|stated)\b", re.I)
_NOTHING_ON = re.compile(r"\b(?:no|not\s+any)\s+(?:\w+\s+){0,2}(?:events?|bookings?|classes|lessons|schedule)\b|\bnothing\s+(?:is|has\s+been)?\s*(?:booked|scheduled|planned|on)\b", re.I)
_ROOM_ASKED = re.compile(r"\b(?:rooms?|halls?|labs?|classrooms?|book(?:ed|ings?)?|free|class(?:es)?|timetable|lessons?|lectures?)\b", re.I)
_FREE_ROOM = re.compile(r"\b([A-Z][A-Z0-9-]*\d) \(\d+ seats")


_NOTHING_ABROAD = re.compile(r"\b(?:ne\s+\w+\s+pas|n['’]\w+\s+pas|aucune?|nicht|keine?[nrs]?|no\s+(?:s[eé]|hay|se|lo|tengo)|ning[uú]n\w*|nahi|nahin)\b|नहीं|नाही|નથી|નહીં|இல்லை|தெரியவில்லை|নেই|জানি\s+না", re.I)


def says_nothing(answer: str) -> bool:
    """Whether an answer only says that nothing is known about it."""
    return bool(_NOTHING.search(re.split(r"(?<=[.!?])\s", answer.strip())[0]))


def _script(text: str) -> str:
    """The script that most letters of this text are written in: LATIN, DEVANAGARI ..."""
    names = Counter(unicodedata.name(c, "").split(" ")[0] for c in text if c.isalpha())
    return names.most_common(1)[0][0] if names else ""


_ENGLISH = re.compile(r"\b(?:the|is|are|what|which|how|who|when|where|does|can|for|with|my|and|of|you|your|it|we|there|this|that|has|have|from|to|costs?|days?|rooms?|free|rupees)\b", re.I)


_ENGLISH_TOO = re.compile(r"\b(?:may\s+(?:i|we)|i|we|us|our|should|would|could|keep|take|bring|use|get|buy|find|need|want|please|tell|still|any|without|before|after|here|there)\b", re.I)  # "May I keep a goldfish in Oar House?"
_ENGLISH_ONLY = re.compile(r"\b(?:the|is|are|what|which|how|who|when|where|does|can|cannot|with|my|and|of|you|your|it|we|there|this|that|has|have|from|to|not|costs|days|rooms|open|until|between)\b", re.I)


def _other_language(question: str, answer: str) -> bool:
    """Whether the answer is surely not in the language of the question: in another script, or in English although nothing in the question is."""
    if not _script(answer):  # only numbers
        return False
    if _script(question) != _script(answer):
        return True
    return len(question.split()) >= 5 and not _ENGLISH.search(question) and not _ENGLISH_TOO.search(question) and len([w for w in _ENGLISH.findall(answer) if w.lower() not in ("rupee", "rupees")]) >= 2  # "900 Rupees" is German too


_ABROAD = re.compile(
    r"\b(?:welche[rsnm]?|wie|viele?|wo|wann|wer|ist|sind|der|das|dem|und|für|eine?[nmrs]?|nicht|bitte|kann|ich|wir|gibt|uhr|morgen|wurde|geöffnet"
    r"|que|qué|cuánt[oa]s?|cuál|cuándo|quién|dónde|está|hay|para|los|las|del|una|puedo|mañana|el|aula|aire"
    r"|quel(?:le)?s?|combien|où|est|sont|les|des|dans|pour|puis|je|nous|demain|qui|quand|du|le|la|à|ne|pas|salle|coûte|ferme|marche"
    r"|qual|quais|quant[oi]s?|onde|quando|para|dove|quanti|sono|della|hoeveel|welk[e]?|waar|het|een|hai|ka|ki|ke|ko|kitn[aei]|kaun(?:s[aei])?|kya|kab|mein|nahi|liye)\b|[¿¡]", re.I)


def not_english(question: str) -> bool:
    """Whether a question is surely in another language: written in other letters, or with small words that English does not have."""
    script = _script(question)
    if script and script != "LATIN":
        return True
    theirs, ours = len(_ABROAD.findall(question)), len(_ENGLISH.findall(question))
    return theirs > ours and (theirs >= 2 or not question.isascii()) or surely_foreign(question)


def still_english(answer: str, question: str = "") -> bool:
    """English, or half of it: "No, you cannot planchar en tu habitación."."""
    if language_of(question) in ("es", "fr", "de") and len({w.lower() for w in _ENGLISH_ONLY.findall(answer)}) >= 2:
        return True
    return language_of(answer) == "en" and bool(_ENGLISH.search(answer))


@dataclass
class ModelAnswer:
    text: str
    tools: List[Dict[str, Any]] = field(default_factory=list)
    sources: List[str] = field(default_factory=list)
    suggestion: str = ""


_NUMBER_WORDS = ("two|both", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")


def numbers_in(text: str) -> set[str]:
    """Numbers as they are meant: '09:00' and '9:00' are the same, and so are '1,200', '1.200', '1200' and '૧,૨૦૦'."""
    text = "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c for c in text)
    return {re.sub(r"^0+(?=\d)", "", n) for n in re.findall(r"\d+", re.sub(r"(?<=\d)[,.\xa0\u202f](?=\d{3}\b)", "", text))}


_PAYS_FOR_SEVERAL = re.compile(r"\b(?:how\s+much|what)\b.*\b(?:pay|cost|costs|price|total)\b.*\b(?:with\s+(?:an?|the|two|three|\d+)|and|plus|including|if\s+i\s+(?:also\s+)?(?:need|want|take|bring|have|hire|rent|add)|together|altogether|in\s+total)\b"
                                r"|\b(?:and|plus|also|as\s+well)\b.*\b(?:how\s+much|what)\b.*\b(?:pay|costs?|owe)\b", re.I | re.S)  # "I lost my card and my key. What does that cost me?"
_TWO_PRICES = re.compile(r"\b(?:how\s+much|what)\b[^?]*\band\s+(?:how\s+much|what)\b", re.I)  # "How much is a helmet, and how much is a hammer?": nobody wants them added up
_ALSO_ASKS = re.compile(r"^\W*(?:when|where|who|which|until\s+when|from\s+when|how\s+(?:long|many|often)|on\s+which)\b.*\band\b|\band\s+(?:when|where|who|how\s+(?:long|many|often)|until|from\s+when|on\s+which|which|may|can|is|are|do|does)\b", re.I)  # "What does a room cost and when can we check in?"
_ON_TOP = re.compile(r"\bon\s+top\s+of\b|\bin\s+addition\s+to\b|\b(?:plus|besides)\s+the\s+(?:regular|usual|normal|standard)\b", re.I)
ON_TOP = "You named only what comes on top. Say for this person also the price that it comes on top of, and the sum of both with the calculation, like: 40 + 15 = 55 rupees."
_SURELY_SO = re.compile(r"\b(?:grams|metres|litres) (?:are \d+ times|of \d+)|\bin \d+ parts are\b|\bpercent (?:off|less)\b")  # lines that leave no doubt what was counted, also when the model stays with a sum of its own
WORKED_OUT = "This was worked out from the documents and is right: {sums} Your answer has another result. Say your answer once more with this result, in one or two whole sentences."
TO_THE_END = "You named the parts. The person wants to know what it comes to for them. They asked: {question} Put together what counts in their case, show the calculation like 40 + 15 = 55, and end with the one result. Only if the question does not need that, say your answer once more."
TOGETHER = "You named several prices. Say the sum of those that this person has to pay for what they asked, with the calculation, like: 40 + 15 = 55 rupees. Leave out prices that they did not ask about."
_THOUSANDS = re.compile(r"(?<=\b\d) (?=\d{3}\s?(?:roupies?|rupias?|rupien|rupees?|₹|euros?|€))|(?<=\b\d\d) (?=\d{3}\s?(?:roupies?|rupias?|rupien|rupees?|₹|euros?|€))|(?<=\b\d\d\d) (?=\d{3}\s?(?:roupies?|rupias?|rupien|rupees?|₹|euros?|€))", re.I)  # "1 900 roupies" is one number


def _given(texts: List[str]) -> set[str]:
    """The numbers an answer may use: those that were there, and 3 for 15:00."""
    text = " ".join(texts)
    return numbers_in(text) | {str(int(hour) - 12) for hour in re.findall(r"\b(1[3-9]|2[0-3]):\d\d", text)}


_AROUND_THE_CLOCK = re.compile(r"\b(?:at\s+any\s+(?:hour|time)|day\s+and\s+night|(?:a)?round\s+the\s+clock|24\s+hours|all\s+day\s+and\s+(?:all\s+)?night|always\s+open)\b", re.I)
_HOUR_I_NAMED = re.compile(r"\b(\d{1,2})(?::\d\d)?\s*(?:at\s+night|in\s+the\s+(?:night|morning|afternoon|evening)|a\.?m\b|p\.?m\b|o'?clock)", re.I)
_CODE = re.compile(r"\b[A-Z]{1,4}-?\d{1,4}[A-Z]?\b")


def to_translate(question: str) -> List[Dict[str, Any]]:
    """What the model gets to put a question into English."""
    language = language_of(question)
    known = meant(question, language)
    return [{"role": "system", "content": TRANSLATE.text + (HINDI_WORDS if language == "hinglish" else "") + (f"\nIn the next text: {known}." if known else "")}, {"role": "user", "content": question}]


def in_simple_english(model: AiModel, question: str) -> Optional[str]:
    """What somebody said in another language, as the English that the rules read. None if a number or the code of a room got lost or came in."""
    messages, give_up_at, first = to_translate(question), monotonic() + model.seconds / 2, None
    for _ in range(2):
        try:
            message = model.chat(messages, None, give_up_at, short=True)
        except LocalModelError:
            return first
        said = _right_english(question, message["content"] or "")
        if said:
            other = not_there(question, said, language_of(question))
            if first or not other:
                return said if not other or first is None else first
            first = said
            messages = [*messages, message["raw"], {"role": "user", "content": f"{other}. Translate it once more into English with that: {question}"}]
            continue
        messages = [*messages, message["raw"], {"role": "user", "content": "That is not the English sentence. Translate it once more into English, word for word: " + question}]
    return first


def _right_english(question: str, said: str) -> Optional[str]:
    said = with_what_is_lost(question, with_its_place(question, with_its_half(question, with_its_day(question, re.sub(r"\s+", " ", said).strip().strip("\"'“”").strip()))))
    was, now = numbers_in(question), numbers_in(said)
    if not said or len(said) > 2 * len(question) + 60 or said.rstrip(".!") in TRANSLATE.text.split("\n")[0] or re.search(r"\b(?:kitn[aei]|kaun[ -]?s[aei]|hai|hain)\b", said) or not_english(said) or not said.isascii() and _script(said) != "LATIN" or set(_CODE.findall(question)) != set(_CODE.findall(said)):
        return None
    if weekdays_in(said) - weekdays_in(question):  # "Quel jour faut-il rendre l'instrument ?" became "Return the instrument on Saturday"
        return None
    small = {str(n) for n in range(25)}  # "two" may become 2, and "3 baje" 15:00
    return said if was <= _given([said]) | {str(int(n) - 12) for n in now if 12 < int(n) < 24} and now <= _given([question]) | small else None


_DONE_ABROAD = re.compile(r"\b(?:gebucht|reserviert|storniert|gemeldet|réservée?s?|annulée?s?|signalée?s?|reservad[oa]s?|cancelad[oa]s?|book\s+kar\s+d\w+|cancel\s+kar\s+d\w+)\b"
                          r"|(?:बुक|रद्द|आरक्षित)\s+(?:कर\s*द|केल)|(?:બુક|રદ)\s+કર(?:ી|્ય)|பதிவு\s+செய்(?:து|த)|ரத்து\s+செய்|বুক\s+কর(?:া হয়|ে)|বাতিল\s+কর(?:া হয়|ে)", re.I)


def in_their_language(model: AiModel, answer: str, question: str) -> Optional[str]:
    """An English answer in the language of the question. None if a number or a code got lost or came in, or if it is still English."""
    language = language_of(question)
    if _NOTHING.search(re.split(r"(?<=[.!?])\s", answer.strip())[0]) and not numbers_in(answer):  # that nothing is known always gets the same words: translated, it once said the opposite
        return say("unknown", question)
    help_it = ", ".join(filter(None, (words_for(answer, language), *written(answer, language))))
    messages = [{"role": "system", "content": SAY_IN.text.format(language=NAMES[language]) + (f" Use these words: {help_it}." if help_it else "")}, {"role": "user", "content": answer}]
    was, codes = numbers_in(answer), set(_CODE.findall(answer))
    give_up_at = monotonic() + model.seconds
    for _ in range(2):
        try:
            message = model.chat(messages, None, give_up_at, short=True)
        except LocalModelError:
            return None
        said = with_right_day(_without_a_loop((message["content"] or "").strip()), answer, language)
        for code in codes - set(_CODE.findall(said)):  # "बी204" is B204
            said = re.sub(rf"(?<![\w\u0900-\u0dff])[^\W\d_A-Za-z][\w\u0900-\u0dff]{{0,5}}?[ -]?{re.sub(r'[^0-9]', '', code)}(?!\d)", code, said, count=1) if code[-1].isdigit() else said
        now = numbers_in(said)
        lost = sorted((was - _given([said]) - {str(int(n) - 12) for n in now if 12 < int(n) < 24} - {"0"}) | (codes - set(_CODE.findall(said))))
        came = sorted(now - _given([answer]) - {str(int(n) + 12) for n in was if n.isdigit() and int(n) < 12} - {"0"}) + sorted(weekdays_in(said) - weekdays_in(answer))  # "On clear Fridays" must not become a Saturday
        came += [] if _HALF_AFTER.search(answer) else sorted(_other_half(said, answer))  # and 10:40 not "at night"
        lost = [] if codes and lost == [str(len(codes))] else lost  # "दो कमरे: B204, B210" for "2 rooms"
        own_words = said if (_script(question) or "LATIN") == "LATIN" else re.sub(r"[A-Za-z][\w.]*", lambda m, there=answer: "" if m[0].rstrip(".") in there else m[0], said)  # names stay as they are  # type: ignore[misc]
        wrong_language = language not in ("en", "hinglish") and (_script(own_words) != _script(question) or _other_language(question + " " * 5, own_words) or language_of(said) == "en" and len(said.split()) > 4)
        claims = _DONE_ABROAD.search(said) and not re.search(r"\b(?:book|reserv|cancel|report)", answer, re.I)  # "Ich habe es gebucht" was not in the answer
        wrong_language = wrong_language or language == "hinglish" and _script(own_words) not in ("", "LATIN") and len(messages) < 3  # who writes in Latin letters gets them, if the model can
        if said and not claims and len(said) < 4 * len(answer) + 80 and not lost and not came and not wrong_language:
            return said
        messages += [message["raw"], {"role": "user", "content": f"Once more, in {NAMES[language]}." + (f" These are missing: {', '.join(lost)}." if lost else "") + (f" These are not in the text: {', '.join(came)}." if came else "")}]
    return None


_LOOP = re.compile(r"(.{10,90}?)\1{2,}", re.S)  # a small model that says the same words again and again
_TODAY = re.compile(r"\b(?:today|tonight|now|heute|jetzt|aujourd\W?hui|hoy|ahora|aaj|abhi)\b|आज|अभी|आत्ता|આજ|અત્યારે|இன்று|আজ|এখন", re.I)
_BY_WEIGHT = re.compile(r"\b(?:an?|one|per|each|every)\s+(kilo(?:gram)?|kg|litre|liter|metre|meter)\b", re.I)
_HALF = re.compile(r"\bhalf\b|\bhalb\w*|\bhälfte\b|\bmitad\b|\bmoitié\b|आध|અડધ|अर्ध|निम्म|பாதி|অর্ধেক|\baadh[aei]\b", re.I)
_TOGETHER = re.compile(r"\b(?:together|both|in\s+all|altogether|total|sum|combined|zusammen|insgesamt|gesamt\w*|beide\w*|ensemble|au\s+total|en\s+tout|les\s+deux|juntos?|juntas?|en\s+total|ambos|ambas|kul|dono|milakar)\b|कुल|दोनों|मिलाकर|एकूण|दोन्ही|કુલ|બંને|மொத்த|இரண்டும்|মোট|দুটো", re.I)
_APART = re.compile(r"\b(?:less|more|cheaper|dearer|expensive|differences?|differ|longer|shorter|bigger|smaller|larger|save|saves|weniger|mehr|billiger|günstiger|teurer|unterschied|moins|plus|différence|menos|más|barato|caro|diferencia|sasta|mehnga|zyada|kam)\b|कम|ज़्यादा|ज्यादा|सस्ता|महंगा|अंतर|स्वस्त|जास्त|ઓછ|વધુ|વધારે|સસ્ત|મોંઘ|குறைவ|அதிக|কম|বেশি", re.I)
# "What is left to pay?", "How much do I get back?", "7,400 minus 500": a difference as well
_LEFT = re.compile(r"\b(?:left|remaining|remains|remainder|balance|rest|refund(?:ed)?|(?:get|gets|given|paid)\s+back|minus|after\s+deducting|übrig|restbetrag|zurück|reste|rembours\w*|queda|resto|devuelv\w*|devolución|baki|bacha|wapas)\b|बाकी|शेष|वापस|उर्वरित|परत|બાકી|પાછ|மீதி|திரும்ப|বাকি|ফেরত", re.I)
_ABOUT_ME = re.compile(r"\b(?:i|i'm|i've|we|my|our|me|us|ago)\b", re.I)
_AND = re.compile(r"\b(?:and|plus|und|et|y|aur)\b|और|आणि|અને|மற்றும்|এবং|আর", re.I)
_PARTS = {"third": 3, "quarter": 4, "fifth": 5, "tenth": 10}
_HOURS_AND_MINUTES = re.compile(r"\b(\d{1,2})\s*(?:hours?|h)\s+(?:and\s+)?(\d{1,2})\s*min", re.I)
_CLOCK_TIME = re.compile(r"(?<![\d:.])([01]?\d|2[0-4])[:.]([0-5]\d)(?!\d|[:.]\d|%)")


def _in_other_units(text: str, sources: str) -> set[str]:
    """'10 rupees' when the only 10 is in 10:00, or '30 days' when the document says 30 minutes."""
    there: Dict[str, set[str]] = {}
    for n, unit in quantities(sources):
        there.setdefault(n, set()).add(unit)
    on_a_clock = numbers_in(" ".join(m[0] for m in _CLOCK_TIME.finditer(sources))) - set(there)
    wrong = set()
    for n, unit in quantities(text):
        if n in on_a_clock and unit in ("rupee", "small money", "other money", "percent"):
            wrong.add(f"{n} ({unit})")
        elif unit and n in there and "" not in there[n] and unit not in there[n] and not {unit, *there[n]} <= {"hour", "clock"}:
            wrong.add(f"{n} ({unit})")
    return wrong


def _other_times(text: str, sources: str, question: str = "") -> set[str]:
    """A time put together from two others: 07:55 from 07:40 and 08:55."""
    known = {(int(h) % 12, m) for h, m in _CLOCK_TIME.findall(sources)}
    said = {(int(h) % 12, m) for h, m in _CLOCK_TIME.findall(text)}
    asked = {(int(h) % 12, m) for h, m in _CLOCK_TIME.findall(question)}  # "It is booked from 10:00": "Be there by 10:15" needs not say the 10:00 again
    for hour, minute in known & said | asked:  # "12:40 and 25 minutes, so at 13:05": both stand in the sources, and the first of them in the answer too
        for h, m in _HOURS_AND_MINUTES.findall(in_digits(sources)):  # "it starts at 18:30 and lasts 2 hours and 10 minutes"
            moved = (hour * 60 + int(minute) + 60 * int(h) + int(m)) % 720
            known = known | {(moved // 60, f"{moved % 60:02d}")}
        for n, unit in quantities(sources):
            if unit in ("minute", "hour") and n.isdigit() and 0 < int(n) * (60 if unit == "hour" else 1) < 600:
                for way in (1, -1):
                    moved = (hour * 60 + int(minute) + way * int(n) * (60 if unit == "hour" else 1)) % 720
                    known = known | {(moved // 60, f"{moved % 60:02d}")}
    return {f"{h}:{m}" for h, m in _CLOCK_TIME.findall(text) if ":" in text and (int(h) % 12, m) not in known and (m != "00" or known) and not re.search(rf"\b0?{int(h) % 12 or 12}\s*(?:am|pm)\b|\b{int(h)}\s*(?:uhr|h|baje)\b", sources, re.I)}


_LATE = r"(?:रात|शाम|दोपहर|संध्याकाळी|सायंकाळी|दुपारी|रात्री|રાત્રે|રાતે|સાંજે|બપોરે|இரவு|மாலை|মাঝরাত|রাত|সন্ধ্যা|বিকেল|raat|shaam|sham|dopahar|abends|nachts)"
_EARLY = r"(?:सुबह|सवेरे|सकाळी|સવારે|காலை|সকাল|subah|morgens|vormittags)"
_HALF_BEFORE = re.compile(rf"(?:(?P<late>{_LATE})|(?P<early>{_EARLY}))\s*(?:को|के|में|ko|ke|um)?\s*(?P<h>\d{{1,2}}):(?P<m>[0-5]\d)(?!\d)", re.I)
_HALF_AFTER = re.compile(r"(?<![\d:])(?P<h>\d{1,2}):(?P<m>[0-5]\d)\s*(?:uhr\s*)?(?:(?P<late>p\.?m\b|at\s+night|in\s+the\s+(?:evening|afternoon)|abends|nachts|de\s+la\s+(?:tarde|noche)|du\s+soir|de\s+l['’]après-midi)|(?P<early>a\.?m\b|in\s+the\s+morning|morgens|de\s+la\s+mañana|du\s+matin))", re.I)


def _other_half(text: str, sources: str) -> set[str]:
    """ "रात 09:00", nine at night, when the document says 09:00 in the way that knows 21:00 as well."""
    there = {(int(h), m) for h, m in re.findall(r"(?<![\d:])([01]\d|2[0-3]):([0-5]\d)(?![\d:])", sources)}
    wrong = set()
    for said in (*_HALF_BEFORE.finditer(text), *_HALF_AFTER.finditer(text)):
        hour, minute = int(said["h"]), said["m"]
        if hour > 12:
            continue
        meant, other = (hour % 12 + 12, hour % 12) if said["late"] else (hour % 12, hour % 12 + 12)
        if (meant, minute) not in there and (other, minute) in there:
            wrong.add(f"{said[0].strip()} (it is {other:02d}:{minute})")
    return wrong


def _asks_whether(question: str) -> bool:
    """May I, can I, is it open then: a limit that is passed makes the answer no."""
    return bool(_MAY_I.search(question) or IS_IT_THEN.search(question))


def ask_model(
    model: AiModel, name: str, now: str, question: str, before: List[Dict[str, str]],
    look_up: Callable[[str], str], documents: Callable[[str], List[Passage]], proposal: Callable[[str], str], claims_a_change: Callable[[str], Any],
    problems: Callable[[], str] = lambda: "Nothing is known.", parts: Sequence[str] = (), one_part: str = "", names: Sequence[str] = (), in_english: str = "",
    closest: Callable[[str, List[Passage]], List[Tuple[float, str]]] = lambda question, passages: [], translated: bool = False,
) -> Optional[ModelAnswer]:
    """
    `translated`: the question is English that a model made out of another language, so a word that no document has may be a word it did not know.
    `look_up` answers a question from the data, with the rights of this person. `proposal` gives the instruction back if this
    person could really give it, or raises ValueError with the reason. `in_english` is the same question in English, because most documents are. `one_part` answers one of several questions already. None: the model was no help, and the caller answers as if it was not there.
    """
    give_up_at = monotonic() + model.seconds
    known = [now, name, *(m["content"] for m in before if m["role"] == "assistant")]
    asked = [question, *(m["content"] for m in before if m["role"] == "user")]
    sources: Dict[str, str] = {}
    limits: List[str] = []  # what the program compared for the model
    lines: List[str] = []  # all that the program worked out or compared
    sums: List[str] = []  # and what it worked out
    left: List[str] = []  # what is missing, left or earned
    results: List[str] = []  # the price that comes out of that
    in_time: List[str] = []  # a time after midnight that is not too late
    moments: List[str] = []  # the time or the day on which something is over
    reckons_well = bool(getattr(model, "reckons_well", False))
    thought_about: List[str] = []  # the answer after thinking, when there is one
    agreed: set[str] = set()  # numbers that no tool gave, that the model stays with, and that can be worked out from those that were given
    told: List[str] = []  # what the campus data said
    near: List[Tuple[float, str]] = []  # the sentences whose meaning is closest to the question
    done = ModelAnswer("")
    # "and for other people?" says nothing without the question before it
    goes_on = len(asked) > 1 and (re.match(r"(?:and|or|what\s+about|how\s+about|also|then)\b", in_english or question, re.I) or len(words(in_english or question)) <= 2)
    look_for = f"{asked[-1]} {question}" if goes_on else question
    messages: List[Dict[str, Any]] = [{"role": "system", "content": CAMPUS.text.format(name=name, now=now)}, *before, {"role": "user", "content": question}]

    def use(tool: str, given: Dict[str, Any]) -> str:
        said = {k: re.sub(r"\s+", " ", str(v)).strip()[:300] for k, v in given.items() if v not in (None, "")}
        if tool == "search_documents":
            found = documents(said.get("query") or question)
            if in_english:  # looked for in both languages: a small word like "cello" in Bengali letters is hard to find for one of them
                there_already = {(p.source, p.text) for p in found}
                found = sorted([*found, *(p for p in documents(in_english) if (p.source, p.text) not in there_already)], key=lambda p: -max(p.close, 0.5 * p.covers))[:4]
            for p in found:
                sources[p.source] = p.text
            if found:  # a sentence that is close to the English of the question counts as much as one that is close to the question itself
                both: Dict[str, float] = {}
                for close, sentence in [*closest(question, found), *(closest(in_english, found) if in_english else [])]:
                    both[sentence] = max(close, both.get(sentence, 0.0))
                near[:] = sorted(((close, sentence) for sentence, close in both.items()), key=lambda n: -n[0])[:2]
            sentences = [*(s for _, s in near), *(s for p in found for s in re.split(r"(?<=[.!?])\s+", p.text))]
            passages = [f"{re.sub(r'[.][a-z]{2,4}$', '', p.source)}. {p.text}" for p in found]
            own = by_time(in_english or question, passages, lambda q: put_together(q, passages) or worked_out(q, sentences) or from_the_list(q, sentences))
            year = int(re.findall(r"20\d\d", now)[0])
            left[:] = what_is_left(in_english or question, year, passages)
            results[:] = [n for size in (own or left)[-1:] for n in re.findall(r"(\d+(?:\.\d+)?) rupees[^\d]*$", size)]
            by_the_clock = worked_times(in_english or question, now, sentences) or in_the_time_before(in_english or question, passages) or within_the_hours(in_english or question, passages) or at_the_end(in_english or question, [p.text for p in found]) or up_and_down(in_english or question, passages)
            sizes = [*how_many_groups(in_english or question, passages), *by_the_clock, *left, *in_these_months(in_english or question, passages), *([] if left else waited_long_enough(in_english or question, sentences) or one_more(in_english or question, sentences) or [*compared(question, sentences), *counted(question, sentences)] or limits_of_things(in_english or question, sentences)), *attempts(in_english or question, sentences), *the_rest(in_english or question, sentences), *without_it(in_english or question, sentences), *part_needed(in_english or question, sentences), *([] if by_the_clock else times_compared(question, sentences)), *([] if own and "for one" in own[0] else saved(question, sentences)), *own, *days_ahead(in_english or question, now.split(",")[0], sentences), *how_long(in_english or question, sentences), *([] if by_the_clock else years_on(in_english or question, sentences)), *next_ones(in_english or question, now, sentences), *dates_compared(in_english or question, sentences), *last_of_them(in_english or question, now, sentences), *full_marks(in_english or question, [*sentences, *(p.text for p in found)]), *usual_day(in_english or question, [*(s for _, s in near), *(s for s in sentences if _shares(in_english or question, s))]), *(days_compared(in_english or question, [*(s for _, s in near), *(s for s in sentences if _shares(in_english or question, s))]) if _asks_whether(in_english or question) else [])]
            lines[:] = sizes
            sums[:] = [size for size in sizes if re.search(r"\d rupees", size)]
            limits[:] = [size for size in sizes if re.search(r"over the limit|not (?:old )?enough|too (?:late|early)|not possible then", size)] if sizes and not any("within the limit" in size for size in sizes) else []
            limits[:] = [size for size in limits if not _has_an_exception(size, sentences)]
            in_time[:] = [size for size in sizes if "still between" in size]
            moments[:] = [size for size in [*at_the_end(in_english or question, [p.text for p in found]), *on_which_date(in_english or question, year, passages), *notice_until(in_english or question, year, passages)] if size in sizes]
            first = "Closest to the question: " + " ".join(s for _, s in near) + "\n" if near else ""
            first += "Compared: " + " ".join(sizes) + "\n" if sizes else ""
            days = words_for(" ".join(s for _, s in near) or " ".join(p.text for p in found), language_of(question), only_days=True) if not_english(question) else ""
            first += f"Days: {days}\n" if days else ""
            known = written(" ".join(s for _, s in near), language_of(question)) if near else []
            first += f"Words: {', '.join(known)}\n" if known else ""
            there = ", ".join(n[:60] for n in names[:25])
            return (first + "\n" if first else "") + "\n\n".join(f"[{p.source}]\n{p.text}" for p in found) or "Nothing was found with these words." + (f" The documents are called: {there}. If one of them could hold it, search once more with its words." if there else "")
        if tool == "find_free_rooms":
            which = re.search(r"\bwhich\s+(?:of\s+the\s+)?([a-z]{3,}?)s?\b", in_english or question, re.I)  # "Which hut is large enough for 16?", when the huts are in a document
            if which and not _A_PLACE_TO_BOOK.match(which[1]) and not said.get("building") and any(re.search(rf"\b{re.escape(which[1])}s?\b", p.text, re.I) for p in documents(in_english or question)):
                return use("search_documents", {"query": question})
            people, building = re.search(r"\d+", said.get("people", "")), said.get("building", "")
            asked = f"Which rooms are free {said.get('day', 'today')} {said.get('start', '')}{' to ' + said['end'] if said.get('end') else ''}"
            asked += f" for {people.group()} people" if people else ""
            asked += f" in {building}" if building and building.lower() not in ("any", "none") else ""
            return look_up(asked + (" with projector" if said.get("with_projector", "").lower() in ("yes", "true") else "") + "?")
        if tool == "ask_campus":
            told.append(look_up(said.get("question") or question))
            return told[-1]
        if tool == "coming_problems":
            return problems()
        if tool == "propose_instruction":
            try:
                done.suggestion = proposal(said.get("instruction", ""))
            except ValueError as exc:
                return f"This cannot be proposed: {exc}"
            return f"Shown to the person as a button, not carried out: {done.suggestion}"
        return "There is no such tool."

    def ready(tool: str, given: Dict[str, str], result: str) -> None:
        """The model has this from the start, as if it had asked for it, and may still look further."""
        known.append(result)
        done.tools.append({"tool": f"model:{tool}", "args": {k: v[:200] for k, v in given.items()}, "rbac_status": "ALLOWED"})
        call = f"ready-{len(done.tools)}"
        messages.extend([
            {"role": "assistant", "content": "", "tool_calls": [{"id": call, "type": "function", "function": {"name": tool, "arguments": json.dumps(given)}}]},
            {"role": "tool", "tool_call_id": call, "content": result}])

    if one_part:
        told.append(one_part[:TOOL_TEXT])
        ready("ask_campus", {"question": question}, one_part[:TOOL_TEXT])
    for part in dict.fromkeys([look_for, question, *parts, *([in_english] if in_english else [])]):
        at_hand = documents(part)
        # Clearly about the question, by its words or by its meaning. For "may I" and "do I have to" less is enough: a small model that has to look for itself
        # first says what is usual elsewhere ("There are no restrictions on pens"), and then holds on to it. For other questions that leads astray: "Is there
        # anything that would hold all 85 of us?" is about rooms, whatever some document says about 85.
        enough = (0.3, 0.5) if _MUST_I.match((in_english or part).strip()) and not one_part and not re.search(r"\d|\b(?:rooms?|halls?|seats?)\b", in_english or part, re.I) else (0.5, 0.58)
        if at_hand and (at_hand[0].covers >= enough[0] or max(p.close for p in at_hand) >= enough[1]):
            ready("search_documents", {"query": part}, use("search_documents", {"query": part})[:TOOL_TEXT])
            break

    def asked_for() -> set[str]:
        """The numbers of the question, also those written as a word: "for three papers"."""
        text = " ".join(asked).lower()
        return numbers_in(text) | numbers_in(in_digits(text)) | ({"2"} if re.search(r"\bboth\b", text) else set()) | {str(n) for n, word in enumerate(_NUMBER_WORDS, 2) if re.search(rf"\b(?:{word})\b", text)}

    def not_given(text: str) -> set[str]:
        if thought_about:  # it has worked it out with the documents before it, and its numbers are results
            return set()
        if re.search(r"\bhalf\b", " ".join(sources.values()), re.I):
            text = re.sub(r"(?<![\d.,])0[.,]5\b", "half", text)
        if _AROUND_THE_CLOCK.search(" ".join(sources.values())):  # "emergencies at any hour"
            text = re.sub(r"\b24\s*/\s*7\b|\b24\s+hours(?:\s+a\s+day)?\b", "always", text)
        said, given = numbers_in(text), _given(known if sources else [*known, *asked])
        # "5 days at 2 rupees are 10 rupees": one from the tools, one from the question, and both are there for everybody to check
        looked_up, sources_said = given & said, " ".join(known)
        for ours in asked_for() & numbers_in(in_digits(text)):  # "for three papers" too
            results = {str(int(ours) * int(theirs)) for theirs in looked_up if int(theirs) > 1}
            if re.search(r"%|per ?cent|prozent|por ciento|pour cent|प्रतिशत|ટકા", text, re.I):  # 40 percent of 50,000
                shares = [int(ours) * int(theirs) // 100 for theirs in looked_up if int(theirs) <= 100 and int(ours) * int(theirs) % 100 == 0]
                results |= {str(n) for share in shares for n in (share, int(ours) - share, int(ours) + share)}  # 15 percent of 400 are kept, so 340 are left
            if results & said and int(ours) > 1:
                given = given | {ours} | results
        looked_up = looked_up | {n for n in given & said if len(n) < 9} - asked_for()  # "4,800 and 3 nights at 45 are 4,935"
        if _TOGETHER.search(text):  # "135 rupees for the sleeping bag, 4,935 in total": the price of the trip is not said again
            given = given | {str(int(worked) + int(n)) for worked in re.findall(r"(\d+) rupees\.", " ".join(sums)) if worked in said for n, unit in quantities(" ".join(sources.values())) if unit == "rupee" and n.isdigit()}
        # "from 18:05 to 20:35, which is 2 hours and 30 minutes"
        for _, _, minutes in lengths([sources_said]):
            length = re.search(rf"\b{minutes // 60} ?(?:hours?|h)\b\D{{0,12}}\b{minutes % 60} ?min|\b{minutes} ?min|\b{minutes / 60:g} ?(?:hours?|h)\b", text, re.I) if minutes >= 60 else re.search(rf"\b{minutes} ?min", text, re.I)
            given = given | (numbers_in(length[0]) if length else set())
        # "two sandwiches and one juice": 2 times 55 and 35
        if sources and _AND.search(question):
            counts, prices = [int(n) for n in asked_for() | {"1"} if int(n) < 100], sorted({int(n) for n, unit in quantities(" ".join(sources.values())) if unit == "rupee" and n.isdigit()})
            given = given | {str(one * a + two * b) for a, b in combinations(prices[:12], 2) for one in counts for two in counts}
        calendar = {n for n, word in (("12", "month"), ("7", "week"), ("24", "hour")) if re.search(rf"\b{word}(?:s|ly)?\b", f"{in_english or question} {text}", re.I)} if looked_up else set()
        given = given | sums_that_are_right(text, given | asked_for() | calendar if looked_up else given)  # "6,000 + 2,500 + 2,500 = 11,000"
        if sources:
            in_words = numbers_in(in_digits(" ".join(sources.values())))  # "two halves of 30 minutes"
            given = given | in_words
            given = given | made_of(text, given, question) | ({"6"} if re.search(r"\bhalb|\bhalf\b|\bmedio\b|demi|\bsix\b", f"{question} {in_english}", re.I) else set())
        for _, _, n in days_between([sources_said]):  # "from 8 to 13 February", which are 6 days
            given = given | {m for m in re.findall(rf"\b({n}) days\b|\b({n - 1}) nights\b", text) for m in m if m}
        if looked_up and _ABOUT_ME.search(question):  # "I have 20 pages": "20 pages are too many", "20 is outside of that"
            mine = re.findall(r"\b(\d+)\s+([a-z]{3,})", in_digits(question).lower())
            given = given | {n for n, noun in mine if re.search(rf"\b{n}\s+{noun}\b|\b{n}\s+(?:is|are|would\s+be)\s+(?:outside|above|over|below|under|more|less|too)\b", text, re.I)}
        # "You have 5 devices, and 4 are allowed": what the person has is no claim about the campus
        if looked_up:
            given = given | {n for n in asked_for() & said if re.search(rf"\b(?:you(?:'ve|'re| have| are)|your|all)\s+{n}\b(?!\s*(?:rupees|percent|%|days|hours))", text, re.I)}
        # "Nobody may enter later than 30 minutes after the start, and it began 40 minutes ago": what the person told about themselves, with the same unit
        told = {(n, unit) for n, unit in quantities(question) if unit} if looked_up and _ABOUT_ME.search(question) else set()
        if looked_up and _ABOUT_ME.search(question):  # "My average is 8.2"
            given = given | {n for n in numbers_in(" ".join(re.findall(r"\d+[.,]\d{1,2}(?!\d)", question))) if re.search(rf"\d+[.,]{n}\b|\b{n}[.,]\d", text)}
        shares: set[str] = set()
        there = {int(n) for n in numbers_in(in_digits(text)) & (looked_up | asked_for()) if len(n) < 7 and int(n) > 1}
        if sources and not re.search(r"\d\s*(?:/|÷)\s*0", text):  # "50 minutes for three tasks are 16.7 each": both numbers are in the answer, for everybody to check
            shares = set().union(*(numbers_in(f"{round(one / other, places):g}") for one in there for other in there if other < one and other < 60 for places in (0, 1, 2)))
            given = given | shares
        if sources and re.search(r"\b(?:there\s+and\s+back|both\s+ways|round\s+trip|each\s+way|return\s+trip)\b", f"{question} {in_english} {text}", re.I):
            given = given | {str(2 * n) for n in there}
        if looked_up or sources:  # "It's 2 at night": "You can come at 2 a.m."
            given = given | {h for h in _HOUR_I_NAMED.findall(text) if h in _HOUR_I_NAMED.findall(f"{question} {in_english}")}
        percents = [int(n) for n, unit in quantities(text) if unit == "percent" and n in looked_up and 0 < int(n) < 100]
        if percents:  # "58 rupees, and students get 10 percent off, which makes 52.20"
            for whole, unit in quantities(text):
                if unit == "rupee" and whole in looked_up:
                    given = given.union(*(numbers_in(f"{worth:g}") | numbers_in(f"{worth:.2f}") for share in percents for worth in (int(whole) * share / 100, int(whole) * (100 - share) / 100)))
        for part, of_all in _PARTS.items():  # "groups of 20 and more get a fifth off": 72 of 90
            if re.search(rf"\b(?:one|an?)[ -]{part}\b", sources_said, re.I):
                given = given.union(*(numbers_in(f"{worth:g}") for whole, unit in quantities(text) if unit == "rupee" and whole in looked_up and whole.isdigit() for worth in (int(whole) / of_all, int(whole) * (of_all - 1) / of_all)))
        if told:
            given = given | {n for n, unit in quantities(text) if (n, unit) in told}
        # "900 and 350 rupees, so 550 less", or "1250 together": both parts from the tools, and only what was asked for
        talk = " ".join([question, text])
        together, apart = bool(_TOGETHER.search(question)) or bool(_TOGETHER.search(text)) and not _APART.search(talk), bool(_APART.search(talk))
        parts_of_it = [int(n) for n in looked_up | shares & said if len(n) < 9]  # "1,400 for 20 lunches are 70 each, and one costs 80: 10 less"
        if _HALF.search(sources_said) and _HALF.search(text):  # "from the day before costs half": 32.5 of 65
            given = given | {n for whole in parts_of_it for n in numbers_in(f"{whole / 2:g}")}
        if together:
            given = given | {str(one + other) for one, other in combinations(parts_of_it, 2)} | {str(sum(three)) for three in combinations(parts_of_it[:8], 3)}
        elif _LEFT.search(talk):
            money = [int(n) for n, unit in quantities(" ".join(sources.values())) if unit == "rupee" and n in said]  # both have to be in the answer, for everybody to check
            given = given | {str(abs(one - other)) for one, other in combinations(sorted(set(money)), 2)}
        elif apart:
            given = given | {str(abs(one - other)) for one, other in combinations(parts_of_it, 2)}
        other_times = {t for t in _other_times(text, " ".join([*known[1:], *asked]), " ".join(asked)) if t not in now}
        given = given | {str(int(n)) for h, m in _CLOCK_TIME.findall(text) if ":" in text and f"{h}:{m}" not in other_times for n in (h, m)}
        other_units = _in_other_units(text, sources_said) - {f"{n} ({unit})" for n, unit in told} - {f"{n} ({unit})" for n, unit in quantities(text) if apart and shares & said and n in {str(abs(one - other)) for one, other in combinations(parts_of_it, 2)}}
        # "Two teas cost 14 rupees, 7 each": a number of the question times a price that the answer names too, although the 14 stands in the document as a time
        prices = {int(n) for n, unit in quantities(" ".join(sources.values())) if unit == "rupee" and n in said and n.isdigit()}
        products = {many * each for many in {int(n) for n in re.findall(r"(?<![\d:])\d{1,2}(?![\d:])", in_digits(in_english or question))} if 1 < many <= 50 for each in prices}
        given, other_units = given | {str(n) for n in products}, other_units - {f"{n} (rupee)" for n in products}
        # "The semester begins on 1 January 2027", said on that day: it took the date from the clock, and no source speaks of it
        if (today := re.search(r"\b(\d{1,2}) \w+ (20\d\d)\b", now)) and {today[1], today[2]} <= said and today[2] not in numbers_in(" ".join([*sources.values(), *known[2:], question])) and not _TODAY.search(f"{text} {question}"):
            given = given - {today[2]}
        bare = lambda c: re.sub(r"[\s-]", "", c).upper()  # noqa: E731
        rooms_there = bare(" ".join([*known, *asked, question]))  # S103 is no sum of S101 and two rooms
        given = given - {re.sub(r"\D", "", c) for c in _CODE.findall(text) if bare(c) not in rooms_there}
        found = ((said - given) | other_units | other_times | other_days(text) | _other_half(text, sources_said)) - agreed
        used = [t for t in sources.values() if _used(text, t)] if reckons_well and found and not any("(" in m for m in found) else []
        if used and follows(found, text, " ".join([*used, *asked, in_english or ""])):
            return set()  # four parts of 35 minutes are 140: no document says so, and it is right
        return found

    def other_days(text: str) -> set[str]:
        """A day of the week that nothing speaks of: Sunday, where the document says Friday."""
        days = weekdays_in(" ".join(known[2:]))
        if re.search(r"\bon\s+weekdays\b", " ".join(known[2:]), re.I):  # and so "not on Saturdays and Sundays" is right too
            days = days | set(_WEEK_DAYS[:5]) | (set(_WEEK_DAYS[5:]) if _NOT_THEN.search(text) else set())
        for one, other in _DAY_TO_DAY.findall(" ".join(known[2:])):  # "Monday to Saturday": Tuesday too, and closed on Sunday
            begin, end = _WEEK_DAYS.index(one.title()), _WEEK_DAYS.index(other.title())
            days = days | {_WEEK_DAYS[(begin + n) % 7] for n in range((end - begin) % 7 + 1)} | (set(_WEEK_DAYS) if re.search(_NOT_THEN, re.sub(r"\b(?:no\s+closure|not\s+closed|never\s+closed)\b", " ", text)) else set())
        return weekdays_in(text) - days - weekdays_in(" ".join([*known[:2], *asked])) if days else set()

    def free_unsaid(text: str) -> bool:
        """It says that something costs nothing, and none of the passages speaks of anything that is free."""
        return bool(sources) and not done.suggestion and bool(_COSTS_NOTHING.search(text)) and not _COSTS_NOTHING.search(question) and not _SAID_TO_BE_FREE.search(" ".join(sources.values()))

    def other_price(text: str) -> bool:
        """The program has worked out what the person pays, and the answer names other prices, neither that one nor one that it is a part of."""
        said = {n for n, unit in quantities(text) if unit == "rupee"}
        if results and sources and not said and not done.suggestion and not _NOTHING.search(text):  # "You pay only for the evenings that are left", and not what that comes to
            return bool(re.search(r"\b(?:what|how\s+much)\b[^?]*\b(?:pay|costs?|price|come\s+to|owe)\b|\bhow\s+much\s+(?:is|are)\b", in_english or question, re.I)) and not re.search(r"\bfree\b|\bno\s+(?:charge|cost)", text, re.I) and not {f"{float(results[0]):g}"} & numbers_in(text)
        if not results or done.suggestion or not said or _NOTHING.search(text) or not (_PRICE.search(in_english or question) or left and re.search(r"\b(?:earn\w*|get|gets|paid)\b", in_english or question, re.I)):
            return False
        prices = [float(n) for n, unit in quantities(" ".join(sources.values())) if unit == "rupee"]
        return not any(abs(float(n) - float(results[0]) - more) < 0.01 for n in said for more in (0.0, *prices))

    def says_when(text: str) -> bool:
        """The time or the day that the program has worked out is in it."""
        return bool(moments) and bool(_moments_in(moments[0])[-1:]) and _moments_in(moments[0])[-1] in _moments_in(text)

    def stays_with_its_sum(text: str, before: str) -> bool:
        """It was told another result, and says the same once more, with a sum that comes out. A price that was only copied from the document is no such sum."""
        mine, sooner = ({n for n, unit in quantities(t) if unit == "rupee"} for t in (text, before))
        worked = mine - numbers_in(" ".join([*sources.values(), *asked]))
        return reckons_well and bool(worked) and mine == sooner and follows(worked, text, " ".join([*sources.values(), *asked, in_english or ""]))

    def said_twice(text: str) -> bool:
        """
        It was told that no tool gave a number, and it stays with it, and the number comes out of those it names, those of the question and those of the closest
        sentence: 9 cabins without a piano, of 14 where 5 have one. What a small model makes up is mostly another number each time.
        """
        missing = not_given(text)
        bare = {m.split(" (")[0] for m in missing}
        told = " ".join([question, in_english, *(s for _, s in near[:1]), re.sub("|".join(rf"(?<![\d:.,]){re.escape(n)}(?![\d:])" for n in sorted(bare, key=len, reverse=True)) or r"(?!)", " ", digits(text))])
        if _TOGETHER.search(in_english or question) or _APART.search(in_english or question):  # then it is known which sum it has to be
            return False
        if not sources or not missing or not missing <= not_given(first) or not all(re.fullmatch(r"[\d:.]+", n) and can_be_worked_out(n, told) for n in bare):
            return False
        agreed.update(missing)
        return True

    def what_holds(text: str) -> str:
        """Its sentences without those that hold something no tool gave, when the first one holds: "The rehearsal is on 18 March at 16:00. Doors open at 15:30"."""
        said = re.split(r"(?<=[.!?])\s+", text.strip())
        good = [s for s in said if not not_given(s)]
        rest = " ".join(good)
        return rest if len(said) > 1 and good and good[0] == said[0] and numbers_in(said[0]) and fit(rest) else ""

    def once_more(text: str) -> bool:
        """Whether something is told or shown to the model after which it may answer better: numbers it made up, or passages it did not look for."""
        wrong, rooms = not_given(text), _FREE_ROOM.findall(" ".join(known))
        again = NOT_GIVEN.format(numbers=", ".join(sorted(wrong))) + (SHOW_THE_SUM if _PRICE.search(in_english or question) or re.search(r"\bhow\s+(?:many|long|much)\b", in_english or question, re.I) else "") + (IN_STEPS if reckons_well and re.search(r"\b(?:when|what\s+time|which\s+(?:date|day)|until|by\s+when|how\s+(?:long|late))\b", in_english or question, re.I) else "") + (f" This was worked out and is right: {' '.join(sums[:2])}" if sums else "") if wrong else ""
        if not again and other_price(text):
            again = WORKED_OUT.format(sums=" ".join(sums[:2]))
        if not again and moments and not done.suggestion and not says_when(text) and not _NOTHING.search(text) and (_moments_in(text) or reckons_well):
            again = WORKED_OUT.format(sums=moments[0])
        if not again and _only_asks(text, question):
            again = ONLY_ASKED
        if not again and sources and near and _ASKS_BACK.search(text):
            again = READ_AGAIN.format(sentence=near[0][1])
        if not again and _YES_AND_NO.search(_about_the_asker(text, in_english or question)):
            again = CONTRADICTS
        if not again and limits and _asks_whether(in_english or question) and re.match(_YES, text.strip(), re.I):  # "Yes, 3 weeks are within the 12 days"
            again = OVER.format(sizes=" ".join(limits[:2]))
        if not again and in_time and re.match(r"\W*no\b", text, re.I) and re.search(r"(?:^|[.,!]\s+)(?:is|are|will)\s+(?!.*\b(?:not|no|closed)\b)", in_english or question, re.I):  # "No, the porter is there until 1:15", at half past midnight
            again = STILL_IN_TIME.format(times=" ".join(in_time))
        if not again and sources and not done.suggestion and re.match(_YES, text.strip(), re.I) and re.match(r"(?:may|can|could|am\s+i|are\s+we|is\s+it)\b", (in_english or question).strip(), re.I):
            about = set(words(in_english or question))
            against = next((s for s in [*(s.split(": ", 1)[-1] for _, s in near), *(s for t in sources.values() for s in re.split(r"(?<=[.!?])\s+", t))] if _FORBIDS.search(s) and len(about & set(words(s))) >= max(2, len(about) / 2)), "")
            again = FORBIDS.format(sentence=against) if against else ""
        day = weekdays_in(in_english or question) if not again and sources and not done.suggestion and re.match(_YES, text.strip(), re.I) else set()
        if len(day) == 1:  # "Yes, there is a bus on Sunday evening", when on Sundays only the first bus runs
            only = next((s for t in sources.values() for s in re.split(r"(?<=[.!?])\s+", t) if re.search(r"\bonly\b", s, re.I) and weekdays_in(s) == day and set(words(in_english or question)) & set(words(s))), "")
            again = FITS.format(sentence=only) if only else ""
        if not again and rooms and _NOT_KNOWN.search(text) and not any(r in text for r in rooms):
            again = CHOOSE
        codes = {c for c in _CODE.findall(" ".join(known)) if re.sub(r"\D", "", c) in numbers_in(text)}
        if not again and codes and not _CODE.search(text) and not text.isascii():  # "सी 102" is no room of this campus
            again = CODES.format(codes=", ".join(sorted(codes)))
        asks = " ".join(re.findall(r"[^.!?]*\?", question)) or question  # not what the person tells before: "the exam began 40 minutes ago"
        strange = [] if not_english(question) else [w for w in dict.fromkeys(re.findall(r"[a-z]{4,}", asks.lower())) if not numbers_in(in_digits(w)) and w not in _EVERYDAY and set(words(w)) & set(words(text)) and not set(words(w)) & set(words(" ".join(known)))]
        worked = numbers_in(" ".join(lines)) - numbers_in(" ".join([*sources.values(), *asked]))  # "14 days": worked out from the document that the question is about
        if not again and strange and not _NOTHING.search(text) and not (worked & numbers_in(text)) and not (reckons_well and re.search(r"\d", text) and not re.match(_YES, text, re.I) and any(_used(text, t) for t in sources.values())):  # the line to the airport, when no source has heard of an airport
            again = NOT_THERE.format(words=", ".join(strange))
        # "Yes, there is a merit scholarship" to somebody who asked for one for athletes: no source has the word, and nothing is really close
        if in_english:  # "What does a night at the clinic cost?", asked in French, when only a check-up has a price
            asks = " ".join(re.findall(r"[^.!?]*\?", in_english)) or in_english
        unheard = [] if translated or not_english(question) and not re.search(r"\bhow\s+much\b|\bcosts?\b|\bprice\b", in_english, re.I) or not sources or done.suggestion else [w for w in dict.fromkeys(re.findall(r"[a-z]{5,}", asks.lower())) if set(words(w)) and not _heard(w, " ".join(known[2:])) and w not in _EVERYDAY]
        if not again and unheard and not _NOTHING.search(text) and (not near or near[0][0] < SURELY_CLOSE) and (re.match(r"\W*yes\b", text, re.I) or near and re.search(r"\d", text)):
            again = UNHEARD.format(words=", ".join(unheard[:4]))
        if not again and free_unsaid(text):
            again = FREE
        if not again and sources and not done.suggestion and _PAYS_FOR_SEVERAL.search(in_english or question) and not _ALSO_ASKS.search(in_english or question) and not _TWO_PRICES.search(in_english or question):  # "a lesson if I need boots": 520 and 25, and nobody has added them up
            money = sorted({int(n) for n, unit in quantities(text) if unit == "rupee" and n.isdigit()})
            if 2 <= len(money) <= 4 and not any(sum(some) in money for size in (2, 3) for some in combinations(money, size)) and not any(a * int(n) in money for a in money for n in asked_for() if int(n) > 1):
                again = TOGETHER
        if not again and sources and not done.suggestion and getattr(model, "reckons_well", False) and not says_when(text) and _only_lists(text, in_english or question):
            again = TO_THE_END.format(question=(in_english or question).strip()[:200])
        if not again and sources and not done.suggestion and _ON_TOP.search(text) and re.search(r"\bcosts?\b|\bpay\b|\bhow\s+much\b|\bprice\b", in_english or question, re.I) and len({n for n, unit in quantities(text) if unit == "rupee"}) == 1:
            again = ON_TOP
        by_weight = _BY_WEIGHT.search(in_english or question)  # "How much is a kilo of cheese?", when only the trip to the cheese dairy has a price
        if not again and by_weight and sources and not done.suggestion and re.search(r"\d", text) and not _NOTHING.search(text) and not _BY_WEIGHT.search(" ".join(known[2:])):
            again = UNHEARD.format(words=by_weight[1])
        if not again and sources and near and near[0][0] >= CLOSE and not done.suggestion:  # it took the number of another sentence, or says that it knows nothing
            theirs = numbers_in(" ".join(s for _, s in near))
            days, said_days = weekdays_in(" ".join(s for _, s in near)), weekdays_in(text) - weekdays_in(" ".join([*known[:2], *asked]))
            if days and said_days - days or theirs and (numbers_in(text) and not numbers_in(text) & theirs and not (reckons_well and any(_used(text, t) for t in sources.values())) or not numbers_in(text) and near[0][0] >= SURELY_CLOSE and _NOTHING.search(text) and not strange):  # nobody has heard of an acting course: that is so, however close the voice training is
                again = READ_AGAIN.format(sentence=near[0][1])
        other = _other_language(question, text)
        if not sources and not done.suggestion and _NOTHING_ON.search(text) and not _CODE.search(question) and not _ROOM_ASKED.search(in_english or question) and documents(look_for):  # "When do we have to start setting up on Sunday?" is in no timetable, but perhaps in a document
            ready("search_documents", {"query": look_for}, use("search_documents", {"query": look_for})[:TOOL_TEXT])
        elif again:
            messages.extend([{"role": "assistant", "content": text}, {"role": "user", "content": again}])
        elif not sources and not done.suggestion and (other or not any(_used(text, k) for k in known)) and documents(look_for):
            ready("search_documents", {"query": look_for}, use("search_documents", {"query": look_for})[:TOOL_TEXT])
        elif other:
            messages.append({"role": "assistant", "content": text})
        else:
            return False
        if other:
            messages.append({"role": "user", "content": OTHER_LANGUAGE.format(question=question) + (f" Write {NAMES['hinglish']}, like the question." if language_of(question) == "hinglish" else "")})
        return True

    def will_think(text: str) -> bool:
        """Something has to be worked out, and the model can think before it answers that. Then it need not be asked again first."""
        if one_part and _IS_IT_FREE.search(in_english or question) and not re.search(r"\bhow\s+(?:much|many|long)\b|\bcosts?\b|\bpay\b", in_english or question, re.I):
            return False  # "Is G09 free on 20 February at 14:00?": there is nothing to reckon, and thinking without the timetable it took "free" for the price
        return bool(getattr(model, "thinks_for_sums", False) and not has_thought and sources and done.tools and not done.suggestion and is_worth_it(in_english or question, text, sources, asked[-1] if goes_on and asked else "", told))

    def fit(text: str) -> bool:
        done_abroad = _DONE_ABROAD.search(text) and not re.search(r"\b(?:book|reserv|cancel|report)", " ".join(known), re.I)  # "ist gebucht" is fine where a source says "booked"
        if sources and re.fullmatch(r"\W*[A-Z]{1,4}[- ]?\d{1,4}[A-Z]?\W*", text) and not re.search(r"\b(?:where|which|what|room|hall|lab)\b", in_english or question, re.I):  # "B40", to somebody who asked whether photos are allowed
            return False
        return bool(re.search(r"\w", text)) and not claims_a_change(text) and not done_abroad and not _only_asks(text, question) and not not_given(text) and not free_unsaid(text)

    def lost(text: str) -> bool:
        """It was asked again because of a word that no source has, says no word about that, and leaves out a number that it had found."""
        if re.match(_YES, first, re.I) and not re.match(_YES, text.strip(), re.I):  # it has taken its yes back
            return False
        if _THEN.search(question) and _NOTHING.search(text) and not _NOTHING.search(first) and numbers_in(first) and not numbers_in(text):  # two things were asked, and it knew one of them
            return True
        return not _NOTHING.search(text) and not (not_english(question) and _NOTHING_ABROAD.search(text)) and numbers_in(text) < numbers_in(first)

    def made_up_since(text: str) -> bool:
        """It said that it knows nothing, was asked only to say so in another language, or about a word that no source has, and now it knows: "Ja, es gibt WLAN"."""
        last = next((str(m["content"]) for m in reversed(messages) if m["role"] == "user"), "")
        nothing_new = any(last.startswith(line.split("{")[0]) for line in (OTHER_LANGUAGE, NOT_THERE, UNHEARD)) and (set(sources) == set(seen_first) or not near or near[0][0] < CLOSE)
        return nothing_new and bool(_NOTHING.search(first)) and not _NOTHING.search(text) and not _NOTHING_ABROAD.search(text)

    second, seen_first, first, doubted, third, kept, has_thought = False, sources, "", False, False, "", False
    try:
        for turn in range(ROUNDS + 2):
            message = model.chat(messages, TOOLS if turn < ROUNDS and not second else None, give_up_at, short=True)
            has_thought = has_thought or bool(message.get("thought"))
            message["content"] = _THOUSANDS.sub("\u202f", message["content"] or "")
            if sources and not message["tool_calls"]:
                message["content"] = sums_corrected(message["content"], _given(known) | asked_for())
                if reckons_well:
                    message["content"] = steps_corrected(message["content"], int(re.findall(r"20\d\d", now)[0]))
            if not message["tool_calls"] and not done.tools and turn == 0:  # small models forget it: then the documents are looked through for them
                if documents(look_for):
                    ready("search_documents", {"query": look_for}, use("search_documents", {"query": look_for})[:TOOL_TEXT])
                    continue
                messages += [message["raw"], {"role": "user", "content": NO_TOOL_YET.format(question=question)}]
                continue
            if not message["tool_calls"]:
                if second and not third and turn < ROUNDS + 1 and fit(message["content"] or "") and _other_language(question, message["content"] or "") and not _other_language(question, first):  # right now, but no longer in the language of the question
                    third = True
                    messages += [{"role": "assistant", "content": message["content"]}, {"role": "user", "content": OTHER_LANGUAGE.format(question=question)}]
                    kept = message["content"]
                    continue
                if third and not fit(message["content"] or ""):
                    message["content"] = kept
                if second and not_given(message["content"] or ""):
                    said_twice(message["content"] or "")
                if second and (not fit(message["content"] or "") or doubted and lost(message["content"] or "") or made_up_since(message["content"] or "")):
                    done.text, sources = first, seen_first  # what it said before was better
                    break
                done.text = _without_the_question(_without_a_loop(message["content"] or ""), question) or done.text
                if not_english(question) and near and near[0][0] >= CLOSE and len(weekdays_in(near[0][1])) > 1:
                    done.text = with_right_day(done.text, near[0][1], language_of(question))
                before_it = dict(sources)
                if second or not done.text or not done.tools or will_think(done.text) and not _NOTHING.search(done.text) and not _other_language(question, done.text) or not once_more(done.text):
                    break
                second, seen_first, first = True, before_it, done.text
                doubted = any(str(m["content"]).startswith((NOT_THERE.split("{")[0], UNHEARD.split("{")[0])) for m in messages[-2:] if m["role"] == "user")
                continue
            messages.append(message["raw"])
            for call_id, tool, given in message["tool_calls"][:4]:
                result = use(tool, given)[:TOOL_TEXT]
                known.append(result)
                done.tools.append({"tool": f"model:{tool[:40]}", "args": {k: str(v)[:200] for k, v in given.items()}, "rbac_status": "ALLOWED"})
                messages.append({"role": "tool", "tool_call_id": call_id, "content": result})
            for call_id, _, _ in message["tool_calls"][4:]:
                messages.append({"role": "tool", "tool_call_id": call_id, "content": "Too many at once. Ask again if you still need it."})
    except LocalModelError:
        if not second:
            return None
        if third:
            done.text = kept
        else:
            sources = seen_first  # what it said before stays, and it had not seen the documents then
    if will_think(done.text) and not (_NOTHING.search(done.text) and (not near or near[0][0] < CLOSE)):
        try:
            campus = {"The rooms and the timetable, just now": " ".join(used)} if (used := taken_from(told, done.text, sources) or ([one_part[:TOOL_TEXT]] if one_part and re.search(r"\b[A-Z]{1,4}[ -]?\d{1,4}[A-Za-z]?\b", in_english or question) else [])) else {}
            thought = model.chat(to_work_out(question, asked[-1] if goes_on else "", {**sources, **campus}, name, now), None, give_up_at, think=True)
        except LocalModelError:
            thought = {}
        worked = _THOUSANDS.sub("\u202f", thought.get("content") or "").strip()
        thought_about.append(worked)
        if thought.get("thought") and worked and fit(worked) and not _NOTHING.search(worked) and not (not_english(question) and _NOTHING_ABROAD.search(worked) and not re.search(r"\d", worked)) and not _other_language(question, worked):
            if not says_the_same(done.text, worked, in_english or question) and not showed_its_day(done.text, worked, sources):
                done.text, second, first = worked, False, worked
            for own in (sums, results, moments, limits, in_time):  # in new words the program is wrong more often
                own.clear()
        else:
            thought_about.clear()
            asks = in_english or ("" if not_english(question) else question)
            asks = " ".join(re.findall(r"[^.!?]*\?", asks)) or asks
            if thought.get("thought") and not showed_its_sum(done.text, asks, sources) and not re.search(r"\d", worked) and (_NOTHING.search(worked) or _NOTHING_ABROAD.search(worked)) and [w for w in set(re.findall(r"[a-z]{4,}", asks.lower())) if w not in _EVERYDAY and set(words(w)) and not _heard(w, " ".join(known[2:]))]:
                return ModelAnswer(say("unknown", question), done.tools, [], "")  # "How fast does the bus go?": it knows after thinking that 55 minutes are no answer, and no source has a word about fast
            if not worked and not second and once_more(done.text):  # it thought in circles, or there was no time left: then it is asked to go on, like a model that cannot think
                second, seen_first, first = True, dict(sources), done.text
                try:
                    further = sums_corrected(_THOUSANDS.sub("\u202f", model.chat(messages, None, give_up_at, short=True)["content"] or ""), _given(known) | asked_for())
                except LocalModelError:
                    further = ""
                if fit(further) and not _NOTHING.search(further) and not made_up_since(further) and not _other_language(question, further):
                    done.text = _without_the_question(_without_a_loop(further), question) or done.text
    sooner_said = first
    if re.match(r"(?:is|are|may|can|could|am|would)\b", question.strip(), re.I) and re.match(r"yes,?\s+(?:it|you|that|this|they|there)\b[^.!?]*\b(?:(?:is|are)\s+not\s+(?:allowed|possible|permitted)|cannot|can't|may\s+not|must\s+not|are\s+not\s+allowed)\b", done.text.strip(), re.I):
        done.text = "No" + done.text.strip()[3:]  # "Yes, it is not allowed to bring coffee"
    if re.match(r"(?:do|does|must|should|will)\b", question.strip(), re.I) and re.match(r"yes,?\s+(?:it|you|they|we|i)\s+(?:do(?:es)?\s+not|don't|doesn't)\s+(?:need|have)\s+to\b", done.text.strip(), re.I):
        done.text = "No" + done.text.strip()[3:]  # "Do I have to?" - "Yes, you do not need to"
    done.text = _without_a_yes_that_is_taken_back(_without_a_doubtful_yes(done.text.strip(), question), question)
    if done.tools and sources and not done.suggestion and not not_english(question):
        done.text = until_then(question, done.text)
    done.text = re.sub(r"(?<![\d.,:])(\d{1,2})\.([0-5]\d)(?![\d.,]\d|\d|\s*(?:rupees|percent|%))", lambda m: f"{m[1]}:{m[2]}" if re.search(rf"(?<!\d){int(m[1]):02d}:{m[2]}|(?<!\d){int(m[1])}:{m[2]}", " ".join(known)) else m[0], done.text)  # "at 16.45"
    if near and near[0][0] >= CLOSE and not done.suggestion:
        done.text = right_end(done.text, in_english or question, " ".join(s for _, s in near))
    if limits and _asks_whether(question) and (yes := re.match(r"yes\b[^.!?]*[.!]\s+(?=[^.!?]*\b(?:will\s+not|won't|cannot|can't|is\s+not|are\s+not|no\s+longer|too\s+late|too\s+early)\b)", done.text, re.I)):
        done.text = "No. " + done.text[yes.end():]  # "Yes, if you order before 20 January. Since it is the 25th, your name will not be put on it"
    there_is = re.match(r"\W*(?:(?:is|are)\s+there|do\s+(?:you|they|we)\s+have|does\s+(?:the|this)\s+\w+\s+have)\b", in_english or (question if translated else ""), re.I)
    if (second and _NOTHING.search(sooner_said) or there_is) and not done.suggestion and re.match(_YES, done.text, re.I) and not any(_heard(w, " ".join(known[2:])) for w in re.findall(r"[a-z]{4,}", (in_english or question).lower()) if w not in _EVERYDAY and w not in ("here", "have")):
        done.text, sources = say("unknown", question), {}  # "I don't know if there is WLAN", and then, asked to say it in German: "Ja, es gibt WLAN"
    if sources and not done.suggestion and not limits and _without_a_no_it_cannot_know(done.text, question, sources):
        done.text, sources = say("unknown", question), {}
    if sources and not done.suggestion and not _NOTHING.search(done.text) and (_WHO_DOES.search(question) and not _names_somebody(done.text, question) or _WHO_ABROAD.search(question) and not _somebody_abroad(done.text, name) and not numbers_in(question)):
        done.text, sources = say("unknown", question), {}
    sooner = first
    first = re.split(r"(?<=[.!?।])\s", done.text.strip())[0]
    if (no := next((no for yes, no in _NO_FOR.items() if re.match(yes, first, re.I)), "")) and _YES_AND_NO.search(first) and re.match(r"(?:is|are|may|can|could|do|does)\b", (in_english or "").strip(), re.I):  # the same in other languages
        done.text = re.sub(next(yes for yes, n in _NO_FOR.items() if n == no), no, done.text.strip(), count=1, flags=re.I)
    if done.suggestion:  # always the same words, so that nobody takes the button for something that is done
        done.text = say("press", question)
    elif done.tools and _other_language(question, done.text) and _NOTHING.search(done.text):  # that it knows nothing about it can be said in the right language without a model
        done.text, sources = say("unknown", question), {}
    # Without a tool it speaks from its own memory, which knows nothing about this campus.
    # It says yes for the second time, and the program has worked out that the limit is passed: then the sentence with the limit and the comparison answer.
    if limits and not done.suggestion and not not_english(question) and _asks_whether(question) and re.match(_YES, done.text.strip(), re.I):
        theirs = [(name, sentence) for name, text in sources.items() for sentence in re.split(r"(?<=[.!?])\s+", text)
                  if numbers_in(sentence) & numbers_in(limits[0]) and len({w for w in words(question) if len(w) > 3} & set(words(sentence))) >= 2]
        if not theirs and (part := re.match(r"At least (?:half|an? \w+|\d \w+) of", limits[0])):  # "at least half of each group"
            theirs = [(name, sentence) for name, text in sources.items() for sentence in re.split(r"(?<=[.!?])\s+", text) if part[0].lower() in sentence.lower()][:1]
        if len(theirs) != 1 and (passed := re.search(r"(\d\d:\d\d), so that is too (?:late|early)\.$", limits[0])):  # the one sentence with these hours
            theirs = [(name, sentence) for name, text in sources.items() for sentence in re.split(r"(?<=[.!?])\s+", text) if re.search(rf"(?<![\d:]){passed[1].lstrip('0') or '0'}(?![\d:])|{passed[1]}", sentence)]
        close = [(name, sentence.split(": ", 1)[-1]) for c, sentence in near[:1] if c >= CLOSE and (numbers_in(sentence) & numbers_in(limits[0]) or limits[0].endswith("not possible then.") and (weekdays_in(sentence) or " before, so" in limits[0] and " before " in sentence))
                 for name, text in sources.items() if _bare(sentence.split(": ", 1)[-1]) in _bare(text)]
        if close or len(theirs) == 1:
            source, sentence = (close or theirs)[0]
            done.text, done.sources = f"From {source}: “{sentence.strip()}” {limits[0][0].upper()}{limits[0][1:]}", [source]
            return done
        if re.search(r"^\d+ (?:tries are|is) more than (?:the )?\d+ (?:pets?|that there are)\b", limits[0]) and sources:
            done.text, done.sources = f"No. {limits[0]}", list(sources)[:1]
            return done
    if done.tools and other_price(done.text) and (_SURELY_SO.search(sums[0]) or not stays_with_its_sum(done.text, sooner)) and not not_english(question) and (not re.match(r"\d+ times \d+ rupees is", sums[0]) or not fit(done.text)):  # that one is only a guess of what is counted
        # Twice it worked out something else than the program. Then the sentence with the prices and the sum answer.
        source, sentence = next(((name, s) for name, text in sources.items() for s in re.split(r"(?<=[.!?])\s+", text) if (prices := numbers_in(s) & numbers_in(sums[0])) and "rupee" in s and prices - asked_for()), ("", ""))
        if source:
            done.text, done.sources = f"From {source}: “{sentence.strip()}” {sums[0][0].upper()}{sums[0][1:]}", [source]
            return done
    if done.tools and sources and not done.suggestion and not_given(done.text) and (kept := what_holds(done.text)):
        done.text = kept
    if not done.tools or not fit(done.text):
        # What it said cannot be used. The sentence that is surely about the question can, word for word.
        source = next((name for close, sentence in near[:1] if close >= SURELY_CLOSE for name, text in sources.items() if _bare(sentence.split(": ", 1)[-1]) in _bare(text)), "")
        sentence = near[0][1].split(": ", 1)[-1] if near else ""
        if source and (used := [name for name, text in sources.items() if _used(done.text, text)]) and source not in used:  # what it said came from another document: then the sentence of that one
            theirs = set(words(f"{question} {in_english} {done.text}"))
            shared, other = max(((len(theirs & set(words(s))), s) for s in re.split(r"(?<=[.!?])\s+", sources[used[0]])), default=(0, ""))
            source, sentence = (used[0], other.strip()) if shared >= 3 else ("", "")
        part = re.search(r"\b(?:is|are|was|were)\s+the\s+([a-z]{4,})\s+of\b", in_english or question, re.I)  # "How large is the mirror of the telescope?", and no source has heard of a mirror
        if source and part and not done.suggestion and part[1].lower() not in _EVERYDAY and not _heard(part[1].lower(), " ".join(known[2:])):
            done.text, done.sources = say("unknown", question), []
            return done
        if not source or done.suggestion:
            return None
        done.text, done.sources = f"From {source}: “{sentence}”", [source]
        return done
    done.sources = [s for s, text in sources.items() if _used(done.text, text)][:3] or list(sources)[:1]
    return done


_HEDGED = re.compile(r"\b(?:closed|nothing|only|not|no\s+longer|forbidden|never|cannot|without|unless|nobody|none|too\s+(?:late|early|many|much|big|small))\b|n't\b", re.I)


def _without_a_doubtful_yes(answer: str, question: str) -> str:
    """
    "Is it open on Sundays?" - "Yes, the greenhouse is closed on Sundays." What stands behind the yes is right much more often than the yes itself. So the yes
    is left out where the rest of its sentence speaks against it or makes a condition, and the question does not have the same word.
    """
    first = re.match(r"yes,?\s+(?P<rest>[^.!?]+)", answer, re.I)
    if not first or not re.match(r"(?:is|are|am|can|could|may|do|does|will|would|must|should)\b|.*[.!]\s+(?:is|are|can|could|may|do|does|will|would)\b", question.strip(), re.I | re.S):
        return answer
    against = _HEDGED.search(first["rest"])
    if re.match(r"(?:if|only|but|when|unless|provided)\b", first["rest"], re.I) or against and not re.search(rf"\b{re.escape(against[0])}", question, re.I):
        rest = answer[first.start("rest"):]
        return rest[0].upper() + rest[1:]
    return answer


def _without_a_yes_that_is_taken_back(answer: str, question: str) -> str:
    """ "Yes, you can sew at 10. It is open from 07:50. However, it is closed until 14:00 on that day, so you can only sew from then on.": what counts comes after the "however"."""
    if not re.match(r"(?:is|are|am|can|could|may|will|would)\b", question.strip(), re.I) or not re.match(r"yes\b", answer, re.I):
        return answer
    taken_back = re.search(r"(?<=[.!])\s+(?:however|but),?\s+(?P<rest>[^.!?]*\b(?:closed|cannot|can't|not\s+(?:allowed|possible|open|permitted|available)|no\s+longer|must\s+(?:not|never|be\s+kept|be\s+closed|stay|remain))\b.*)", answer, re.I | re.S)
    return taken_back["rest"][0].upper() + taken_back["rest"][1:] if taken_back else answer


_SAME_THING = [frozenset(words(line)) for line in (
    "hostel dormitory dorm flat flats accommodation residence halls lodging housing", "canteen cafeteria mess dining restaurant", "rent price fee cost charge tariff fare", "physician doctor clinic", "vet veterinary veterinarian",
    "medicine medicines drug drugs medication pills", "lecture lectures talk talks", "teacher professor lecturer instructor trainer", "exam examination test", "holiday holidays vacation", "bike bicycle cycle",
    "laundry washing", "fine penalty", "deposit advance", "permit permission licence license pass", "form application", "start begin beginning", "finish end close", "borrow lend loan", "mobile phone cellphone", "salary wages pay",
)]


def _heard(word: str, known: str) -> bool:
    """Whether the tools spoke of it, also with another word for the same thing: the hostel, where the document has "student flats"."""
    theirs, ours = set(words(known)), set(words(word))
    return bool(ours & theirs) or any(ours & same and same & theirs for same in _SAME_THING)


_NOT_THEN = re.compile(r"\b(?:not|no|closed|except|outside|nicht|kein\w*|geschlossen|außer|fermé\w*|sauf|pas|cerrad\w*|excepto|salvo|nahi\w*|band|chhod\w*)\b|n't\b|नहीं|बंद|छोड़|सिवा|अलावा|बाहर|नाही|वगळ|सोडून|નથી|બંધ|સિવાય|இல்லை|தவிர|மூட|না|বন্ধ|ছাড়া|বাদে", re.I)
_WEEK_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_DAY_TO_DAY = re.compile(rf"\b({'|'.join(_WEEK_DAYS)})s?\s+(?:to|until|through|till)\s+({'|'.join(_WEEK_DAYS)})\b", re.I)
_THEN = re.compile(r"[,;]\s*(?:and\s+)?then\b|\band\s+(?:also|then|tell|what|when|where|who|how|which)\b", re.I)


_WHO_DOES = re.compile(r"\bwho(?:'s|\s+(?:teaches|leads|runs|gives|holds|directs|manages|heads|coaches|trains|organi[sz]es|repairs|cleans|conducts|supervises|looks\s+after|is\s+(?:the|our|in\s+charge|responsible|teaching|leading|running|giving)))\b", re.I)
_A_ROLE = re.compile(r"\b(?:dr|mr|ms|mrs|prof|professor|teachers?|chef|cook|director|principal|warden|caretaker|staff|team|office|reception\w*|council|committee|nurse|doctor|physician|vet|guard|admin\w*|manager|secretary|librarian|technicians?|instructors?|"
                     r"trainers?|coach|lecturer|assistants?|head|president|dean|captain|company|department|police|volunteers?|members?|she|he|by\s+an?)\b", re.I)


def _about_the_asker(answer: str, question: str) -> str:
    """Without what it says about others: "Yes, you have a key. Visitors are not allowed after 21:45." is no contradiction to somebody who lives there."""
    asked = question.lower()

    def of_others(sentence: str) -> bool:
        whom = re.match(r"\W*(?:(?:only|all)\s+)?((?:other|new)\s+[a-z]+|[a-z]+s|nobody\s+else)\s+(?:are|is|may|can|must)\s*(?:not\b|n't\b)", sentence, re.I)
        return bool(whom) and whom[1].lower() not in ("this", "others") and not re.search(rf"\b{re.escape(whom[1].lower().split()[-1].rstrip('s'))}", asked)  # type: ignore[index]

    first, *rest = re.split(r"(?<=[.!?])\s+", answer.strip())
    return " ".join([first, *(s for s in rest if not of_others(s))])


def _has_an_exception(limit: str, sentences: Sequence[str]) -> bool:
    """ "00:00 is later than 23:30, so that is too late", when "the door is locked at 23:30; residents have a key": the program can't know whether that helps, the model may."""
    times = re.findall(r"\d\d:\d\d", limit) if "too late" in limit or "too early" in limit else []
    return any(re.search(rf"(?<!\d){t.lstrip('0') or '0'}(?!\d)|{t}", s) and re.search(r"\bkeys?\b|\bexcept\b|\bunless\b|\bbut\b|\bbell\b", s, re.I) for t in times[1:] for s in sentences)


_A_PLACE_TO_BOOK = re.compile(r"(?:room|hall|lab|laborator|class|place|space|auditori|studio|workshop|court|librar|theat|building|floor|day|time|hour|week|one|is|are|can|has|have|do|does|would|could|will)", re.I)
_A_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_A_MOMENT = re.compile(rf"\b(\d{{1,2}})(?::(\d\d))?\s*([ap])\.?m\b|\b(\d{{1,2}}):(\d\d)|\b(\d{{1,2}})(?:st|nd|rd|th)?\.?\s+(?:of\s+)?{_A_MONTH}\b|\b{_A_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!:)", re.I)


def _moments_in(text: str) -> List[str]:
    """The times and days of a text, each in one way of writing: "15:45", "3:45 pm" and "1 March", "March 1st"."""
    found = []
    for hour, minute, half, sharp, past, day, month, month_first, day_after in _A_MOMENT.findall(text):
        if hour:
            found.append(f"{int(hour) % 12 + 12 * (half.lower() == 'p')}:{minute or '00'}")
        elif sharp:
            found.append(f"{int(sharp)}:{past}")
        else:
            found.append(f"{int(day or day_after)} {(month or month_first).lower()}")
    return found


def _only_lists(answer: str, question: str) -> bool:
    """ "You pay 60 rupees per hour, which is 120 rupees for two hours. Shoes cost an additional 35 rupees.": two amounts that nobody has put together. Or a beginning and lengths, when the end was asked for."""
    if re.search(r"\b(?:total|altogether|together|in\s+all|sum)\b|=", answer, re.I) or _NOTHING.search(answer) or _TWO_PRICES.search(question):
        return False
    money = {int(n) for n, unit in quantities(answer) if unit == "rupee" and n.isdigit()}
    counts = {int(n) for n in numbers_in(in_digits(f"{question} {answer}")) if n.isdigit() and 1 < int(n) < 100}
    for a in sorted(money, reverse=True):  # 50 rupees a month, when 600 for the year is there too
        if any(a * n in money for n in counts):
            money.discard(a)
    if re.search(r"\bhow\s+many\b[^?]*\b(?:together|altogether|in\s+all|in\s+total)\b", question, re.I) and not money:  # "16 places, and the waiting list has room for eight"
        return len(counts) >= 2 and not any(sum(some) in counts for size in (2, 3) for some in combinations(sorted(counts)[:8], size))
    share = bool(re.search(r"\b\d{1,2}\s*(?:percent|%)\s+(?:more|less|off|extra|cheaper)\b", answer, re.I))
    if re.search(r"\bcosts?\b|\bpay\b|\bhow\s+much\b|\bprice\b|\bearn\w*|\bget\b[^?]*\bfor\b|\bleft\b|\bowe\b", question, re.I):
        return 2 <= len(money) <= 4 and bool(re.search(r"\b(?:and|with|for|after)\b", question, re.I) or re.search(r"\b(?:back|off|extra|additional(?:ly)?|plus|on\s+top|in\s+addition|deducted)\b", answer, re.I)) and not any(sum(some) in money for size in (2, 3) for some in combinations(sorted(money), size)) or len(money) == 1 and share
    return bool(re.search(r"\b(?:over|ends?|finish\w*|until\s+when|until\s+what\s+time|how\s+long|begins?|starts?)\b", question, re.I)) and len(re.findall(r"\b\d{1,3}[\s-]minute", answer)) >= 1 and len(set(re.findall(r"\b\d{1,2}:\d\d\b", answer))) < 2


def _without_a_no_it_cannot_know(answer: str, question: str, sources: Dict[str, str]) -> bool:
    """ "No, the fee cannot be paid in two parts. The details do not mention instalments.": a no that rests on nothing, unless a sentence of the documents forbids it."""
    if not re.match(r"(?:is|are|may|can|could|do|does|will)\b", question.strip(), re.I) or not re.match(r"\W*no\b", answer, re.I) or not _NOTHING.search(answer):
        return False
    asked = {w for w in words(question) if len(w) > 2} - _EVERYDAY
    against = (s for text in sources.values() for s in re.split(r"(?<=[.!?])\s+", text) if _HEDGED.search(s))
    return bool(asked) and not any(len(asked & set(words(s))) >= min(2, len(asked)) for s in against)


_WHO_ABROAD = re.compile(r"^\W*(?:qui\s+(?:enseigne|dirige|donne|est\s+(?:le|la|responsable))|qui[eé]n\s+(?:enseña|dirige|da|imparte|es\s+(?:el|la|responsable)))\b", re.I)
_NAME_ABROAD = re.compile(r"(?<=[a-zà-ÿ,(] )[A-ZÀ-Ý][a-zà-ÿ]{2,}|\b(?:professeur\w*|technicien\w*|responsable|secrétaire|gardien\w*|profesor\w*|técnic\w+|encargad\w+|secretari\w+|conserje)\b")  # French and Spanish write only names with a capital letter


def _somebody_abroad(answer: str, campus: str) -> bool:
    """A name or an office in a French or Spanish answer, besides the name of the campus itself."""
    for word in (*re.findall(r"\w+", campus), "College", "School", "Campus", "Institute"):
        answer = re.sub(rf"\b{re.escape(word)}\b", "", answer)
    return bool(_NAME_ABROAD.search(answer))


def _names_somebody(answer: str, question: str) -> bool:
    """ "Who teaches the wine course?" - "The wine course is on Mondays." is no answer. A name, or somebody's task that the question does not have already."""
    names = {w for part in re.split(r"(?<=[.!?:])\s+", re.sub(r"[\"“”][^\"“”]*[\"“”]", " ", answer)) for w in re.findall(r"(?<=\s)[A-Z][a-z]{2,}", part)}
    known = {w.lower() for w in re.findall(r"\w+", question)} | {d.lower() for d in _WEEK_DAYS} | {"january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"}
    return any(n.lower().removesuffix("s") not in known and n.lower() not in known for n in names) or any(r.lower() not in known for r in _A_ROLE.findall(answer)) or not answer.isascii()


def _without_a_loop(answer: str) -> str:
    """What was said before the same words came again and again. Nothing, if that is no whole sentence."""
    again = _LOOP.search(answer)
    if not again:
        return answer
    whole = re.match(r".*[.!?।](?=\s|$)", answer[:again.start() + 1], re.S)
    return whole[0].strip() if whole else ""


def _without_the_question(answer: str, question: str) -> str:
    """ "aur bahar walon ke liye? 480 rupees." begins with what was asked."""
    asked = question.strip()
    rest = answer.strip()[len(asked):].lstrip(" ?!.:।\n") if len(asked) > 8 and answer.strip().lower().startswith(asked.lower()) else ""
    return rest or answer


def _only_asks(answer: str, question: str) -> bool:
    """The question again, and no answer: "boat last 17 baje nikalti hai?"."""
    ours, theirs = (set(re.findall(r"[^\W\d_]{2,}", t.lower())) for t in (answer, question))
    return answer.rstrip().endswith("?") and len(re.findall(r"[.!?।](?:\s|$)", answer)) == 1 and len(ours & theirs) >= 0.6 * len(ours)


_DAYS = frozenset(words("monday tuesday wednesday thursday friday saturday sunday mondays tuesdays wednesdays thursdays fridays saturdays sundays today tomorrow open closed possible allowed"))


def _shares(question: str, sentence: str) -> bool:
    """Whether the sentence has a longer word of the question, besides the days: "return it on Friday", "Pick up and return in the store, Monday to Thursday"."""
    return bool({w for w in words(question) if len(w) > 3} - _DAYS & set(words(sentence)))


def _bare(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _used(answer: str, passage: str) -> bool:
    """Whether an answer seems to come from this passage: it shares its numbers, or many of its longer words."""
    shared = {w for w in re.findall(r"[^\W\d_]{5,}", answer.lower())} & {w for w in re.findall(r"[^\W\d_]{5,}", passage.lower())}
    return bool(re.findall(r"\d+", answer)) and bool(numbers_in(answer) & numbers_in(passage)) and len(shared) >= 1 or len(shared) >= 3
