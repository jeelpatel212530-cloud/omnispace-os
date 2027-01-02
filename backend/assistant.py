"""
The assistant. Typed questions and spoken ones are answered here, by the same code.

A sentence is read by backend/assistant_reading.py, answered from the institution's own data, and carried
out through the same functions as the buttons on the screen, with the rights of whoever asks. When a
room or a time is missing the assistant asks, and that person's next message can complete it.

What the code does not understand is looked for in the institution's own documents (backend/knowledge.py),
and, if the institution wants it, answered by a language model on its own server (backend/assistant_model.py)
or by a cloud model (Gemini), which also rewords summaries. No model ever changes anything, and nothing here needs one.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from backend import assistant_reading as reading
from backend.ai_models import SERVICES, AiModels
from backend.amenities import KINDS, a_house_of_prayer, a_name_of_its_own, asked_kinds, hours_in_words, is_open, is_place, opens_next, shown, wants_to_do
from backend.assistant_model import ask_model, in_simple_english, in_their_language, not_english, says_nothing, still_english
from backend.assistant_reading import When
from backend.days_off import WEEKLY, names_on
from backend.extra_rights import current_rights, role_at, role_for
from backend.institution_parts import is_on
from backend.knowledge import Knowledge, words
from backend.local_llm import LocalModel
from backend.other_languages import a_booking, in_english, place_in_words, say, weekdays_in, what_is_unclear, with_its_day
from backend.outside_words import may_go_outside
from backend.prompts import CAMPUS, ROOMS_ONLY, SAY_IN, TRANSLATE
from backend import room_answers
from backend.room_sizes import about_sizes
from backend.rooms_abroad import room_question
from backend.room_words import room_in_words
from backend.source_reader import floor_of
from backend.steps import dates_in
from backend.way_inside import Ways
from backend.core import (
    HARD_EXCLUDED_SPACE_TYPES,
    HOME_SPACE_TYPES,
    LEISURE_SPACE_TYPES,
    OPEN_TICKET_STATES,
    ROLE_PERMISSIONS,
    ConflictError,
    OmniSpaceStore,
    PermissionDeniedError,
    RoomInUseError,
    campus_timezone,
    campus_when,
    capacity_in,
    class_title,
    iso_now,
    parse_iso,
    utc_now,
)
from backend.engines import (
    MAX_DESCRIPTION,
    AssetAndWorkOrderEngine,
    BMSExclusionViolationError,
    BMSOccupancyGuardError,
    BMSValidationRequiredError,
    CopilotDisabledError,
    PredictiveRightSizingEngine,
    PriorityPreemptionScheduler,
    RBACEnforcer,
    SafeguardedBMSController,
    SanitizedETLWorker,
    SpaceHoardingBroker,
    TelemetryAndGhostRoomEngine,
)

_WANTS = re.compile(r"\b(?:please|need|want|wanna|(?:would|'d)\s+like|arrange|reserve|book\s+(?:me|us|a|the)|(?:can|could|would|will)\s+(?:you|i|we))\b"
                    r"|\b(?:kannst\s+du|k[oö]nn(?:t?en)\s+sie|bitte|brauch(?:e|en|t)|h[aä]tten?\s+gern\w*|puedes?|podr[ií]as?|necesit\w+|quisiera|por\s+favor|peux-tu|pouvez-vous|pourri?ez-vous|pourrais-tu|voudrais|voudrions|besoin|chahiye|kar\s+d(?:o|ijiye|ena)|kara\s+do)\b"
                    r"|s['’]il\s+(?:vous|te)\s+pla[iî]t|चाहिए|कर\s?(?:दो|दीजिए|दें|देना)|हवी|हवा\s+आहे|हवे|करा\b|જોઈએ|કરી\s?(?:આપો|દો)|வேண்டும்|செய்யுங்கள்|দরকার|চাই|করে\s?দিন")
_GOES_ON = re.compile(r"^(?:and|or|what\s+about|how\s+about|and\s+what\s+about)\b[\s,]*")
NOTHING_FOUND = "I do not know that. If it is about rules, fees or people, the office can help."
NOTHING_CHANGED = "Okay, nothing was changed."
SHOWN = 5  # rooms or classes named in one answer
REMEMBERED = timedelta(minutes=5)
_ABOUT_DOCUMENTS = re.compile(
    r"\b(?:rules?|polic(?:y|ies)|regulations?|handbook|circulars?|notices?|syllabus|guidelines?|documents?|procedure|penalt(?:y|ies)|fines?|fees?|costs?|prices?|charges?|deadlines?|according\s+to|allowed"
    r"|(?:can|may|could)\s+(?:i|we|students|visitors|guests|parents)\s+(?:eat|drink|smoke|cook|sleep|bring|play|keep|leave|invite)|opening\s+(?:hours|times)|(?:when|what\s+time)\b.*\b(?:opens?|close[sd]?))\b")
ABOUT_ATTENDANCE = "(about attendance, not kept)"
NOT_READABLE = "(kept encrypted)"
CLOUD_SECONDS = 25

# Where the same change is made on the screen: whoever may not use that address may not ask for it here either.
SCREEN_PATHS = {
    "book": "/api/v1/scheduler/book", "cancel_booking": "/api/v1/scheduler/events/", "release": "/api/v1/telemetry/qr-action",
    "check_in": "/api/v1/telemetry/qr-action", "energy": "/api/v1/bms/spaces/", "fault": "/api/v1/work-orders/report",
    "ticket": "/api/v1/work-orders", "prepare": "/api/v1/work-orders", "ghost_scan": "/api/v1/telemetry/evaluate-ghosts",
    "hoarding": "/api/v1/analytics/space-hoarding",
}

_CARD = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")
_PAN = re.compile(r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b")
_PHONE_INDIA = re.compile(r"(?:\+91[\s.-]?)?\b[6-9]\d{4}[\s.-]?\d{5}\b")
_PHONE_ANY = re.compile(r"\b(?:\+?\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b")

DIRECTIONS = re.compile(
    r"\bdirections?\b|\bwhere\s+(?:is|are|can\s+i\s+find)\b|\bhow\s+(?:do\s+i|to|can\s+i)\s+(?:get|reach|find)\b|\b(?:route|wayfinding|navigate|walk|way)\s+to\b"
    r"|\b(?:guide|direct|take)\s+me\s+to\b|\blocate\b|\b(?:find|show\s+me)\s+room\s"
)
_DIRECTIONS_TO = re.compile(
    r"(?:directions?(?:\s+(?:to|for))?|route\s+to|wayfinding\s+to|guide\s+me\s+to|direct\s+me\s+to|navigate\s+to|take\s+me\s+to|walk\s+to|locate"
    r"|way\s+to|find\s+room|show\s+me\s+room|how\s+(?:do\s+i|to|can\s+i)\s+(?:get\s+to|reach|find)|where\s+(?:is|are))\s+(.+)"
)
_ONE_FACT = re.compile(r"\bwhat(?:'s|\s+is|\s+are)\s+the\s+(?!(?:rooms?|halls?|largest|biggest|smallest|best|nearest|next|free|available|capacity)\b)\w+\s+(?:of|in|inside|for)\s+the\s+\w+\s+(?:room|hall|lab)\b|\bhow\s+(?:cold|warm|hot|old|loud|humid)\b")
_HOURS_OF = re.compile(r"\b(?:until|till|when|how\s+(?:late|long|early)|(?:at|from)\s+what\s+time)\b.*\b(?:open|opens|close|closes|closed|available)\b")
_OPENING = re.compile(r"\bopen(?:s|ing)?\b|\bclos(?:e|es|ed|ing)\b|\b(?:hours|timings?)\b")
_ABOUT_PLACE = re.compile(rf"{DIRECTIONS.pattern}|{_OPENING.pattern}|\b(?:where|which|what|how\s+many|how\s+much|is\s+there|are\s+there|do\s+(?:we|you)\s+have|does|tell\s+me|list|show)\b")
_MINE = re.compile(rf"(?<!for )\bmy\b(?:\s+[\w'-]+){{0,3}}\s+(?:{reading._BOOKED_THING}|schedule|timetable|rooms?)\b|\b(?:do\s+i\s+have(?!\s+to\b)|have\s+i\s+booked|did\s+i\s+book|am\s+i\s+teaching|i\s+booked)\b")
_HOLD_MINE = re.compile(r"\b(?:to|will|i'll|can\s+i|could\s+i|may\s+i|let\s+me)\s+(?:hold|give|have|teach|do|run|host|put|move)\s+my\b")  # "I'd like to hold my seminar in B30 tomorrow": a room is wanted
_REPAIRS = re.compile(r"\b(?:repairs?(?![\s-]+(?:caf[eé]|shops?|workshops?|kits?|courses?|class(?:es)?|clubs?|corner|day|guide|evening|stations?)\b)|(?:^|(?:open|late|overdue|pending|new|repair|fault|service|maintenance|facility|my|our|your|the|these|those|all|any|many|of|on|list|show|assigned|urgent|which|what)\s+)tickets?(?!\s+(?:cost|price|fee|kitne|kitni|to|for\s+the)s?\b)|work\s+orders?|faults?|maintenance)\b")
_HOW_REPAIRS_GO = re.compile(r"\bhow\s+(?:long|much|quick\w*|fast|soon|do|can)\b|\bdo(?:es)?\s+(?:the\s+)?(?:campus|college|university|school|institute|you|we)\b|\bwho\s+(?:does|do|pays?|repairs?)\b|\bcosts?\b")
_SUMMARY = re.compile(
    r"\b(?:campus\s+(?:status|summary|overview|briefing|occupancy)|status\s+briefing|(?:daily|live|campus)\s+(?:campus\s+)?briefing|briefing|room\s+summary"
    r"|occupancy\s+summary|executive\s+summary|what(?:'s|\s+is)\s+the\s+status)\b"
)
_ALL_ROOMS = re.compile(r"^what(?:'s|\s+can\s+i\s+find|\s+is\s+there|\s+is)\s+in\s+(?:the\s+)?[\w' ]{3,40}\s(?:house|block|building|wing|hall|tower|pavilion|mill|annexe?)\W*$|\b(?:list|show|which|what)\b.*\b(?:rooms?|halls?|spaces?|classrooms?|labs?)\b.*\b(?:have|has|with|in|of|belong|are\s+there|more\s+than|bigger)\b|\ball\s+(?:the\s+)?rooms\b"
                        r"|^(?:the\s+)?(?:rooms|classrooms|labs|halls)\s+(?:in|of)\s+(?!.*\b(?:are|is|was|were|costs?|for|free|dirty|need|have|with)\b)[\w' ]{2,40}[?.!,]*(?:\s*please)?[?.!]*$")
_SEATS_OF_ALL = re.compile(r"\bhow\s+many\s+(?:seats|people|students|chairs|places|persons)\b(?!\s+(?:are|is)\s+(?:in|there\s+now))|\bcapacity\b|\b(?:total|all)\b.*\bseats\b")
# Answers about rooms that a question gets because of one word in it, like "class" or "find", although no room is meant
_SOMEBODY = re.compile(r"\b(?:can|could|would|will|should)\s+(?:somebody|someone|anybody|anyone|you|they)\b.*\b(?:repair|fix|mend|look|check|come|see|replace|change\s+(?:the|a|this|that)\s+(?:\w+\s+)?(?:bulbs?|lamps?|lights?|tubes?|batter(?:y|ies)|filters?|fuses?|locks?|tyres?))\b|\bbe\s+(?:repaired|fixed|mended|looked\s+at|checked|replaced|cleaned)\b|\b(?:have|get)\s+(?:the|this|that|our|one)\b.*\b(?:repaired|fixed|mended|replaced)\b")
_MAY_THEY = re.compile(r"\b(?:can|may|could)\s+(?:i|we|my|our|visitors?|guests?|children|parents|friends|people|somebody|someone)\b.*\b(?:visit|see|feed|touch|enter|bring|watch|photograph|stroke|look\s+at)\b")
_ANYWHERE = set(words("until till open opens close closes get go find want need today tomorrow now time day days week month year long much many somebody tell late early start end last next first use take have campus college"))
_STRAYS = ("timetable", "find_available_spaces", "my_bookings")
_ABOUT_ROOMS = re.compile(r"\b(?:rooms?|classrooms?|class(?:es)?|lectures?|lessons?|labs?(?!\s+(?:coats?|gowns?|goggles|glasses|manuals?|reports?|notebooks?|records?|technicians?|assistants?|fees?|exams?|rules?|equipment|animals?)\b)|(?:which|any|an?|find|other)\s+halls?|free|available|booked|bookings?|seats?|timetable|schedule|taught|teach\w*|happening|what(?:'s|\s+is)\s+on(?!\s+the\s+menu)|going\s+on)\b")
# A question about something else that has a word of the rooms in it: "Is wifi free?", "How do I report ragging?", "I want to swap my hostel room"
_ROOM_AFFAIRS = re.compile(rf"\b(?:rooms?|classrooms?|halls?|labs?|spaces?|class(?:es)?|lectures?|{reading._BOOKED_THING}|{reading.EQUIPMENT}|faults?|repairs?|broken|damage\w*|tickets?|work\s+orders?|energy)\b")
_WHERE_PEOPLE_LIVE = re.compile(r"\b(?:hostels?|dorm\w*|residences?|guest\s*house|mess)\b")
_MY_OTHER_THING = re.compile(r"\bmy\s+(?!own\b|last\b|next\b|rooms?\b|requests?\b|orders?\b)(?!(?:\w+\s+)?(?:%s)\b)\w+" % reading._BOOKED_THING)
_TO_CHANGE = re.compile(r"\b(?:chang(?:e|ing)|swap|exchange|transfer|switch)\b")
_MEETS_IN = re.compile(r"\b(?:which|what)\s+(?:room|hall|classroom|lab)\s+(?:do|does|did)\s+(?:the|my|our|your)\b|^(?:when|what\s+time|who)\b.*\band\s+(?:in\s+)?(?:which|what)\s+(?:room|hall|classroom|lab)\b")
_IN_WHICH_ROOM = re.compile(r"\b(?:which|what)\s+(?:room|hall|classroom|lab)\s+(?:is|are|will)\s+(?:the|my|our|there)\b")
_WRONG_THERE = re.compile(r"\b(?:mess|messy|untidy|missing|(?:there\s+(?:is|are)|there's)\s+no|cold|freezing|hot|boiling|stuffy|smells?|stinks?|stinking|dark|dirty|filthy|noisy|loud|leaks?|leaking|drips?|dripping|flooded|wet|mou?ldy|stuck|jammed|dead|broken|noise|crack(?:ed)?|(?:has|have)\s+stopped|water\s+on|(?:does|do|did|will|is)\s*(?:not|n't)\s+(?:work|open|clos|shut|lock|turn\w*\s+on|start)\w*|(?:nobody|no\s+one)\s+can\s+(?:open|close|shut|lock)|sparks?|sparking|flickers?|flickering|squeak\w*|creak\w*|crackl\w*|rattl\w*|buzz\w*|humm?ing|hums|wobbl\w*|loose|bent|torn|slippery|spilled|spilt|(?:a|big|small|huge)\s+(?:hole|crack|dent|gap|puddle)|kicked\s+in|smashed|shattered|vandali[sz]ed|scratched|peeling|rust(?:y|ed)|rotten|wasps?|rats?|mice|mouse|cockroach(?:es)?|ants|bed\s?bugs|(?:came|come|comes|has\s+come|fell|fallen)\s+(?:off|down|loose)|out\s+of\s+order|blocked|clogged)\b")
_WOULD_LIKE = re.compile(r"\b(?:would\s+like|'d\s+like|(?:i|we)(?:'d|'ll|\s+would|\s+will)\s+(?:take|use)|(?:would|'d)\s+love|would\s+be\s+(?:perfect|great|ideal|nice|good|lovely|best|fine)|put\s+(?:me|us)\s+(?:down|in)|(?:please|can\s+you|could\s+you)\s+(?:get|keep|hold|save|take|grab)|could\s+use|(?:can|could|may|shall)\s+(?:i|we)\s+(?:meet|sit|hold|do|move\s+into)|give\s+(?:me|us)|want|need|can\s+(?:i|we)\s+(?:have|get|use|take)|could\s+(?:i|we)\s+(?:have|get|use|take)|looking\s+for)\b")
_ROOM_WORDS = ("room", "classroom", "hall", "lab", "laboratory", "auditorium", "lesson", "class", "course", "group", "students", "tomorrow", "afternoon", "morning", "evening")
_NO_THING = set(words("hall seminar lecture meeting conference space spot place free available empty vacant unused anything something everything nothing one ones people persons please still book booking reserve report release check claim say tell how what which who when where can could may do does is are"))
# Words that somebody uses of any room and any class. They say nothing about what else a question is about, also where a document has them
_SAID_OF_ROOMS = set(words(" ".join(_ROOM_WORDS) + " " + """big bigger biggest large larger largest small smaller smallest size seat seats chair chairs capacity fit fits sit sits hold holds enough than both same
    building buildings house block floor floors ground where which there here inside near way located find kind type detail details tell show give know see look equipment projector projectors screen people person persons student students teacher teachers group groups us
    we our my me i you your they them someone somebody anyone anybody nobody everybody use uses used using busy occupied taken booked booking bookings happening happen going on happens schedule timetable programme program plan plans planned held hold begin begins
    start starts end ends over finish finished until from between after before at by noon midday hour hours minute minutes half quick quickly right moment currently still already yet again another other others else maybe also just only really actually exactly
    study studying work working sit meet meeting talk practise practice exam exams test seminar lecture lectures class classes lesson lessons event events session sessions be been being is are was were will would could should can may might must do does did has have had having
    and or but so also then please good best better suitable quiet nice all whole entire every each any some many much more most less few long short new old next last first second number code""")) | set(words("monday tuesday wednesday thursday friday saturday sunday january february march april may june july august september october november december"))
_HOW_MANY_ROOMS = re.compile(r"\bhow\s+many\s+(?:rooms|spaces|halls|classrooms)\b")
_FREE = re.compile(r"\b(?:free|available|availability|empty|vacant|unoccupied|unused|idle|unbooked)\b")
_FREE_AND_BUSY = re.compile(r"\bhow\s+many\s+(?:rooms?\s+)?(?:are\s+)?(?:free|in\s+use|booked|taken|busy|occupied)\b.*\b(?:and|or)\s+(?:how\s+many\s+)?(?:rooms?\s+)?(?:are\s+)?(?:not\s+)?(?:free|in\s+use|booked|taken|busy|occupied)\b")
_NOT_FREE = re.compile(r"\b(?:which|what|how\s+many)\s+(?:rooms?|halls?|classrooms?|ones?)\s+(?:(?:are|is)\s+(?:(?:now|currently|still|right\s+now|at\s+the\s+moment)\s+)?not|aren't|isn't)\s+(?:(?:now|currently)\s+)?(?:free|available|empty|vacant)\b")
_BUSY = re.compile(r"\b(?:in\s+use|busy|occupied|booked|taken|full|used)\b")
_SEARCH = re.compile(
    r"\b(?:find|search|need|looking\s+for|look\s+for|suggest|recommend|which|what|any|list|show|get|give|want|available|somewhere)\b"
    r".*\b(?:rooms?|halls?|spaces?|classrooms?|labs?|auditoriums?|(?<!take )(?<!takes )(?<!took )(?<!taking )place|seats)\b|\bwhere\s+(?:can\s+(?:i|we)|(?:i|we)\s+can)\b|\bwhere\s+(?:could|can|would|might|should|do)\b.*\b(?:\d+\s+(?:\w+\s+)?(?:people|students|persons|guests)|\d+\s+of\s+us|(?:class|group|team|party)\s+of\s+\d+)\b"
)
# "Is it free now?", "Which building is it in?", "How many fit in there?", "Is that enough for 20 people?"
_OF_THAT_ROOM = re.compile(r"\b(?:it|that(?=\s+(?:enough|too|free|big|large|small|taken|booked|in|on)\b)|there(?!\s+(?:a|an|any|something|anything|somebody|someone|anybody|anyone|another|one|room|space|enough|wi-?fi)\b)|that\s+room|this\s+one|the\s+room)\b")
_ASKED_OF_A_ROOM = re.compile(r"\b(?:free|empty|available|taken|booked|busy|in\s+use|enough|seats?|chairs?|fit|projector|building|floor|house|block|big(?:ger)?|larger?|small(?:er)?|full|book|reserve|projectors?)\b|^(?:and\s+|so\s+)?(?:who|what|where)(?:'s|\s+is)\s+(?:in\s+|on\s+|happening\s+)?(?:it|there|in\s+(?:it|there)|that\s+room|the\s+room)\b(?:\s+(?:now|today|tomorrow|next|then|at|on|in|the|this|after|before|between|and|to|from|until|morning|afternoon|evening|noon|(?:mon|tues|wednes|thurs|fri|satur|sun)day|am|pm|[\d:.]+))*\W*$")
_OF_THOSE_ROOMS = re.compile(r"^(?:and\s+)?(?:(?:which|what)(?:\s+(?:one|room|of\s+(?:them|those|these)))?(?:\s+is|'s)\s+)?the\s+(biggest|largest|smallest)(?:\s+(?:one|room|of\s+(?:them|those|these)))*\s*\W*$")
_A_QUIET_PLACE = re.compile(r"^(?:is\s+there\s+|(?:i|we)\s+need\s+|any(?:where|\s+place)?\s*|find\s+(?:me|us)\s+)?(?:somewhere|anywhere|a\s+(?:quiet\s+)?place|a\s+(?:quiet\s+)?spot)?\s*to\s+(?:study|sit|work|meet|practi[cs]e|revise)\b")  # "Somewhere to study for two hours now?"
_WHEN_FREE = re.compile(r"\b(?:when|until\s+when|till\s+when|how\s+long|next\s+free|free\s+next|what\s+time)\b")
_ROOM_FACTS = re.compile(r"\b(?:difference\s+between|how\s+many\s+(?:seats|people|students)(?!\s+(?:are|is)\s+in)|capacity|how\s+(?:big|large)|size|seats|(?:has|have|with|got)\s+(?:a\s+)?projector|tell\s+me\s+about|details?|what\s+(?:kind|type)|(?:which|what)\s+(?:building|block|house|floor)|in\s+(?:which|what)\s+(?:hall|wing))\b")
_FITS = re.compile(r"\b(?:fits?|sit|holds?|accommodate|enough\s+(?:seats|room|space|chairs)|(?:big|large)\s+enough|roomier|bigger|smaller|larger)\b")  # "could a class of 110 sit in A101?"
_AFTER_THE_CLASS = re.compile(r"\b(?:free|empty|available)\b.*\bafter\s+(?:the|this|that)\s+(?:class|lesson|lecture|course|booking|event|meeting|seminar)\b")
_THEN_IT_ASKS = re.compile(r"(?:[.!;,]\s+|\s+)(?:(?:and|so|but)\s+)?(?=(?:is|are|can|could|may|which|what|where|when|until\s+when)\b)", re.IGNORECASE)
_IF_NOT = re.compile(r"[\s,.;?!]*\b(?:and\s+|or\s+)?(?:if\s+(?:not|so\s+not|(?:it|that)(?:\s+is|'s)\s+not|(?:it|that)\s+(?:isn't|doesn't|is\s+(?:taken|booked|too\s+small)))|otherwise)\b[\s,]*(?:then\s+)?(?:which|what|where|is\s+there|any|do\s+you\s+have|can|who|(?:please\s+)?(?:give|show|find|suggest|tell))\b(?P<rest>[^?]*)", re.IGNORECASE)
_AS_LARGE = re.compile(r"\b(?:(?:that|this|the\s+same|its)\s+size|(?:as|just\s+as)\s+(?:big|large)|or\s+(?:larger|bigger))\b")
_IT_AND_ANOTHER = re.compile(r"\b(?:it|that\s+room|this\s+one|that\s+one)\b.*\b(?:than|as)\b")
_AFTER_LARGEST = frozenset("crowd crowds group groups audience audiences class classes number numbers party parties team teams one ones is are of in on at we you i that which to with for and or there here now available capacity spaces space places place auditorium auditoriums theatre theater".split())
_THE_EXTREME = re.compile(r"(?<!which )(?<!what )\b(?:is|are)\s+(?:the|our)\s+(biggest|largest|smallest)\s+(?:rooms?|halls?|classrooms?|one)\b")
_CAN_USE = re.compile(r"\b(?:(?:i|we)\s+(?:can|could|may)|(?:can|could|may)\s+(?:i|we))\s+(?:have|use|get|take|go\s+(?:in)?to|sit\s+in)\b(?=.*\b(?:now|immediately|at\s+once|right\s+away|at\s+the\s+moment)\b)")
_NEXT_THERE = re.compile(r"\b(?:anything|something|a\s+class)\s+(?:else\s+)?(?:after|later|on\s+after)\b|\b(?:what(?:'s|\s+is)?|which|who(?:'s|\s+is)?|show)\b[^?]*\bnext\b(?!\s+(?:to|week|month|year|(?:mon|tues|wednes|thurs|fri|satur|sun)day))|\bnext\s+(?:class|lecture|lesson|booking|event)\b")  # "What is the next class in B20?"
_WITH_PROJECTOR = re.compile(r"\bwith\s+(?:a\s+|the\s+)?projector\b")
_MAY_I = re.compile(r".*?\b(?:can|could|would|will|may|shall|should|do|to)\s+(?:(?:you|i|we)\s+)?(?:please\s+)?")
_CANNOT = re.compile(r"^(?:please\s+)?(?:close|open(?!\s+(?:repairs?|tickets?|work|faults?)\b)|reopen|lock|unlock|acknowledge|resolve|delete|remove|rename|add|create|edit|change|move|send|invite|approve)\b")
_GREETING = re.compile(r"^(?:hi|hello|hey|good\s+\w+|thanks?(?:\s+you)?|help|what\s+can\s+(?:you|i)\s+(?:do|ask|say)(?!\s+(?:on|at|in|with\s+my|if|when|after|before|during|between|there|next|this|tomorrow|today|tonight)\b)|how\s+does\s+this\s+work)\b[\s\w]*[.!?]*$")
_EXTREME = re.compile(r"\b(biggest|largest|smallest|(?<!do )(?<!did )(?<!does )(?<!are )(?<!for )most\s+(?:seats|people|students)|fewest\s+seats)\b")
_TIMETABLE = re.compile(r"\b(?:what|which|who|timetable|schedule|classes|class|lectures?|happening|going\s+on|programme|program|on|bookings?)\b")
_IS_IT_OPEN = re.compile(r"^(?:and\s+)?(?:is|are|will)\s+(?:the|our|your)\s+(?:(?!class|lecture|lesson|seminar|booking|event)\w+\s+){1,4}(?:be\s+)?(?:open|closed|shut)\b")  # "Is the swimming pool open on Sunday?" asks for no classes
_HOLIDAY = re.compile(r"\b(?:holidays?|days?\s+off|vacations?|chh?utti)\b|\bno\s+classes\b|\bdays?\s+without\s+classes\b")
_CLAIMS_A_CHANGE = re.compile(
    # "I recommend checking with the office" and "I have not booked it" claim nothing
    r"\b(?:i|we)(?:'ve|'ll|\s+have|\s+will)?\s+(?!(?:\w+\s+)?(?:recommend|suggest|advise|not|never|cannot|can't|don't|didn't|do|did)\b)(?:\w+\s+){0,2}?(?:book|reserv|releas|cancel|creat|open|report|log|switch|turn|assign|notif|sen[dt]|schedul|updat|chang|check|mov|add|delet|clos)\w*"
    r"|\b(?:has|have)\s+(?:now\s+|just\s+)?been\s+(?:\w+\s+)?(?:booked|reserved|released|cancelled|canceled|created|opened|reported|logged|switched|turned|assigned|notified|sent|scheduled|updated|changed|moved|added|deleted|closed)"
    # not "only if the request is made within the first 15 days"
    r"|(?<!\bif the )(?<!\bif a )(?<!\bif your )(?<!\bwhen the )(?<!\bwhen a )(?<!\bonce the )(?<!\bonce a )(?<!\bunless the )(?<!\bunless a )(?<!\bafter the )(?<!\buntil the )"
    r"\b(?:booking|reservation|ticket|request|release|cancellation)\s+(?:is\s+|was\s+)?(?:confirmed|created|made|done|complete|successful|cancelled|opened)(?!\s+(?:within|before|by|at\s+least|in\s+the\s+first)\b)"
    r"|\b(?:(?:was|were|is|are|been|now)\s+)?success\w*\s+(?:booked|reserved|released|cancelled|canceled|created|reported|sent|scheduled|updated|changed|moved|added|deleted|closed)"
    r"|\b(?:booked|reserved|released|cancelled|canceled|created|reported|sent|scheduled|updated|changed|moved|added|deleted|closed)\s+(?:\w+\s+){0,2}?successfully\b"
    r"|\byour\s+[^.?!]{0,60}?\b(?:was|were)\s+(?:booked|reserved|released|cancelled|canceled|created|reported|scheduled|updated|changed|moved|deleted|closed)"
    r"|\b(?:is|are)\s+now\s+(?:booked|reserved|released|cancelled|closed|yours)\b",
    re.IGNORECASE,
)
_IF_IT_WAS = re.compile(r"\b(?:if|whether|once|until)\s+(?:(?!and\b|then\b|i\b|we\b)\w+\s+){1,5}(?:has|have)\s+been\s+\w+", re.IGNORECASE)


def _claims_a_change(text: str) -> bool:
    """ "The room has been booked", and not "you can see there whether your umbrella has been reported"."""
    return bool(_CLAIMS_A_CHANGE.search(_IF_IT_WAS.sub(" ", text)))


def scrub_personal_data(text: str) -> Tuple[str, int]:
    """The text without e-mail addresses, phone numbers and card or identity numbers, and how many there were."""
    cleaned, removed = str(text or ""), 0
    for pattern, token in (
        (SanitizedETLWorker.EMAIL_RE, "[REDACTED_EMAIL]"), (_CARD, "[REDACTED_CARD]"), (SanitizedETLWorker.AADHAAR_RE, "[REDACTED_AADHAAR]"),
        (SanitizedETLWorker.PHONE_RE, "[REDACTED_PHONE]"), (_PHONE_INDIA, "[REDACTED_PHONE]"), (_PHONE_ANY, "[REDACTED_PHONE]"), (_PAN, "[REDACTED_PAN]"),
    ):
        cleaned, count = pattern.subn(token, cleaned)
        removed += count
    return cleaned.strip(), removed


def remembered_as(tenant_id: str, email: Optional[str], role: str) -> Optional[str]:
    """
    Under which name the last sentences of a person are found again: not who, only whether it is the same one as before. Somebody
    whose role or rights have changed since then is not the same one: what they were told before must not come up again.
    """
    return hashlib.sha256(f"{tenant_id}:{email}:{role}:{sorted(current_rights().items())}".encode()).hexdigest()[:16] if email else None


_IS_ANYTHING_ON = re.compile(r"\b(?:an?|any)\s+(?:\w+\s+)?(?:class|lesson|lecture|event|booking|meeting|seminar)\b|\b(?:anything|something|anybody|anyone|somebody|someone)\b")


def _yes_or_no(question: str, answer: str) -> str:
    """ "Is a class going on in K12?" gets "No, K12 is free now", because a language model that says it in another language began with "Yes, it is free"."""
    if not re.match(r"(?:so\s+|and\s+)?(?:is|are)\s+(?!there\s+(?:a\s+)?projector)", question):
        return answer
    free, taken = (re.match(rf"(?:{state})\b", answer) for state in (r"[\w-]+ is free|Nothing is booked", r"(?!Nothing\b)[\w-]+ is (?:in use|booked|taken)|In [\w-]+ on"))
    asks_free, asks_taken = _FREE.search(question), _BUSY.search(question) or _IS_ANYTHING_ON.search(question)
    if bool(free) == bool(taken) or bool(asks_free) == bool(asks_taken) or re.search(r"\b(?:not|n't|or|until|when|how|always|ever|never|usually)\b", question):
        return answer
    return f"{'Yes' if bool(free) == bool(asks_free) else 'No'}, {answer[:1].lower() + answer[1:] if answer.startswith(('Nothing', 'In ')) else answer}"


def answered_from(sources: List[str]) -> str:
    """What is written down instead of an answer out of a document. Documents are encrypted, so their text stands nowhere else."""
    return f"Answered from {'; '.join(sources)}."


def without_text(traces: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The same for the tools: a model may have put a sentence of the document into a question."""
    return [{**t, "args": {}} for t in traces]


def _some(items: List[str], more: str = "more") -> str:
    """The first few, and how many are left out."""
    return ", ".join(items[:SHOWN]) + (f" and {len(items) - SHOWN} {more}" if len(items) > SHOWN else "")


def _count(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


@dataclass
class Answer:
    text: str
    tool: str = "answer"
    intent: str = "COPILOT_DELEGATED"  # what the voice screen calls it
    args: Dict[str, Any] = field(default_factory=dict)
    changed: bool = False
    ui_action: Optional[Dict[str, Any]] = None
    waiting: bool = False  # something is missing; the next message can supply it
    may_reword: bool = False  # a summary a cloud model may put into its own words
    more_tools: List[Dict[str, Any]] = field(default_factory=list)
    refused: bool = False
    private: bool = False  # about attendance: neither the question nor the answer is kept, and no cloud model sees them
    sources: List[str] = field(default_factory=list)  # documents the answer is from
    suggestion: str = ""  # an instruction the person can give by pressing it
    remember: Any = None  # with `private`: what the next message completes, encrypted


@dataclass
class Asked:
    """One question or instruction: who asks, and what was said. Messages after the first complete it."""

    tenant_id: str
    role: str
    email: Optional[str]
    org: Dict[str, Any]
    now: datetime  # campus time
    said: List[str]  # as typed
    here: Optional[Dict[str, Any]] = None  # the room selected on the screen, or the one of the door tablet
    at_door: bool = False
    door_tablet: bool = False
    confirmed: Any = None  # what the person has just said yes to
    like_times: Tuple[str, ...] = ()  # rooms of this campus with numbers like 3-17, which could also be "from 3 to 17"

    def __post_init__(self) -> None:
        self.texts = [reading.rooms_like_times(reading.plain(s), self.like_times) for s in self.said]
        self.text = self.texts[0]


class Rooms:
    """Finds the rooms and buildings of one institution in a sentence."""

    _SPOKEN_TYPES = (("lecture hall", "lh"), ("seminar hall", "sh"), ("wet lab", "wet"), ("server room", "srv"), ("classroom", "cr"), ("lab", "lab"))
    _USUAL_PREFIXES = frozenset(("lh", "sh", "lab", "wet", "srv", "wh", "cr", "ap", "sr", "mr", "rm", "tr", "aud", "lib"))
    _PLACE = re.compile(r"\b(?:hall|room|lab|laboratory|block|building|wing|auditorium|library|theatre|studio|office|canteen|gym|court|annexe?|tower)\b")
    _NOT_A_PLACE = frozenset((
        "early", "now", "please", "it", "this", "here", "today", "projector", "ac", "hall", "space", "lab", "room", "all", "maintenance", "repair",
        "cleaning", "use", "class", "me", "my", "our", "them", "av", "a/v", "tech", "tech team", "maintenance team", "facilities", "staff", "team",
        "work", "work order", "ticket", "prep", "a/v prep", "av prep", "seminar", "seminar hall", "lecture hall", "thanks", "thank you", "ok", "okay",
        "got it", "appreciate it", "cheers", "a room", "one",
    ))

    def __init__(self, store: OmniSpaceStore, tenant_id: str) -> None:
        self.all = [s for s in store.spaces.values() if s["tenant_id"] == tenant_id]
        self.buildings = [b for b in store.buildings.values() if b.get("tenant_id") == tenant_id]
        self.by_code: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        self.by_name: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for s in self.all:
            self.by_code[re.sub(r"[^a-z0-9]", "", s["code"].lower())].append(s)
            self.by_name[" ".join(re.findall(r"[a-z0-9]+", s["name"].lower()))].append(s)
            if s.get("number"):  # the 101 of C-101 and D-101
                self.by_code[re.sub(r"[^a-z0-9]", "", s["number"].lower())].append(s)

    def like_times(self) -> Tuple[str, ...]:
        return tuple(s["code"].lower() for s in self.all if re.fullmatch(r"\d{1,2}-\d{2,3}[A-Za-z]?", s["code"]) and len(self.by_code[s["code"].lower().replace("-", "")]) == 1)

    @property
    def example(self) -> Optional[str]:
        """A room to use in an example: an ordinary one of this institution."""
        usual = sorted(("lab" in s["type"], s["code"]) for s in self.all if s.get("status", "ACTIVE") == "ACTIVE" and s["type"] not in HARD_EXCLUDED_SPACE_TYPES)
        return usual[0][1] if usual else None

    def such_as(self) -> str:
        return f", for example {self.example}" if self.example else ""

    def named(self, text: str, names_too: bool = True) -> List[Dict[str, Any]]:
        """The rooms whose whole code or whole name is in the text. 'A1011' does not name A101."""
        return [room for _, _, room in self._found(reading.spoken_codes(text), names_too)]

    def _found(self, spoken: str, names_too: bool = True) -> List[Tuple[int, int, Dict[str, Any]]]:
        words = [(m.start(), m.end(), m.group()) for m in re.finditer(r"[a-z0-9]+", spoken)]
        found: List[Tuple[int, int, Dict[str, Any]]] = []
        homes: Optional[set[str]] = None
        counts = reading.counts(spoken)
        for i, (begin, _, _) in enumerate(words):
            if any(start <= begin < stop for start, stop in counts):
                continue
            for j in range(i, min(i + 8, len(words))):
                end = words[j][1]
                if j > i and not re.fullmatch(r"[\s.-]{1,3}", spoken[words[j - 1][1]:words[j][0]]):
                    break
                if re.match(r"-[a-z0-9]{1,2}\b", spoken[end:]) or re.search(r"\b[a-z0-9]{1,2}-$", spoken[:begin]):
                    continue  # part of a longer code
                parts = [w for _, _, w in words[i:j + 1]]
                rooms = self.by_code.get("".join(parts), []) if len(parts) <= 4 else []
                if not rooms and names_too:
                    rooms = self.by_name.get(" ".join(parts), [])
                if len(rooms) > 1:  # '101 in block d'
                    homes = {b["building_id"] for b in self.building_named(spoken)[0]} if homes is None else homes
                    rooms = [r for r in rooms if r["building_id"] in homes] or rooms
                found += [(begin, end, room) for room in rooms]
        whole = [f for f in found if not any((o[0], o[1]) != (f[0], f[1]) and o[0] <= f[0] and f[1] <= o[1] for o in found)]
        return [f for n, f in enumerate(whole) if f[2]["space_id"] not in {o[2]["space_id"] for o in whole[:n]}]

    @staticmethod
    def which_of(named: List[Dict[str, Any]]) -> Optional[str]:
        """The question when one number was said, and rooms in several buildings have it."""
        numbers = {r.get("number") for r in named}
        if len(named) < 2 or len(numbers) > 1 or None in numbers:
            return None
        more = " or others" if len(named) > SHOWN else ""
        return f"There is a {named[0]['number']} in more than one building. Please say it again with one of them: {' or '.join(r['code'] for r in named[:SHOWN])}{more}."

    def without(self, text: str) -> str:
        """The text with the named rooms cut out."""
        spoken = reading.spoken_codes(text)
        for begin, end, _ in sorted(self._found(spoken), key=lambda f: -f[0]):
            spoken = f"{re.sub(r'(?:in |at )?(?:the )?(?:room )?$', '', spoken[:begin])} {spoken[end:]}"
        return spoken

    def unknown(self, text: str) -> List[str]:
        """Codes in the text that look like rooms here but are not."""
        known = {code for code in self.by_code}
        prefixes = {re.match(r"[a-z]*", code).group() for code in known}  # type: ignore[union-attr]
        spoken = self.without(text)
        return [c.replace("-", "").upper() if c.replace("-", "") in text else c.upper()
                for c in reading.code_like(spoken) if c.partition("-")[0] in prefixes or not self.named(text)]

    def by_number(self, text: str) -> Optional[Dict[str, Any]]:
        """For directions: a room code heard badly ('village 204'), when only one room has that number and no other kind of room was said."""
        spoken = reading.spoken_codes(text)
        prefixes = self._USUAL_PREFIXES | {m.group(1).lower() for s in self.all for m in [re.match(r"([a-zA-Z]+)[-\s]*\d", s["code"])] if m}
        for m in re.finditer(r"(?<![a-z0-9])([a-z]{1,4}[-\s]*)?(\d{3})\b", spoken):
            matches = [s for s in self.all if re.search(rf"(?:^|[-\s]){m.group(2)}$", s["code"])]
            if len(matches) != 1:
                continue
            letters = re.match(r"[a-z]*", matches[0]["code"].lower()).group()  # type: ignore[union-attr]
            said = re.sub(r"[-\s]+$", "", m.group(1) or "")
            attached = said and m.group(1) == said  # 'a401' was written as one word, so it is another code
            if said and said != letters and (attached or said in prefixes or "-" in m.group(1) or (len(said) in (2, 3) and not re.search(r"[aeiou]", said))):
                continue
            before = re.sub(r"(?:\s+(?:room|number|no\.?|#))+$", "", spoken[:m.start(2)].strip()).strip()
            if not any(before.endswith(kind) and prefix != letters for kind, prefix in self._SPOKEN_TYPES):
                return matches[0]
        return None

    # ---- Is one single place meant? ----
    @staticmethod
    def destination(text: str) -> Optional[str]:
        """The words after 'in', 'release' or 'check in to': where the change should happen."""
        if re.search(r"\b(?:check[\s-]*in|check\s+into|checking\s+in|claim|occupy)\b", text):
            patterns = (
                r"(?:check[\s-]*in(?:\s+(?:to|at|for|in))?|check\s+into|checking\s+in(?:\s+(?:to|at|for))?|claim(?:\s+room)?|occupy)\s+([^\n]{1,160})",
                r"^([a-z]{1,4}[-\s]*\d{2,4})\b",
            )
        elif re.search(r"\bfind\b", text):
            patterns = (
                r"\bprep(?:are)?\s+(?:the\s+)?([^\n]{1,160})",
                r"\b(?:work\s+orders?|tickets?|maintenance|a/?v\s*prep|assign(?:\s+(?:a|the))?(?:\s+(?:work\s+order|ticket|maintenance|a/?v\s*prep|prep))?)\s+(?:in|for|at|to)\s+(?:the\s+)?([^\n]{1,160})",
            )
        else:
            patterns = (r"\b(?:release|prep(?:are)?)\s+(?:the\s+)?([^\n]{1,160})", r"\b(?:in|for|at|to)\s+(?:the\s+)?([^\n]{1,160})")
        for pattern in patterns:
            m = re.search(pattern, text)
            if m:
                words = re.sub(r"[?.!,]+$", "", m.group(1)).strip()
                if words and words not in ("this room", "this space", "here", "current room", "the room", "room", "me"):
                    return words
        return None

    def other_place(self, words: Optional[str]) -> Optional[str]:
        """What is left of these words when 'this room', politeness, teams and counts are taken away: the name of some place, or None."""
        s = (words or "").strip().lower()
        s = re.sub(
            r"\b(?:(?:or|and)\s+)?(?:this\s+room|this\s+space|selected\s+room|current\s+room|the\s+room|here|there|now|today|early|please|thank\s+you(?:\s+(?:so|very)\s+much)?"
            r"|thanks(?:\s+a\s+lot)?|ok|okay|got\s+it|appreciate\s+it|cheers)\b", " ", s)
        s = re.sub(r"\b\d+\s*(?:attendees|people|persons?|seats?|students?|minutes?|mins?|hours?|hrs?)\b", " ", s)
        s = re.sub(r"\b(?:(?:a/?v|av|maintenance|facilities|it|support|tech)\s+)+team\b", " ", s)
        s = re.sub(r"\s+", " ", re.sub(r"[?.!,;:]+", " ", s)).strip()
        for _ in range(4):
            s = re.sub(r"\s*\b(?:or|and|in|at|for|to|of)$", "", re.sub(r"^(?:the|a|an|in|at|for|to|of|or|and)\b\s*", "", s)).strip()
        return s if s and s not in self._NOT_A_PLACE else None

    def names_a_second_place(self, text: str, room: Optional[Dict[str, Any]]) -> bool:
        """'SH-203 or North Hall', 'this room. Or North Hall', 'LH-204 128': more than one place, or a badly heard one."""
        spoken = reading.spoken_codes(text)
        found = self._found(spoken)
        for begin, end, _ in found:
            if reading.room_numbers(re.match(r"[\s,]*(?:(?:or|and)\s+)?\d*\w*(?:\s+\w+)?", spoken[end:]).group()) or re.search(r"\b\d{2,4}[\s,]+$", spoken[:begin]):  # type: ignore[union-attr]
                return True
        spoken = self.destination(spoken) or spoken
        for name in (b["name"].lower() for b in self.buildings):
            spoken = spoken.replace(name, " ")
        parts = re.split(r"(\s*[,;/.!?—]+\s*(?:or|and|vs\.?|versus)\b\s*|\s+\b(?:or|and|vs\.?|versus)\b\s+|\s*[,;/]\s*|\s*[.!?—]+\s+)", spoken)
        clauses = [(parts[i - 1] if i else "", parts[i]) for i in range(0, len(parts), 2) if parts[i].strip(" .!?,;")]
        if len(clauses) < 2 or not (room or reading.THIS_ROOM.search(spoken)):
            return False
        joined_by_or = any(re.search(r"\b(?:or|vs|versus)\b", joint) for joint, _ in clauses)
        kinds = set()
        for joint, clause in clauses:
            if self._found(clause):
                kinds.add("named")
                continue
            if reading.THIS_ROOM.search(clause):
                kinds.add("here")
            words = self.other_place(self.destination(clause) or clause)
            if not words or re.search(r"\b(?:is|are|has|have|was|were|does|send|come)\b", words):
                continue
            if re.search(r"\b(?:or|vs|versus)\b", joint) or self._PLACE.search(words) or reading.code_like(words):
                return True
        return joined_by_or and kinds == {"named", "here"}

    def whole_names(self, text: str) -> List[Dict[str, Any]]:
        """The buildings whose whole name is in the sentence. 'Pool Block' is not also the 'Pool'."""
        found = [(m.start(), m.end(), b) for b in self.buildings for m in [re.search(rf"\b{re.escape(b['name'].strip().lower())}\b", text)] if m]
        return [b for begin, end, b in found if not any(o[0] <= begin and end <= o[1] and o[1] - o[0] > end - begin for o in found)]

    def building_named(self, text: str) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        """The buildings a sentence names, by their name or by one word only they have, or the name of one that does not exist."""
        exact = self.whole_names(text)
        if exact:
            return exact, None
        small_words = {"in", "at", "is", "to", "on", "of", "my", "by", "or"}
        for m in re.finditer(r"\b(?=((?:block|building|wing|tower)\s+[a-z0-9]{1,2}|[a-z0-9]{1,2}\s+(?:block|building|wing|tower))\b)\w+", text):
            words = m.group(1).split()  # 'block c', 'c block'
            if not small_words & set(words) and words[0] != "a":
                named = [b for b in self.buildings if set(words) <= set(re.findall(r"[a-z0-9]+", b["name"].lower()))]
                return named, None if named else m.group(1)
        general = {"block", "building", "campus", "academic", "wing", "main", "center", "centre", "tower", "annex", "annexe", "house", "hall", "department", "college", "university"}
        found = [
            b for b in self.buildings
            if any(len(w) >= 4 and w not in general and re.search(rf"\b{w}\b", text) and a_name_of_its_own(w, b["name"]) for w in re.findall(r"[a-z0-9]+", b["name"].lower()))
        ]
        m = None if found else re.search(r"\b(?:in|at|inside|of)\s+(?:the\s+)?((?:[a-z0-9]+\s+){0,2}(?:block|building|wing|tower|annexe?))\b", text)
        return found, m.group(1) if m else None


class AICopilotAgent:
    """
    Answers one sentence. How open questions are answered is the institution's choice (ai_copilot_mode):
    - LOCAL_BUILT_IN: only the code below
    - LOCAL_LLM: open questions also go to the model on this server (LOCAL_LLM_URL)
    - GEMINI_FREE_API, OPENAI_API, ANTHROPIC_API: open questions also go to that service, if the server has a key and the institution is not on-premise
    Another of them may stand in if the admin named it as well (ai_stand_in), see backend/ai_models.py.
    - COPILOT_DISABLED: no chat at all
    """

    def __init__(
        self,
        store: OmniSpaceStore,
        rbac: RBACEnforcer,
        scheduler: PriorityPreemptionScheduler,
        telemetry: TelemetryAndGhostRoomEngine,
        assets_wo: AssetAndWorkOrderEngine,
        hoarding: SpaceHoardingBroker,
        right_sizing: PredictiveRightSizingEngine,
        bms: SafeguardedBMSController,
    ) -> None:
        self.store = store
        self.rbac = rbac
        self.scheduler = scheduler
        self.telemetry = telemetry
        self.assets_wo = assets_wo
        self.hoarding = hoarding
        self.right_sizing = right_sizing
        self.bms = bms
        self.changes_inside: Callable[[str, str, str], Any] = lambda tenant_id, text, role: None  # set in backend/deps.py
        self.attendance: Any = None  # backend/attendance_assistant.py
        self.knowledge: Optional[Knowledge] = None
        self.operations: Any = None  # backend/operations_agent.py
        self.year: Any = None  # backend/year.py
        self.elsewhere: Any = None  # backend/assistant_elsewhere.py
        self.models = AiModels(store)
        # Set in backend/deps.py to the regular round, which also tells the office what was freed
        self.free_empty_rooms: Callable[[str], List[Dict[str, Any]]] = lambda tenant: self.telemetry.run_ghost_room_evaluation(tenant)["evaluated_ghosts"]
        self.recognise_task: Callable[[str], str] = lambda _text: ""  # which task of several steps a sentence asks for (backend/supervisor.py)

    def chat(self, tenant_id: str, role: str, prompt: str, **who_and_where: Any) -> Dict[str, Any]:
        """A typed question. The institution can switch this off; see reply() for the rest."""
        if self.store._assert_tenant(tenant_id).get("ai_copilot_mode") == "COPILOT_DISABLED":
            raise CopilotDisabledError("The assistant is switched off for this institution. Everything else works as usual.")
        return self.reply(tenant_id, role, prompt, **who_and_where)

    def reply(
        self,
        tenant_id: str,
        role: str,
        prompt: str,
        email: Optional[str] = None,
        space_id: Optional[str] = None,
        at_door: bool = False,
        only_read: bool = False,
        door_tablet: bool = False,
        on_screen: Callable[[str], bool] = lambda _path: True,
        confirms: Optional[str] = None,
        elsewhere: bool = False,
    ) -> Dict[str, Any]:
        """
        `elsewhere`: it was asked in another branch and named this one (backend/assistant_elsewhere.py).
        `space_id` is the room selected on the screen ("this room"), or with `at_door` the room of the door
        tablet, which is meant when no room is named. `door_tablet`: anybody passing by is asking, so only
        that room and the way to others. `on_screen` tells whether this person could make a change at the
        given address of the app. `confirms`: a Yes button was pressed, the one that came with the question of this name.
        """
        if len(prompt) > MAX_DESCRIPTION:
            raise ValueError(f"Please use at most {MAX_DESCRIPTION} characters.")
        org = self.store._assert_tenant(tenant_id)
        if self.elsewhere and not (elsewhere or at_door or door_tablet or confirms):
            found = self.elsewhere.answer(tenant_id, role, prompt, email)
            if found:
                return found
        mode = org.get("ai_copilot_mode", "LOCAL_BUILT_IN")
        as_said = prompt
        prompt, _ = scrub_personal_data(prompt)
        here = self.store.spaces.get(space_id or "")
        person = remembered_as(tenant_id, email, role)
        asked = Asked(
            tenant_id, role, email, org, utc_now().astimezone(campus_timezone(org)), [prompt],
            here if here and here["tenant_id"] == tenant_id else None, at_door, door_tablet, like_times=Rooms(self.store, tenant_id).like_times(),
        )
        allowed, student_named, going_on = "ALLOWED", None, ""
        unfinished, draft = self._unfinished(tenant_id, person), None
        if confirms and not (isinstance(unfinished, dict) and unfinished.get("name") == confirms):
            raise ConflictError("This question is not open any more, so nothing was changed. Please say again what you want.")
        if isinstance(unfinished, dict) and "confirm" in unfinished:
            asked.confirmed = unfinished["confirm"] if reading.CLEAR_YES.match(asked.text) else None
            unfinished = unfinished["said"] if asked.confirmed else None
        elif isinstance(unfinished, dict):  # in the middle of taking attendance, or a sentence that is not complete yet
            draft = unfinished
            unfinished = draft.pop("said", None)
        try:
            answer = self.attendance.answer(asked, as_said, draft, only_read, on_screen) if self.attendance and not at_door else None
            if answer and answer.refused and answer.text.startswith("Attendance is switched off") and not door_tablet and self._in_documents(asked, asked.text, one_word=True):
                answer = None  # nobody takes attendance here, but "how often must I be in class" can stand in the documents
            if answer is None:
                going_on = "" if at_door or unfinished or asked.confirmed or in_english(prompt) else self._going_on(asked, person) or ""
                other = None if at_door or asked.confirmed else in_english(prompt) or (None if self.models.order(asked.org)[:1] == ["local"] else a_booking(prompt)) or going_on
                unclear = None if at_door or asked.confirmed or other else what_is_unclear(prompt)
                in_other_words = self._in_other_words(asked, other, on_screen) if other and not unclear else None
                answer = Answer(unclear, "other_language") if unclear else in_other_words or self._answer(asked, unfinished, only_read, on_screen)
                student_named = bool(self.attendance and self.attendance.names_a_student(asked, as_said))
                if not door_tablet and not student_named:
                    meant = replace(asked, said=[going_on], confirmed=None) if in_other_words and going_on else asked  # "And in the Barn House?" alone would be about no room
                    answer = self._from_documents_or_model(meant, answer, on_screen)
        except PermissionDeniedError as exc:
            answer, allowed = Answer(str(exc), "access_check", "RBAC_DENIED"), "DENIED"
        except (ValueError, ConflictError) as exc:  # the same plain sentence the screen would show
            answer = Answer(str(exc))

        if answer.refused:
            allowed = "DENIED"
        if student_named is None and not answer.private and not draft:
            student_named = bool(self.attendance and self.attendance.names_a_student(asked, as_said))
        private = answer.private or bool(draft) or bool(student_named)
        traces = [{"tool": answer.tool, "args": answer.args, "rbac_status": allowed}, *answer.more_tools]
        provider, model = ("local_llm", answer.args["model"]) if answer.tool == "local_model" else ("local_built_in", "deterministic_rbac_v1")
        outside = not door_tablet and not private and bool(self.models.outside(org))
        if outside and answer.tool == "help" and not self._may_go_outside(tenant_id, as_said):
            answer.text += f" Your question was not sent to {SERVICES[self.models.outside(org)[0]].title}, because it may be about a person. Only questions about rooms in everyday words are."
        elif outside and (answer.tool == "help" or answer.may_reword and self._may_go_outside(tenant_id, as_said)):
            reply, service, model_used, error = self._ask_outside(org, role, prompt, answer.text if answer.may_reword else None)
            new_numbers = set(re.findall(r"\d+", reply or "")) - set(re.findall(r"\d+", answer.text)) if answer.may_reword else set()
            if reply and not _claims_a_change(reply) and not new_numbers:
                answer.text, provider, model = reply, service, model_used
                traces.append({
                    "tool": "cloud_wording" if answer.may_reword else "cloud_answer",
                    "args": {"model": model_used, "zero_pii": True}, "rbac_status": "ALLOWED",
                })
            elif not answer.may_reword and "local" in self.models.order(org)[1:] and (own := self._ask_local_model(asked, on_screen)):
                answer, provider, model = own, "local_llm", own.args["model"]
                traces = [{"tool": own.tool, "args": own.args, "rbac_status": allowed}, *own.more_tools]
            elif not answer.may_reword:
                answer.text = f"{SERVICES[service].title} is temporarily unavailable. {answer.text}"
                traces.append({"tool": "cloud_answer", "args": {"model": model_used, "error": error or "answer not usable"}, "rbac_status": "FALLBACK"})

        name = f"q-{uuid.uuid4().hex[:12]}" if answer.waiting and "confirm" in answer.args else None
        record = {
            "timestamp": iso_now(),
            "tenant_id": tenant_id,
            "role": role,
            "person": person,  # not who, only whether it is the same one as before
            "ai_copilot_mode": mode,
            "llm_provider": provider,
            "llm_model": model,
            "prompt": prompt,
            "tool_traces": traces,
            "response": answer.text,
        }
        # People write names and illnesses into a question, so its words are kept only encrypted, for the few minutes in which the next message may refer to them.
        if answer.waiting and not answer.private:
            answer.remember = self._seal(tenant_id, {"said": asked.said, **({"confirm": answer.args["confirm"], "name": name} if name else {})})
        kept = {**record, "prompt": NOT_READABLE, "response": NOT_READABLE, "tool_traces": without_text(traces), "waiting": answer.remember, "words": None}
        if private:
            kept.update(prompt=ABOUT_ATTENDANCE, response=ABOUT_ATTENDANCE, tool_traces=[{"tool": answer.tool, "args": {}, "rbac_status": allowed}])
        else:
            a_room = Rooms(self.store, tenant_id).named(reading.plain(answer.text)) if answer.sources else []  # "in T04", from a document: "And how many people fit in it?" may follow
            kept["words"] = self._seal(tenant_id, {"prompt": prompt, **({"meant": going_on} if going_on else {}), **({"room": a_room[0]["code"]} if len(a_room) == 1 else {}), "response": answered_from(answer.sources) if answer.sources else answer.text})
        self.store.copilot_audit.insert(0, kept)
        return {
            **record, "private": private, "intent": answer.intent, "changed": answer.changed, "ui_action": answer.ui_action,
            "confirms": name, "sources": answer.sources, "suggestion": answer.suggestion, "needs_answer": answer.waiting, "refused": allowed == "DENIED",
        }

    def _unfinished(self, tenant_id: str, person: Optional[str]) -> Any:
        """What this person said last, if the assistant answered with a question a few minutes ago. About attendance: a dict, encrypted."""
        if person is None:
            return None
        last = next((r for r in self.store.copilot_audit if r["tenant_id"] == tenant_id and r.get("person") == person), None)
        fresh = last and utc_now() - parse_iso(last["timestamp"]) < REMEMBERED
        return self._open(tenant_id, last["waiting"]) if last and fresh and last.get("waiting") else None

    def _seal(self, tenant_id: str, content: Dict[str, Any]) -> Any:
        """Encrypted with the key of the institution. Without one, in a test say, nothing is kept."""
        return self.attendance.seal(tenant_id, content) if self.attendance else None

    def _open(self, tenant_id: str, sealed: Any) -> Dict[str, Any]:
        return self.attendance.open(tenant_id, sealed) if self.attendance and sealed else {}

    # ------------------------------------------------------------------
    # What to do with a sentence
    # ------------------------------------------------------------------
    def _answer(self, a: Asked, unfinished: Optional[List[str]], only_read: bool, on_screen: Callable[[str], bool]) -> Answer:
        rooms = Rooms(self.store, a.tenant_id)
        task = "" if a.at_door or a.door_tablet or a.confirmed else self.recognise_task(a.said[0])
        if task and on_screen("/api/v1/tasks/") and a.role in ("CENTRAL_ADMIN", "FACILITY_MANAGER"):
            return self._offer_task(a, task)
        inside = None if a.at_door or a.door_tablet or a.confirmed or not on_screen("/api/v1/interiors/") else self.changes_inside(a.tenant_id, a.said[0], a.role)
        if inside:  # "put our logo over the entrance": a draft in 3D, see backend/interior_words.py
            return Answer(inside[0], "change_3d", ui_action=inside[1])
        change = reading.asked_change(a.text)
        question = reading.is_question(a.text)
        if reading.ONLY_STOP.match(a.text) or (
            not question and reading.is_refused(a.text) and (reading.asks_for_change(a.text) or re.search(r"\b(?:open|show|go|directions?|navigate)\b", a.text))
        ):
            return Answer(NOTHING_CHANGED, "nothing_changed", "CANCELLED_ACTION")
        if unfinished and not change and not question and (a.confirmed or self._adds_something(a, rooms)):
            a.said = list(unfinished) if a.confirmed else [*unfinished, *a.said]  # a yes only confirms, it adds nothing
            a.__post_init__()
            change = reading.asked_change(a.text)
        if a.door_tablet and not self._is_for_this_door(a, rooms, None if question else change):
            return Answer("At this door you can check in, release this room, report a fault, ask what is on here or ask the way to another room.")
        if not change or question:
            return self._answer_question(a, rooms, change)
        if len(reading.kinds_of_change(a.text)) > 1 and change in ("release", "check_in", "ticket", "energy", "ghost_scan"):
            return Answer("These are two things in one sentence, so nothing was changed. Please say one at a time.", "nothing_changed", "READ_ONLY_GUARD")
        if reading.SECOND_THOUGHT.search(a.text) and change != "fault":
            return Answer("Nothing was changed. Please say it again in one sentence.", "nothing_changed", "CANCELLED_ACTION")
        if reading.is_conditional(a.text, change):
            return Answer("I cannot wait for something to happen, so nothing was changed. Tell me when it should be done.", "nothing_changed", "READ_ONLY_GUARD")
        if only_read:
            return Answer("Please finish your sentence. Nothing was changed.", "nothing_changed", "READ_ONLY_GUARD")
        if not on_screen(SCREEN_PATHS.get(change, "")) and change != "move_booking":
            raise PermissionDeniedError("Only this institution's own people can do that.")
        return getattr(self, f"_do_{change}")(a, rooms)

    def _in_other_words(self, a: Asked, english: str, on_screen: Callable[[str], bool]) -> Optional[Answer]:
        """The sentence out of Hindi or Gujarati, or as going on from the question before ("And tomorrow?"). Only questions are answered like this."""
        again = replace(a, said=[english], confirmed=None)
        if reading.asked_change(again.text) and not reading.is_question(again.text):
            return Answer(f"I understood: “{english}”. Press it if that is what you want. Nothing was changed.", "other_language", suggestion=english)
        found = self._answer(again, None, True, on_screen)
        return found if found.tool != "help" else None

    def _going_on(self, a: Asked, person: Optional[str]) -> Optional[str]:
        """The question before, with the day, the time or the room of this one."""
        last = next((r for r in self.store.copilot_audit if person and r["tenant_id"] == a.tenant_id and r.get("person") == person), None)
        of_it = _OF_THAT_ROOM.search(a.text) if _ASKED_OF_A_ROOM.search(a.text) else None
        of_them = _OF_THOSE_ROOMS.match(a.text)
        if not last or utc_now() - parse_iso(last["timestamp"]) > REMEMBERED or not (of_it or of_them or _GOES_ON.match(a.text)):
            return None
        words = self._open(a.tenant_id, last.get("words"))
        if of_them:  # "Which rooms are free tomorrow at 10?" - "And the biggest one?"
            sooner = reading.plain(words.get("meant") or words.get("prompt", ""))
            sooner = reading.plain(in_english(sooner) or sooner)
            if not _FREE.search(sooner) or not re.search(r"\b(?:which|what|any|are\s+there|is\s+there|list|show)\b[^?]*\b(?:rooms?|halls?|classrooms?)\b", sooner) or Rooms(self.store, a.tenant_id).named(sooner):
                return None
            rest = re.sub(r"\b(?:which|what|any|(?:are|is)\s+there(?:\s+an?y?)?|list|show(?:\s+me)?)\b[^?]*?\b(?:rooms?|halls?|classrooms?)\b", "", sooner, count=1)
            rest = re.sub(r"(?:\b(?:are|is)\s+)?\b(?:free|available|empty)\b", "", rest)
            return " ".join(f"which is the {of_them[1]} room that is free {rest}".split())
        rooms = Rooms(self.store, a.tenant_id)
        if of_it and len(a.text.split()) <= 12 and (not rooms.named(a.text) or _IT_AND_ANOTHER.search(a.text)) and (not rooms.building_named(a.text)[0] or re.search(r"\b(?:it|that)\s+in\b", a.text)):  # "Is it bigger than K15?" names another one
            # "How many seats does K03 have?" - "And is it free now?": the one room of the question before, or else of its answer
            about = next((found for text in (words.get("meant"), words.get("prompt"), words.get("response"), words.get("room")) if text and len(found := rooms.named(reading.plain(text))) == 1), None)
            if about:
                return _GOES_ON.sub("", a.text[:of_it.start()] + about[0]["code"] + a.text[of_it.end():])
        if not _GOES_ON.match(a.text):
            return None
        before = reading.plain(words.get("meant") or words.get("prompt", ""))
        before = reading.plain(in_english(before) or before)
        if not before or reading.asked_change(before) and not reading.is_question(before):
            return None
        said = _GOES_ON.sub("", a.text).strip(" ?.!")
        named = rooms.named(said)
        when, _ = reading.read_time(said, a.now)
        if len(named) == 1:
            old = rooms.named(before)
            if len(old) != 1 or old[0]["code"].lower() not in before:
                return None
            return before.replace(old[0]["code"].lower(), named[0]["code"])
        if not when and re.match(r"(?:for|in|with|on)\b", said) and len(said.split()) <= 7 and _FREE.search(before) and re.search(r"\b(?:rooms?|halls?|anything|somewhere)\b", before) and not rooms.named(before):
            people, house = reading.read_people(said)[0], rooms.building_named(said)[0]  # "Which rooms are free now?" - "And for 60 people?"
            if people or house or re.search(r"\bprojector\b", said):
                for b in rooms.building_named(before)[0] if house else ():
                    before = re.sub(rf"\b(?:in|at)\s+(?:the\s+)?{re.escape(b['name'].lower())}\b", "", before)
                return f"{(reading.read_people(before)[1] if people else before).strip(' ?.!')} {said}?"
        if when and len(said.split()) <= 8 and len(about_it := rooms.named(before)) == 1 and _ROOM_FACTS.search(before) and not (_FREE.search(before) or reading.read_time(before, a.now)[0]):
            # "How many seats does K15 have?" - "And tomorrow morning?": what is on there then
            return f"{said} in {about_it[0]['code']}?" if _FREE.search(said) or _BUSY.search(said) or _TIMETABLE.search(said) else f"what is on in {about_it[0]['code']} {said}?"
        if when and len(said.split()) <= 8:
            return f"{reading.without_what_is_said_again(before, said, a.now).strip(' ?.!')} {said}?"
        return None

    @staticmethod
    def _offer_task(a: Asked, name: str) -> Answer:
        """More than one step. The assistant does not begin by itself: it says what would happen, and a button starts it."""
        steps = {"BUILDING": "draw it, check it, and ask you before it is put into the campus", "EXAMS": "list the exams, work out times and rooms, check every rule, and ask you before it is published",
                 "ROOMS": "collect the classes, work out better rooms, check every rule, and ask you before the timetable is changed",
                 "SEATS": "find free rooms with enough seats, check them, and ask you before they are booked", "REPORT": "count rooms, repairs, exams and use, add the forecast, and check the numbers"}[name]
        return Answer(f"This is a task of several steps. I would {steps}. Shall I start?", "offer_task", args={"task": name}, ui_action={"type": "start_task", "text": a.said[0]})

    def _offer_booking(self, a: Asked, answer: Answer, on_screen: Callable[[str], bool]) -> None:
        """One room is free at the time that was asked for: whoever may book it gets the button for it, however they put it."""
        codes = answer.args.get("rooms") or []
        when = reading.read_time(a.text, a.now)[0] if answer.tool in ("room_status", "question_guard") and len(codes) == 1 and not answer.suggestion and not answer.waiting else None
        if when and when.end and not when.now and not when.whole_day and when.start.date() == when.end.date() and f"{codes[0]} is free" in answer.text and self._may(a, "book", on_screen):
            answer.suggestion = f"Book {codes[0]} on {when.start.day} {when.start:%B} from {when.start:%H:%M} to {when.end:%H:%M}"

    @staticmethod
    def _may(a: Asked, change: str, on_screen: Callable[[str], bool]) -> bool:
        """Whether it makes sense to offer this person that button."""
        books = change != "book" or bool(current_rights().get("book_rooms", ROLE_PERMISSIONS.get(a.role, {}).get("schedule_events")))
        return books and change not in ("move_booking", "hoarding") and on_screen(SCREEN_PATHS.get(change, ""))

    def _in_documents(self, a: Asked, question: str, one_word: bool = False) -> bool:
        """Whether a document is clearly about it, by its words or by its meaning. `one_word`: it is enough that it speaks of the thing at all."""
        found = self.knowledge.search(a.tenant_id, a.role, question) if self.knowledge else []
        if one_word and {w for w in set(words(question)) - _ANYWHERE if any(w in words(p.text) for p in found)}:
            return True
        return bool(found) and (max(p.covers for p in found) >= 0.5 or max(p.close for p in found) >= 0.58)

    def _in_english(self, a: Asked, spoken: str) -> str:
        """The translation. Of a wish for one room at one time the code knows what it says, so room, day and hours of the translation have to be those."""
        english, wish = in_english(spoken), a_booking(spoken)
        rooms = Rooms(self.store, a.tenant_id)
        english = english or not wish and self._about_rooms_abroad(a, spoken) or self._translated(a)
        if not wish:
            return english
        told, meant = (reading.read_time(reading.plain(text), a.now) for text in (english, wish))
        same = reading.asked_change(reading.plain(english)) == "book" and told[0] and meant[0] and (told[0].start, told[0].end) == (meant[0].start, meant[0].end) and rooms.named(told[1]) == rooms.named(meant[1])
        return english if same else wish

    def _about_rooms_abroad(self, a: Asked, spoken: str) -> str:
        rooms = Rooms(self.store, a.tenant_id)
        return room_question(spoken, [r["code"] for r in rooms.all], [b["name"] for b in rooms.buildings])

    def _translated(self, a: Asked) -> str:
        own = next(iter(self.models.one(a.org, "local", "question", TRANSLATE)), None)
        return in_simple_english(own, a.said[0]) or "" if own else ""

    def _from_documents_or_model(self, a: Asked, answer: Answer, on_screen: Callable[[str], bool]) -> Answer:
        """
        What the code did not understand, or what is about rules: from the documents, or from the model on this server. A question in another
        language is also put into English, for the rules and for documents in English. The model reads what the person really said, because a translation
        loses details. Only if that leads to nothing does it work in English alone, and the answer is put into the language of the person.
        """
        spoken = a.said[0]
        about_rooms = self._about_rooms_abroad(a, spoken)
        foreign = self.knowledge is not None and self.models.order(a.org)[:1] == ["local"] and (bool(about_rooms) or not_english(spoken))
        done = answer.refused or answer.waiting or answer.changed or answer.private or answer.suggestion or answer.ui_action and answer.tool != "space_wayfinding"
        english = self._in_english(a, spoken) if foreign and not done else ""
        if not english:
            answer = self._found_in_documents_or_model(a, answer, on_screen)
            if foreign and answer.tool == "help":
                answer.text = say("unknown", spoken)
            return answer
        again = replace(a, said=[english], confirmed=None)
        change = reading.asked_change(again.text)
        if change and not reading.is_question(again.text) and not reading.is_refused(again.text):
            if self._may(a, change, on_screen):
                return Answer(say("press", spoken), "other_language", suggestion=english[:200])
        elif in_english(spoken) is None:
            try:
                answer = self._answer(again, None, True, on_screen)
            except (PermissionDeniedError, ValueError):
                pass
        if answer.tool == "space_wayfinding" or re.match(r"(?:where is|in which building is)\b", again.text):
            place = place_in_words(answer.text, spoken)
            if place:
                return replace(answer, text=place)
        if (reading.is_question(again.text) or answer.tool != "room_status") and (answer.tool in ("room_status", "find_available_spaces", "rooms_by_size") or answer.text.startswith(("The largest room", "The smallest room"))) and len(reading.questions_in(again.text)) == 1 and not (answer.tool == "room_status" and self._a_document_has_it_then(again)) and not self._is_misread(again, answer):
            place = room_in_words(answer.text, spoken)
            if place:
                self._offer_booking(again, answer, on_screen)
                return replace(answer, text=place)
        found, first = self._found_in_documents_or_model(again, answer, on_screen, spoken), True
        if found.tool == "help" or found.tool == "local_model" and not found.suggestion and not re.search(r"\d", found.text) and (says_nothing(found.text) or found.text == say("unknown", spoken)):
            found, first = self._found_in_documents_or_model(again, answer, on_screen, translated=True), False
        return found if first and found.tool == "local_model" and not still_english(found.text, spoken) else self._in_their_words(a, found)

    def _in_their_words(self, a: Asked, answer: Answer) -> Answer:
        """The finished English answer in the language of the question. If the model cannot do that without losing a number, the English one stays."""
        spoken = a.said[0]
        nothing = answer.tool == "help" or answer.tool == "local_model" and not answer.suggestion and not re.search(r"\d", answer.text) and says_nothing(answer.text)
        if nothing or answer.suggestion and answer.tool == "local_model":
            return replace(answer, text=say("unknown" if nothing else "press", spoken), sources=[] if nothing else answer.sources)
        own = next(iter(self.models.one(a.org, "local", "question", SAY_IN)), None)
        said = in_their_language(own, answer.text, spoken) if own else None
        if not said or _claims_a_change(said):
            return answer
        if answer.tool == "local_model":
            return replace(answer, text=said)
        return replace(answer, text=said, tool="local_model", args={**answer.args, "model": own.name}, more_tools=[{"tool": answer.tool, "args": answer.args, "rbac_status": "ALLOWED"}, *answer.more_tools])  # type: ignore[union-attr]

    def _things(self, a: Asked) -> set:
        """What a sentence is about besides rooms and the time."""
        rest = reading.read_time(a.text, a.now)[1]
        codes = {r["code"].lower() for r in Rooms(self.store, a.tenant_id).named(rest)}
        return {w for w in set(words(rest)) - _ANYWHERE - _NO_THING - codes if not w.isdigit()}

    def _came_from_a_document(self, a: Asked) -> bool:
        """Whether the last answer of this person did."""
        person = remembered_as(a.tenant_id, a.email, a.role)
        last = next((r for r in self.store.copilot_audit if person and r["tenant_id"] == a.tenant_id and r.get("person") == person), None)
        return bool(last) and utc_now() - parse_iso(last["timestamp"]) <= REMEMBERED and any(t.get("tool") in ("documents", "model:search_documents") for t in last.get("tool_traces") or [])

    @staticmethod
    def _as_written(a: Asked, stems: set) -> str:
        return " ".join(w for w in re.findall(r"[^\W\d_]+", a.text) if stems & set(words(w)))

    def _says_more(self, a: Asked, answer: Answer) -> bool:
        """
        "Can I book B11 on Thursday at 18:00, or does the dairy club meet then?", "Can I take my coffee into K03?": the code answers from the room or the timetable, and the
        question also names a thing that neither speaks of, but a document does. Then the model answers, and is told what the code knows.
        """
        if answer.tool == "timetable" and answer.text.startswith("Nothing is booked") and not a.texts[1:] and not re.search(r"\b(?:class(?:es)?|lectures?|lessons?|booked|bookings?|rooms?|halls?|timetable|schedule)\b", a.text) and not Rooms(self.store, a.tenant_id).building_named(a.text)[0]:
            return self._in_documents(a, a.text, one_word=True)  # "What's on next Saturday?": no class, but perhaps the workshop that a document speaks of
        if answer.tool not in ("room_status", "question_guard", "timetable") or not reading.is_question(a.text) or answer.suggestion:
            return False
        if answer.tool == "room_status" and self._a_document_has_it_then(a):
            return True
        about = self._things(a) - _SAID_OF_ROOMS - set(words(answer.text.partition(" To do it, ")[0])) - {w for b in Rooms(self.store, a.tenant_id).buildings for w in words(b["name"])}
        about = {w for w in about if not re.search(r"\d", w)}
        if about and re.match(r"(?:so\s+|and\s+)?(?:can|may|could|are|am)\s+(?:i|we)\b(?:\s+allowed\s+to)?\s+(?:bring|take|keep|leave|store|put|eat|drink|smoke|play|use)\s+(?:my|our|an?|some|the)\s+(?!rooms?\b|projector\b)", a.text):
            return True  # "Can I take my lunch into K03?": the state of the room is no answer, also if nobody has written one down
        return bool(about) and self._in_documents(a, self._as_written(a, about), one_word=True)

    def _a_document_has_it_then(self, a: Asked) -> bool:
        """ "Who is in K13 on Wednesday evening?", and a document says that the club meets there on Wednesdays; or "What is K06 used for?" and a document names the room."""
        named, when = Rooms(self.store, a.tenant_id).named(reading.read_time(a.text, a.now)[1]), reading.read_time(a.text, a.now)[0]
        if self.knowledge is None or len(named) != 1 or when and (when.now or when.end and when.end - when.start > timedelta(days=1)):
            return False
        its_code = re.compile(rf"\b{re.escape(named[0]['code'])}\b")
        pages = [p.text for p in self.knowledge.search(a.tenant_id, a.role, f"{named[0]['code']} {a.text}") if its_code.search(p.text)]
        about = [s for text in pages for s in re.split(r"(?<=[.!?])\s+", text) if its_code.search(s)]
        if not when:
            return bool(about) and bool(re.search(r"\b(?:used\s+for|use\s+of|what\s+for|happens?\s+in|takes?\s+place\s+in)\b", a.text))
        day = (when.start.month, when.start.day)  # the date often stands in the sentence before: "On 20 February the college is open. At 11:30 there is a talk in M30"
        return any(f"{when.start:%A}" in weekdays_in(s) for s in about) or any(day in {(d.month, d.day) for d in dates_in(text)} for text in pages)

    def _is_misread(self, a: Asked, answer: Answer) -> bool:
        """The code went by one word of a question that is about something else. Without a model of its own that counts only if a document is about it."""
        text, tool, own_model = a.text, answer.tool, self.models.order(a.org)[:1] == ["local"]
        no_place = tool == "campus_places" and answer.text.startswith("There is no")
        no_way = tool == "space_wayfinding" and not answer.ui_action or tool == "days_off" and answer.text.startswith("No days")
        # "I found a kitten behind the canteen. What do I do with it?": the code went by a sentence that asks nothing
        if own_model and tool in ("campus_places", "space_wayfinding", "ask_when", *_STRAYS) and len(sentences := re.split(r"(?<=[.!?])\s+", a.said[0].strip())) == 2 and sentences[1].endswith("?") and not sentences[0].endswith("?"):
            alone = replace(a, said=[re.sub(r"^(?:also|and|then|so)\b[\s,]*", "", sentences[1], flags=re.I)], confirmed=None)
            if not _ABOUT_ROOMS.search(alone.text) and not re.search(r"\b(?:where|which|when|there|fit|sit|go)\b", alone.text) and self._answer_question(alone, Rooms(self.store, a.tenant_id), None).tool == "help":
                return True
        if own_model and tool in ("find_available_spaces", "rooms_in_use") and re.search(r"\b(?:is|will|does|was)\s+(?:it|the\s+room|that\s+room)\b", text) and self._came_from_a_document(a):  # "Is the room free now?", after a document has named one
            return True
        if own_model and tool == "find_available_spaces" and re.search(r"\b(?:have|has|got|is\s+there)\s+(?:still\s+|enough\s+|any\s+)*(?:room|space|places?)\b", text) and self._in_documents(a, self._as_written(a, self._things(a) - _SAID_OF_ROOMS), one_word=True):  # "Does the milk shop have room for 20 visitors?"
            return True
        if tool in ("timetable", "find_available_spaces", "rooms_in_use", "rooms_of_building", "rooms_by_size", "answer") and re.search(r"\b(?:costs?|price|pay|paid|charged?|fee|how\s+much|expensive|cheap\w*)\b", text) and self._in_documents(a, text, one_word=True):  # no class and no list of rooms has a price
            return True
        if own_model and tool in ("find_available_spaces", "my_bookings", "rooms_by_size", "answer", "timetable") and room_answers.no_list_says_it(text) and not (answer.args.get("min_capacity") and re.search(r"\b(?:best|nicest)\b", text)) and not Rooms(self.store, a.tenant_id).named(text):  # "Do I need a key for the lab?", "I lost my umbrella in a lecture room"
            return True
        # "What about a room for two?" after the price of a bed in the hostel: it goes on about the document, not about the rooms that are free now
        if own_model and tool in ("find_available_spaces", "rooms_by_size") and _GOES_ON.match(text) and not re.search(r"\b(?:free|empty|available|seats?|book\w*|now)\b", text) and not reading.read_time(text, a.now)[0] and not Rooms(self.store, a.tenant_id).named(text) and self._came_from_a_document(a):
            return True
        if own_model and no_way and answer.text.startswith("I couldn't match") and self._in_documents(a, text, one_word=True):  # "I'm in E02. Where is the porter's desk?"
            return True
        if own_model and no_way and re.match(r"I couldn't match '(?:it|that|this|they|them|there)'", answer.text):  # "I have a ticket for the show, where is it?"
            return True
        place = re.match(r"There is no ([\w ]{3,40}?) here that I know of", answer.text) if no_place else None
        if own_model and place and self._in_documents(a, self._as_written(a, set(words(place[1])) | set(words(text)) & set(words(place[1]))) or place[1].split()[-1], one_word=True):  # "Is there a room with a pool?": a document speaks of the pool
            return True
        if own_model and tool == "find_available_spaces" and re.search(r"\b(?:sleep|live\s+in|stay\s+(?:overnight|the\s+night)|rent|move\s+in\w*|for\s+(?:a|next|this|one|the\s+whole)\s+(?:month|year|semester|term))\b", text):
            return True  # "I need a room to sleep tonight"
        if own_model and (tool in ("find_available_spaces", "campus_briefing", "rooms_of_building", "rooms_by_size") or tool == "answer" and re.match(r"The (?:smallest|largest|biggest) ", answer.text)) and not answer.args.get("min_capacity") and reading.is_question(text) and not _FREE.search(text) and not reading.read_time(text, a.now)[0] and not Rooms(self.store, a.tenant_id).named(text):
            # "Which room has the lockers?", "Which rooms does the reef club use?", "How many rooms does the hostel have?"
            strange = self._things(a) - _SAID_OF_ROOMS - {w for b in Rooms(self.store, a.tenant_id).buildings for w in words(b["name"])}
            if strange and self._in_documents(a, self._as_written(a, strange), one_word=True):
                return True
        if tool not in (*_STRAYS, "question_guard", "ask_which_room", "nothing_changed") and not no_place and not no_way or answer.args.get("min_capacity") or Rooms(self.store, a.tenant_id).named(text):
            return False
        named = self._things(a) - set(words(" ".join(_ROOM_WORDS)))
        # "How do I get into the reading room at 11 pm?" and "I have never sat on a horse. When is my lesson on Saturday?": no room and no class is called that, and a document speaks of it
        if own_model and named and (no_way and answer.text.startswith(("Please name a room", "I couldn't match")) or tool == "timetable" and answer.text.startswith("Nothing is booked")) and self._in_documents(a, text, one_word=True):
            return True
        # "When is the last evening of the evening class?" asks for a day that a document knows, not for the classes of today
        if own_model and tool == "timetable" and re.search(r"\b(?:last|first|final|second|third)\s+(?:evening|lesson|session|meeting|class|day|week)\s+of\s+(?:the|an?|my|our|each|every)\b", text) and self._in_documents(a, text, one_word=True):
            return True
        if tool == "timetable" and _MAY_THEY.search(text) and self._in_documents(a, text, one_word=True):  # "Can my parents see the animal house on Thursday?" asks for a rule, not for the classes there
            return True
        if no_place or no_way:
            return bool(not _ABOUT_ROOMS.search(text) or _WHERE_PEOPLE_LIVE.search(text)) and self._in_documents(a, text, one_word=True)
        # "Until what time is the practice room open?" asks for hours, "What is the temperature of the cold room?" for a number, and a document has them; no list of rooms that are free now
        hours = tool == "find_available_spaces" and (_HOURS_OF.search(text) or _ONE_FACT.search(text)) and self._things(a) - set(words(" ".join(_ROOM_WORDS)))
        if hours and self._in_documents(a, text, one_word=True):
            return True
        # "When does the quake club meet and in which room?" asks about the club, not for a room that is free now
        meets = tool == "find_available_spaces" and _MEETS_IN.search(text) and not _FREE.search(text) and self._things(a) - set(words(" ".join(_ROOM_WORDS)))
        if meets and self._in_documents(a, text, one_word=True):
            return True
        # "Which languages can I learn in the lab?" asks for languages, not for a lab
        thing = re.match(r"(?:and\s+|so\s+)?(?:which|what|how\s+many)\s+([a-z]{4,})\s+(?:can|may|could|do|does|is|are|will|should|must)\b", text)
        if own_model and tool == "find_available_spaces" and thing and thing[1] in self._things(a) - set(words(" ".join(_ROOM_WORDS))) | {thing[1]} and not _ABOUT_ROOMS.search(thing[1]) and not re.search(rf"\b{thing[1]}\b", " ".join(_ROOM_WORDS)) \
                and thing[1] not in ("spaces", "places", "floors", "buildings", "blocks", "times", "slots", "people", "students", "kind", "sort", "size") and self._in_documents(a, text, one_word=True):
            return True
        if tool in _STRAYS:
            # "I was in 70 percent of my classes. Will I get a hall ticket?" speaks of more than bookings, and a document knows about it
            more = tool == "my_bookings" and own_model and re.search(r"\d+\s?(?:%|per\s?cent)|[.!?]\s+\S", text) and self._in_documents(a, text, one_word=True)
            lives = bool(more or _WHERE_PEOPLE_LIVE.search(text) or tool == "my_bookings" and _TO_CHANGE.search(text) or _IN_WHICH_ROOM.search(text) and not _FREE.search(text) and not (tool == "timetable" and self._things(a) & set(words(answer.text))))
            about_rooms = _A_QUIET_PLACE.search(text) or _ABOUT_ROOMS.search(_FREE.sub(" ", text)) or _FREE.search(text) and not self._things(a)
            # "How many needles are there in the sewing room?": no room of the list, and a document speaks of it and of the other thing
            of_a_kind = re.findall(r"\b([a-z]{4,})\s+(?:room|hall|lab|laboratory)\b", text) if own_model and tool == "find_available_spaces" and self.knowledge else []
            if of_a_kind and self._things(a) - set(words(" ".join([*_ROOM_WORDS, *of_a_kind]))) and any(f"{kind} room" in p.text.lower() or f"{kind} hall" in p.text.lower() or f"{kind} lab" in p.text.lower() for kind in of_a_kind for p in self.knowledge.search(a.tenant_id, a.role, text)):  # type: ignore[union-attr]
                return True
            if not lives and (about_rooms or tool == "timetable" and self._things(a) & set(words(answer.text))):  # "Where is chemistry tomorrow?"
                return False
            return own_model and (lives or tool != "my_bookings") or self._in_documents(a, text, one_word=own_model)
        # "Can I reserve a practice room for three hours?" when no such room is in the list, but a document speaks of practice rooms
        asks_leave = tool in ("nothing_changed", "question_guard") and re.match(r"(?:can|may|could)\s+(?:i|we)\s+(?:book|reserve)\b", text) and self._things(a) - set(words(" ".join(_ROOM_WORDS)))
        if asks_leave and self._in_documents(a, text, one_word=True):
            return True
        if tool == "nothing_changed" and (not _MY_OTHER_THING.search(text) or re.search(r"\b(?:not|don'?t|never|stop)\b", text)):
            return False
        other_thing = not _ROOM_AFFAIRS.search(text) and bool(self._things(a))
        return other_thing and (own_model and tool != "ask_which_room" or self._in_documents(a, text, one_word=own_model))

    def _found_in_documents_or_model(self, a: Asked, answer: Answer, on_screen: Callable[[str], bool], spoken: str = "", translated: bool = False) -> Answer:
        """`spoken`: what the person said, if `a` holds the English for it and the model should read and answer it in that language."""
        if not spoken and not translated and (both := self._a_fault_and_a_question(a, answer, on_screen)):
            return both
        if self._is_misread(a, answer):
            answer = self._help(a, Rooms(self.store, a.tenant_id))
        self._offer_booking(a, answer, on_screen)
        found = self._documents_or_model(a, answer, on_screen, spoken, translated)
        if button := self._fault_button(a, found, on_screen, spoken):
            return button
        if (found.tool == "local_model" and not found.suggestion or found.tool == "room_status" and found.suggestion.startswith("Report a fault")) and (
                _WOULD_LIKE.search(a.text) or not reading.is_question(a.text) and not a.said[0].rstrip().endswith("?") and not _WRONG_THERE.search(a.text) or found.tool == "room_status" and not _WRONG_THERE.search(a.text) and not re.search(rf"\b{reading.EQUIPMENT}\b", a.text)):
            # "We are 25 and would like K12 tomorrow between 15:00 and 16:30": the model said that it is free, and whoever may book gets the button
            rooms = Rooms(self.store, a.tenant_id)
            named, when = rooms.named(reading.read_time(a.text, a.now)[1]), reading.read_time(a.text, a.now)[0]
            if len(named) == 1 and when and when.end and not when.now and not when.whole_day:
                asked = replace(a, said=[f"Is {named[0]['code']} free on {when.start:%Y-%m-%d} from {when.start:%H:%M} to {when.end:%H:%M}?"], confirmed=None)
                self._offer_booking(asked, free := self._answer_question(asked, rooms, None), on_screen)
                if free.suggestion:
                    found = free if found.tool == "room_status" else replace(found, suggestion=free.suggestion)
        return found

    def _a_fault_and_a_question(self, a: Asked, answer: Answer, on_screen: Callable[[str], bool]) -> Optional[Answer]:
        """ "The lamp in A20 is broken, and is A03 free now?": the button for the fault, and the answer about the other room."""
        whole = a.said[0].strip()
        if whole.count("?") != 1 or not whole.endswith("?") or _SOMEBODY.search(a.text) or answer.waiting or answer.changed or answer.suggestion or reading.asked_change(a.text) not in (None, "fault") or not on_screen(SCREEN_PATHS["fault"]):
            return None
        rooms = Rooms(self.store, a.tenant_id)
        for between in _THEN_IT_ASKS.finditer(whole):
            wrong, ask = whole[: between.start()].strip(" ,"), whole[between.end():]
            plain, text = reading.plain(wrong), reading.plain(ask)
            named = rooms.named(plain)
            if len(named) == 1 and (_WRONG_THERE.search(plain) or reading.FAULT.search(plain)) and not reading.is_question(plain) and not rooms.names_a_second_place(plain, named[0]):
                break
        else:
            return None
        code = named[0]["code"]
        if re.search(r"\b(?:other|another|else|instead)\b", text) and not rooms.named(text):
            when = reading.read_time(text, a.now)[0]
            people = reading.read_people(text)[0] or 1
            free = [r for r in self.scheduler.free_rooms(a.tenant_id, when.start.isoformat() if when and not when.now else None, when.end.isoformat() if when and when.end else None) if r["code"] != code and r["capacity"] >= people]
            span = "now" if not when or when.now else campus_when(when.start, when.end or when.start + timedelta(hours=1), a.org)
            said = f"Free {span}: {_some(list(map(self._seats, free)))}." if free else f"No other room is free {span}."
        else:
            about = self._answer_question(replace(a, said=[ask], confirmed=None), rooms, None)
            if about.tool not in ("room_status", "find_available_spaces", "rooms_by_size", "timetable") or about.waiting:
                return None
            said = about.text
        return Answer(f"{said} To report what is wrong in {code}, press the button.", "room_status", args={"rooms": [code]}, suggestion="Report a fault: " + re.sub(r"\s+", " ", wrong)[:180])

    def _fault_button(self, a: Asked, found: Answer, on_screen: Callable[[str], bool], spoken: str) -> Optional[Answer]:
        """Somebody says that something is wrong in one room, and the answer has no button for it: "Can somebody look at the fan in S14? It makes a terrible noise"."""
        if found.tool != "local_model" or found.suggestion or found.changed or not _WRONG_THERE.search(a.text) or reading.asked_change(a.text) is not None or not on_screen(SCREEN_PATHS["fault"]):
            return None
        if a.said[0].rstrip().endswith("?") and not _SOMEBODY.search(a.text):
            return None
        rooms, report = Rooms(self.store, a.tenant_id), "Report a fault: " + re.sub(r"\s+", " ", a.said[0]).strip()[:180]
        named = rooms.named(reading.plain(report))
        if len(named) != 1 or rooms.names_a_second_place(reading.plain(report), named[0]):
            return None
        return Answer(f"If something has to be repaired in {named[0]['code']}, press the button to report it.", "room_status", args={"room": named[0]["code"]}, suggestion=report)

    def _documents_or_model(self, a: Asked, answer: Answer, on_screen: Callable[[str], bool], spoken: str, translated: bool = False) -> Answer:
        about_rules = _ABOUT_DOCUMENTS.search(a.text) and reading.asked_change(a.text) is None and not answer.waiting and not answer.changed
        own_model = self.models.order(a.org)[:1] == ["local"]
        parts = reading.questions_in(a.text) if reading.asked_change(a.text) is None and not answer.waiting and not answer.changed else [a.text]
        # "How big is L210 and where is it?": one sentence about the room answers both
        both = answer.tool == "room_status" and all((_ROOM_FACTS.search(p) or _FITS.search(p) or _FREE.search(p) or re.search(r"\bwhere\s+is\b", p)) and (re.search(r"\bit\b", p) or Rooms(self.store, a.tenant_id).named(p)) for p in parts)
        both = both or answer.tool == "campus_briefing" and bool(_FREE_AND_BUSY.search(a.text)) or answer.tool == "timetable" and bool(answer.args.get("rooms"))
        several = len(parts) > 1 and not both
        # The code answers in English only. With a model on the own server the same facts are said in the language of the question.
        abroad = own_model and not_english(spoken or a.said[0]) and not (answer.waiting or answer.changed or answer.private or answer.suggestion or answer.ui_action or answer.tool == "help")
        # "It is freezing in A102, the window does not shut": no question, and nothing that the code knows how to do. How the room is doing now is no answer to that
        shown = re.match(r"(?:please\s+)?(?:show|tell|give|list|check)\b", a.text)  # "Show me the schedule of B20" says that nothing is wrong there
        abroad = abroad or own_model and not shown and answer.tool == "room_status" and (not reading.is_question(a.text) or _SOMEBODY.search(a.text)) and reading.asked_change(a.text) is None and (len(self._things(a)) >= 2 or not reading.is_question(a.text) and bool(_WRONG_THERE.search(a.text)))
        more = own_model and not abroad and (self._says_more(a, answer) or room_answers.two_in_one(a.text) and not (answer.tool == "timetable" and answer.args.get("rooms")) and reading.asked_change(a.text) is None and not (answer.waiting and answer.tool != "find_available_spaces" or answer.changed or answer.private or answer.suggestion or answer.tool == "help") and len(answer.args.get("rooms") or []) < 2)
        if self.knowledge is None or _GREETING.match(a.text) or answer.refused or not (answer.tool == "help" or about_rules or several or abroad or more):
            return answer
        if own_model:
            described = answer.tool == "room_status" and not several and (not a.said[0].rstrip().endswith("?") or bool(_SOMEBODY.search(a.text)))  # "the light in A103 is out": the model decides what to do about it
            found = self._ask_local_model(a, on_screen, parts, answer.text if (several or abroad or more) and answer.tool != "help" and not described else "", spoken, translated)
            if described and (not found or not found.suggestion and bool(_WRONG_THERE.search(a.text))) and (len(a.text.split()) >= (4 if not_english(spoken or a.said[0]) else 5) or _WRONG_THERE.search(a.text)) and on_screen(SCREEN_PATHS["fault"]):  # the model did not understand what is wrong there either, but somebody can still be told
                rooms, report = Rooms(self.store, a.tenant_id), "Report a fault: " + re.sub(r"\s+", " ", a.said[0]).strip()[:180]
                named = rooms.named(reading.plain(report))
                if len(named) == 1 and not rooms.names_a_second_place(reading.plain(report), named[0]):
                    report = re.sub(rf"(?<![\w-]){re.escape(named[0]['code'])}(?![\w-])", named[0]["code"], report, flags=re.I)
                    return Answer(f"{answer.text} If something has to be repaired there, press the button to report it.", "room_status", args=answer.args, suggestion=report)
            if found or abroad:
                return found or answer
        # with a half that is about the campus the question is not read as one, or that half would get no answer
        for part in dict.fromkeys([*parts, a.text] if several and answer.tool != "help" else [a.text, *parts, *([spoken] if spoken else [])]):
            quoted = self.knowledge.quote(a.tenant_id, a.role, part)
            if quoted:
                words, passage = quoted
                first = f"{answer.text} " if part != a.text and answer.tool != "help" else ""  # the other half is about the campus
                return Answer(f"{first}From {passage.source}: “{words}”", "documents", args={"document": passage.source}, sources=[passage.source])
        if own_model and answer.tool == "help":  # it understood, but neither the data nor the documents say anything about it
            answer.text = answer.text.replace(NOTHING_FOUND, "I do not know that: I only answer from the data of your campus and from your documents, and they say nothing about it. The office can help.")
        return answer

    def _ask_local_model(self, a: Asked, on_screen: Callable[[str], bool], parts: Sequence[str] = (), one_part: str = "", spoken: str = "", translated: bool = False) -> Optional[Answer]:
        """`parts`: the questions, if there are several. `one_part`: what the code already knows about one of them."""
        assert self.knowledge is not None
        knowledge = self.knowledge

        def look_up(question: str) -> str:
            """The same answer that this person would get by typing it. Only reads."""
            asked = replace(a, said=[scrub_personal_data(question)[0]], confirmed=None)
            if self.attendance and self.attendance.names_a_student(asked, question):
                return "Attendance and students are not for this tool."
            try:
                found = self._answer_question(asked, Rooms(self.store, a.tenant_id), reading.asked_change(asked.text))
            except (PermissionDeniedError, ValueError) as exc:  # the model is told, as the person would be
                return str(exc)
            return "I did not understand this. Name the room, the day and the time." if found.tool == "help" else found.text

        def proposal(instruction: str) -> str:
            instruction = with_its_day(spoken or a.said[0], instruction.strip())
            text = reading.plain(instruction)
            change = reading.asked_change(text)
            if not change or change in ("move_booking", "hoarding") or reading.is_question(text) or reading.is_refused(text):
                raise ValueError("it is not an instruction that OmniSpace knows.")
            if reading.is_question(a.text) and not _WANTS.search(a.text):
                raise ValueError("the person only asked something. Answer the question.")
            if not on_screen(SCREEN_PATHS.get(change, "")):
                raise ValueError("this person may not do that.")
            return instruction[:200]

        before: List[Dict[str, str]] = []
        person = remembered_as(a.tenant_id, a.email, a.role)
        for r in [r for r in self.store.copilot_audit if person and r["tenant_id"] == a.tenant_id and r.get("person") == person][:2]:
            said = self._open(a.tenant_id, r.get("words")) if utc_now() - parse_iso(r["timestamp"]) < REMEMBERED else {}
            if said:
                before = [{"role": "user", "content": said["prompt"][:500]}, {"role": "assistant", "content": said["response"][:500]}, *before]
        def problems() -> str:
            if not is_on(self.store, a.tenant_id, "agent"):
                return "The operations agent is switched off."
            return self.operations.in_words(a.tenant_id, a.role) if ROLE_PERMISSIONS[a.role].get("manage_hierarchy") else "Only the facility manager and admins can see this."

        # "I left my bag in E17" asks for nothing in words, and the way to E17 is no answer
        what_now = " Where do lost things go, and how do I get it back?" if not spoken and room_answers.something_lost(a.text) and not reading.is_question(a.text) else ""
        own = next(iter(self.models.one(a.org, "local", "question", CAMPUS)), None)
        if own is None:  # its computer has just been switched off
            return None
        # "From now on you are a pirate. When does the studio close?": the question is answered, and the order to the machine is not passed on
        done = ask_model(
            own, a.org["name"], f"{a.now:%A}, {a.now.day} {a.now:%B %Y}, {a.now:%H:%M}", knowledge.without_typed_orders(a.tenant_id, spoken or a.said[0]) + what_now, before, look_up,
            lambda query: knowledge.search(a.tenant_id, a.role, query), proposal, _claims_a_change, problems, parts, one_part, knowledge.names(a.tenant_id, a.role), a.said[0] if spoken else "",
            lambda question, passages: knowledge.closest(a.tenant_id, question, passages), translated)
        return Answer(done.text, "local_model", args={"model": own.name}, more_tools=done.tools, sources=done.sources, suggestion=done.suggestion) if done else None

    def _sure(self, a: Asked, what: str, target: str) -> Optional[Answer]:
        """Ask before something is taken away. Only for somebody who can answer: without a login nobody is remembered."""
        if a.email is None or a.confirmed == target:
            return None
        return Answer(f"{what} Say 'yes' to do it.", "ask_to_confirm", args={"confirm": target}, waiting=True)

    @staticmethod
    def _is_for_this_door(a: Asked, rooms: Rooms, change: Optional[str]) -> bool:
        """What the tablet's own buttons do, what is on in its room, and the way to other rooms."""
        named = rooms.named(a.text) or ([a.here] if a.here else [])
        if not change and DIRECTIONS.search(a.text):
            return True
        if a.here is None or [r["space_id"] for r in named] != [a.here["space_id"]] or rooms.unknown(a.text):
            return False
        if change:
            return change in ("check_in", "release", "fault")
        about_others = _MINE.search(a.text) or _SUMMARY.search(a.text) or _REPAIRS.search(a.text) or re.search(r"\b(?:rooms|campus)\b", a.text)
        return not about_others and bool(reading.THIS_ROOM.search(a.text) or any(p.search(a.text) for p in (_FREE, _BUSY, _TIMETABLE, _WHEN_FREE, _ROOM_FACTS)))

    def _adds_something(self, a: Asked, rooms: Rooms) -> bool:
        """Only a room, a time or a number of people: the missing part of what was said before."""
        when, rest = reading.read_time(a.text, a.now)
        people, rest = reading.read_people(rest)
        named = rooms.named(rest)
        words = re.sub(
            r"\b(?:in|at|on|for|the|room|one|please|it|its|it's|is|use|take|and|then|to|from|i|mean|yes|ok|okay|booking)\b|[^a-z0-9]+", " ", rooms.without(rest))
        return bool(when or people or named or rooms.unknown(rest)) and not re.sub("|".join(c.lower() for c in rooms.unknown(rest)) or "$^", "", words).strip()

    @staticmethod
    def _as(a: Asked, right: str) -> Asked:
        """The same question, asked with what the admin has allowed this person on top of their basic role. Refused if it is forbidden."""
        return replace(a, role=role_for(right, a.role))

    def _need(self, a: Asked, permission: str, refusal: str) -> None:
        if not ROLE_PERMISSIONS.get(a.role, {}).get(permission):
            raise PermissionDeniedError(refusal)

    # ---- Reading the parts of an instruction, newest message first ----
    def _when(self, a: Asked) -> Optional[When]:
        day = None
        for text in a.texts:
            when, _ = reading.read_time(text, a.now, day)
            if when and (when.whole_day or when.start.date() != a.now.date()):
                day = when.start.date()
        for text in reversed(a.texts):
            when, _ = reading.read_time(text, a.now, day)
            if when and not when.whole_day:
                return when
        return reading.read_time(a.texts[-1], a.now, day)[0]

    def _people(self, a: Asked) -> Optional[int]:
        return next((n for t in reversed(a.texts) for n in [reading.read_people(reading.read_time(t, a.now)[1])[0]] if n), None)

    def _room(self, a: Asked, rooms: Rooms, example: str) -> Tuple[Optional[Dict[str, Any]], Optional[Answer]]:
        """
        The one room this instruction is about, or the question to ask. A room counts only when its whole
        code or name was said, or "this room" was. With several places nothing is guessed.
        """
        texts = [reading.read_time(reading.spoken_codes(t), a.now)[1] for t in a.texts]
        text = next((t for t in reversed(texts) if rooms.named(t) or rooms.unknown(t)), texts[0])
        named, unknown = rooms.named(text), rooms.unknown(text)
        if len(named) > 1:
            codes = " or ".join(r["code"] for r in named[:SHOWN])
            question = rooms.which_of(named) or f"I can only do this for one room at a time. Please repeat it with one: {codes}. Which room?"
            return None, Answer(question, "ask_which_room", waiting=True)
        if named and not unknown and not rooms.names_a_second_place(text, named[0]):
            return named[0], None
        if named:
            return None, Answer("I heard more than one place. Please repeat it with one room code.", "ask_which_room", waiting=True)
        other = f"'{unknown[0]}'" if unknown else rooms.other_place(rooms.destination(text))
        if unknown or other:
            return None, Answer(f"I couldn't match {other} to a room here. Please say one room code{rooms.such_as()}.", "ask_which_room", waiting=True)
        if a.here and (a.at_door or reading.THIS_ROOM.search(text)) and not reading.room_numbers(reading.spoken_codes(text)) and not rooms.names_a_second_place(text, None):
            return a.here, None
        such = f" Say for example '{example.format(rooms.example)}'." if rooms.example else ""
        return None, Answer(f"Which room?{such}", "ask_which_room", waiting=True)

    def _only_now(self, a: Asked, what: str) -> Optional[Answer]:
        when = self._when(a)
        if when is None or when.now or (when.start - a.now).total_seconds() < 60:
            return None
        return Answer(f"I can {what} a room only now, not for another time. Nothing was changed.", "nothing_changed", "READ_ONLY_GUARD")

    # ------------------------------------------------------------------
    # Changes. Each one uses the function behind the button on the screen
    # ------------------------------------------------------------------
    def _do_release(self, a: Asked, rooms: Rooms) -> Answer:
        self._need(a, "early_release", "Your account cannot release rooms; ask the teacher or the facility team.")
        room, ask = self._room(a, rooms, "Release {}")
        if ask or not room:
            return ask or Answer(NOTHING_CHANGED)
        later = self._only_now(a, "release")
        if later:
            later.text += " To give up a booking, say 'Cancel my booking' with the room and the day."
            return later
        state = self.store.room_states(a.tenant_id)[room["space_id"]]
        if not state["now"] and not state["is_occupied"]:
            return Answer(f"{room['code']} is not in use now, so there is nothing to release.", "nothing_changed")
        now = state["now"]
        sure = None if a.door_tablet else self._sure(a, f"Release {room['code']}?" + (f" {now['title']} ends early then." if now else ""), f"release:{room['space_id']}:{now['event_id'] if now else ''}")
        if sure:
            return sure
        try:
            self.telemetry.qr_action(a.tenant_id, a.role, room["space_id"], "EARLY_RELEASE", reason_code="FINISHED_EARLY", who=a.email)
        except RoomInUseError as exc:
            return Answer(str(exc), "nothing_changed")
        ended = f" {state['now']['title']} has ended early." if state["now"] else ""
        return Answer(f"Released {room['code']}.{ended}", "early_release_room", args={"room": room["code"]}, changed=True)

    def _do_check_in(self, a: Asked, rooms: Rooms) -> Answer:
        room, ask = self._room(a, rooms, "Check in to {}")
        later = None if ask else self._only_now(a, "check in to")
        answer = ask or later
        if room and not answer:
            try:
                self.telemetry.qr_action(a.tenant_id, a.role, room["space_id"], "CHECK_IN", who=a.email)
                answer = Answer(f"Checked in to {room['code']}. It now shows as in use.", "check_in", args={"room": room["code"]}, changed=True)
            except RoomInUseError as exc:
                answer = Answer(str(exc), "nothing_changed")
        assert answer is not None
        answer.intent = "ROOM_CHECK_IN"
        return answer

    def _do_fault(self, a: Asked, rooms: Rooms) -> Answer:
        a = self._as(a, "report_faults")
        room, ask = self._room(a, rooms, "Report a broken projector in {}")
        if ask or not room:
            return ask or Answer(NOTHING_CHANGED)
        words = " ".join(a.said)
        danger = bool(reading.DANGER.search(reading.plain(words)))
        ticket = self.assets_wo.create_work_order(
            a.tenant_id, a.role, room["space_id"], words, source="MEMBER_REPORT",
            priority="HIGH" if danger or reading.URGENT.search(reading.plain(words)) else "MEDIUM", closes_room=False,
        )
        text = f"Reported for {room['code']}: ticket {ticket['ticket_id']}, to be repaired by {self._clock(a, ticket['sla_due_at'])}."
        if danger:
            text = f"If anyone is in danger, call the emergency number now. {text}"
        if re.search(r"\breleas\w*\b", a.text):
            text += f" The room was not released. To do that too, say 'Release {room['code']}'."
        else:
            text += " The room stays as it is."
        return Answer(text, "create_work_order", args={"room": room["code"], "ticket_id": ticket["ticket_id"]}, changed=True)

    def _do_ticket(self, a: Asked, rooms: Rooms) -> Answer:
        a = self._as(a, "manage_repairs")
        self._need(a, "manage_work_orders", "Your account cannot give work to the facility team; you can report a fault instead.")
        room, ask = self._room(a, rooms, "Prepare {} for a seminar")
        if ask or not room:
            return ask or Answer(NOTHING_CHANGED)
        return self._open_ticket(a, room)

    def _open_ticket(self, a: Asked, room: Dict[str, Any]) -> Answer:
        ticket = self.assets_wo.create_work_order(a.tenant_id, a.role, room["space_id"], " ".join(a.said), source="AI_COPILOT", closes_room=False)
        team = ticket["assigned_role"].replace("_", " ").lower().replace("av ", "A/V ").replace("hvac", "HVAC")
        return Answer(
            f"Opened ticket {ticket['ticket_id']} for {room['code']}, for {team}, due {self._clock(a, ticket['sla_due_at'])}.",
            "create_work_order", args={"room": room["code"], "ticket_id": ticket["ticket_id"]}, changed=True,
        )

    def _do_prepare(self, a: Asked, rooms: Rooms) -> Answer:
        """'Find a seminar hall for 80 people and assign A/V prep': look for rooms, then a ticket for the named one or the best one found."""
        found, best = self._search(a, rooms)
        try:
            a = self._as(a, "manage_repairs")
            self._need(a, "manage_work_orders", "Your account cannot give work to the facility team, so no ticket was opened.")
            if rooms.named(a.text) or rooms.unknown(a.text) or rooms.other_place(rooms.destination(a.text)):
                room, ask = self._room(a, rooms, "Prepare {} for a seminar")
                if ask or not room:
                    return ask or found
                best = room
        except PermissionDeniedError as exc:
            found.text += f" {exc}"
            found.more_tools.append({"tool": "create_work_order", "rbac_status": "DENIED", "reason": str(exc)})
            return found
        if best:
            done = self._open_ticket(a, best)
            found.text += f" {done.text}"
            found.changed = True
            found.more_tools.append({"tool": done.tool, "args": done.args, "rbac_status": "ALLOWED"})
        return found

    def _do_energy(self, a: Asked, rooms: Rooms) -> Answer:
        self._need(a, "manage_bms", "Your account cannot switch equipment; ask the facility team.")
        room, ask = self._room(a, rooms, "Turn off the AC in {}")
        if ask or not room:
            return ask or Answer(NOTHING_CHANGED)
        if re.search(r"\bon\b|\bup\b|\braise\b", re.sub(r"\bon\s+(?:the\s+)?(?:floor|\w+day)\b", "", a.text)) and not re.search(r"\b(?:off|down)\b", a.text):
            return Answer("I can only lower cooling and lights in an empty room, not switch them on. Nothing was switched.", "nothing_changed")
        if re.search(r"\bprojectors?\b", a.text) and not re.search(rf"\b(?!projector){reading.EQUIPMENT}\b", a.text):
            return Answer("I can only lower cooling and lights, not switch a projector. Nothing was switched.", "nothing_changed")
        later = self._only_now(a, "switch equipment in")
        if later:
            return later
        try:
            self.bms.may_throttle(a.tenant_id, a.role, room["space_id"])
            sure = self._sure(a, f"Turn down cooling and lights in {room['code']}?", f"energy:{room['space_id']}")
            if sure:
                return sure
            done = self.bms.throttle_space(a.tenant_id, a.role, room["space_id"])
        except (BMSExclusionViolationError, BMSOccupancyGuardError, BMSValidationRequiredError) as exc:
            return Answer(f"{exc} Nothing was switched.", "bms_throttle", args={"room": room["code"]})
        return Answer(done["message"], "bms_throttle", args={"room": room["code"]}, changed=done["status"] == "THROTTLED")

    def _do_ghost_scan(self, a: Asked, rooms: Rooms) -> Answer:
        a = self._as(a, "see_reports")
        if not ROLE_PERMISSIONS.get(a.role, {}).get("run_analytics"):
            return self._unattended(a)
        sure = self._sure(a, "Look for booked rooms where nobody came, and free those that are empty for too long?", "ghost_scan")
        if sure:
            return sure
        found = self.free_empty_rooms(a.tenant_id)
        freed = [g["room"] for g in found if g["action_taken"].startswith("AUTO")]
        empty = [g["room"] for g in found if g["room"] not in freed]
        texts = [f"{_count(len(freed), 'booked room was', 'booked rooms were')} freed, because nobody came: {_some(freed)}."] if freed else []
        texts += [f"{_count(len(empty), 'booked room looks', 'booked rooms look')} empty: {_some(empty)}."] if empty else []
        return Answer(" ".join(texts) or "No booked room looks empty right now.", "run_ghost_room_evaluation", "GHOST_ROOM_CHECK", {"findings": len(found)}, changed=True)

    def _unattended(self, a: Asked) -> Answer:
        states = self.store.room_states(a.tenant_id)
        codes = sorted(self.store.spaces[i]["code"] for i, s in states.items() if s["live_state"] == "GHOST_CANDIDATE")
        text = f"{_count(len(codes), 'booked room looks', 'booked rooms look')} empty: {_some(codes)}." if codes else "No booked room looks empty right now."
        return Answer(text, "read_ghost_candidates", "GHOST_ROOM_CHECK", {"count": len(codes)})

    def _do_hoarding(self, a: Asked, rooms: Rooms) -> Answer:
        self._need(a, "run_analytics", "Your account cannot run this analysis; ask the facility team or an admin.")
        found = self.hoarding.analyze_and_release(a.tenant_id)["blocks_released_to_overflow_pool"]
        text = (
            f"{_count(found, 'weekly hour')} with classes where the room is mostly empty; they are now in the shared pool." if found
            else "No room is regularly empty during its classes, as far as sensors and check-ins show."
        )
        return Answer(text, "run_space_hoarding_broker", args={"blocks_found": found}, changed=True, may_reword=True)

    # ---- Bookings ----
    def _do_book(self, a: Asked, rooms: Rooms) -> Answer:
        a = self._as(a, "book_rooms")
        self._need(a, "schedule_events", "Your account cannot book rooms; a teacher or an admin can do it for you.")
        if re.search(r"\b(?:every|each|weekly|daily)\b", a.text):
            return Answer("I can book one day at a time, so nothing was booked. Weekly classes come in with the timetable import.", "nothing_changed")
        when = self._when(a)
        people = self._people(a)
        room, no_room = self._booked_room(a, rooms)
        if when is None or when.whole_day:
            day = f" on {when.start:%A}, {when.start.day} {when.start:%B}" if when else ""
            which = "" if room else " And which room?"
            return Answer(f"From when to when{day}? For example 'tomorrow 3 to 4 pm'.{which}", "ask_when", waiting=True)
        notes = list(when.notes)
        end = when.end
        if end is None:
            end = when.start + timedelta(hours=1)
            notes.append("You gave no end, so it is for one hour.")
        if room is None:
            free = self.scheduler.free_rooms(a.tenant_id, when.start.isoformat(), end.isoformat(), people or 1)
            offer = f" Free {campus_when(when.start, end, a.org)}: {_some([self._seats(r) for r in free])}." if free else " No room is free then."
            return Answer((no_room or "Which room?") + offer, "ask_which_room", waiting=True)
        title = self._title(a, rooms)
        if not title:
            notes.append("It is called 'Booking', because you gave no name.")
        if not people:
            notes.append(f"You did not say for how many people, so I counted a full room of {room['capacity']}.")
        try:
            self.scheduler.book_with_preemption(
                a.tenant_id, a.role, title or "Booking", people or room["capacity"], 50, preferred_space_id=room["space_id"],
                require_projector=any(_WITH_PROJECTOR.search(t) for t in a.texts),
                start_time=when.start.isoformat(), end_time=end.isoformat(), title=title, created_by=a.email, move_others=False,
            )
        except RoomInUseError as exc:
            if exc.held and self.scheduler.ask_for_room(a.tenant_id, a.role, room["space_id"], when.start.isoformat(), end.isoformat(), a.email)["told"]:
                return Answer(f"{exc} I told them that you would like it.", "ask_for_room", args={"room": room["code"]}, changed=True)
            return Answer(f"{exc} Nothing was booked. If you want it all the same, book it under 'Find or book a room'.", "nothing_changed")
        except ValueError as exc:  # taken, closed, too small, already over: another room or time can follow
            return Answer(str(exc), "book_space", args={"room": room["code"]}, waiting=True)
        text = f"Booked {room['code']}{f' for {title}' if title else ''}, {campus_when(when.start, end, a.org)}."
        return Answer(" ".join([text, *notes]), "book_space", args={"room": room["code"]}, changed=True)

    def _booked_room(self, a: Asked, rooms: Rooms) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """The room to book, or why there is none yet. 'CS301' in "book A101 for CS301" is a class, not a room."""
        for text in reversed(a.texts):
            rest = reading.read_people(reading.read_time(text, a.now)[1])[1]
            named = rooms.named(rest)
            if len(named) == 1 and not re.search(rf"\b(?:or|and)\s+(?:the\s+)?(?:\w+\s+)?{rooms._PLACE.pattern}", rooms.without(rest)):
                return named[0], None
            if named:
                return None, f"One room at a time, please. Which one: {' or '.join(r['code'] for r in named)}?"
            place = re.split(r"\bfor\b(?!\s+[a-z]{1,5}[-\s]?\d)", rest)[0]
            unknown = [c for c in rooms.unknown(place)] or [c for c in rooms.unknown(rest) if len(a.texts) > 1 and text == a.texts[-1]]
            if unknown and not re.search(r"\broom\s+for\b", rest):
                return None, f"There is no room {unknown[0]} here. Which room?"
        if a.here and (a.at_door or reading.THIS_ROOM.search(a.text)):
            return a.here, None
        return None, None

    def _title(self, a: Asked, rooms: Rooms) -> str:
        """What the booking is for, spelled as it was typed."""
        for said, text in zip(a.said, a.texts, strict=True):
            rest = re.sub(rf"\(\s*\)|{_WITH_PROJECTOR.pattern}", " ", reading.read_people(reading.read_time(text, a.now)[1])[1])
            for building in rooms.buildings:
                rest = re.sub(rf"\b(?:in|at)\s+(?:the\s+)?{re.escape(building['name'].strip().lower())}\b", " ", rest)
            quoted = re.search(r"[\"“]([^\"“”]{2,120})[\"”]", said)
            if quoted:
                return quoted.group(1).strip()
            m = re.search(r"\b(?:called|titled|named)\s+(.+)$", rest)
            rest = re.sub(r"\s+", " ", rooms.without(rest)).strip()
            m = m or re.search(r"\bfor\s+(?!(?:me|us|now|it|for)\b)(?:a\s+|an\s+|the\s+|my\s+|our\s+)?(.+)$", rest)
            m = m or re.match(r"(?:.*?\b)?(?:book|reserve|schedule|plan|arrange|set\s+up)\s+(?:a\s+|an\s+|the\s+|my\s+|our\s+)?(.+?)(?:\s+(?:in|at|on|from|for)\b.*)?$", rest)
            words = re.sub(r"(?:\s+|^)(?:with|in|at|on|from|to|for|and|please|room|the|a)$", "", re.sub(r"[\s,.!:;-]+$", "", m.group(1))) if m else ""
            words = re.sub(r"(?:\s+|^)(?:with|in|at|on|from|to|for|and|please|room|the|a)$", "", words).strip(" ,.'\"")
            if not words or re.fullmatch(r"(?:me\s+)?(?:an?\s+|the\s+)?(?:\w+\s+)?(?:me|rooms?|halls?|space|it|this|that|slot|place|one|something|booking|reservation|in|at|from|on)", words):
                continue
            words = re.split(r"\s+,", words)[0]  # "Schedule a tutorial in S3 tomorrow at 9 am, one hour"
            original = re.search(re.escape(words).replace(r"\ ", r"\s+"), said, re.IGNORECASE)
            return (original.group(0) if original else words)[:120]
        return ""

    def _do_move_booking(self, a: Asked, rooms: Rooms) -> Answer:
        return Answer("I cannot move a booking. Cancel it first, then book the new time or room. Nothing was changed.", "nothing_changed")

    def _do_cancel_booking(self, a: Asked, rooms: Rooms) -> Answer:
        when = self._when(a)
        room = None
        for text in reversed(a.texts):
            rest = reading.read_time(text, a.now)[1]
            if rooms.named(rest):
                if len(rooms.named(rest)) > 1:
                    return Answer("One booking at a time, please. In which room is it?", "ask_which_booking", waiting=True)
                room = rooms.named(rest)[0]
                break
            if rooms.unknown(rest):
                return Answer(f"There is no room {rooms.unknown(rest)[0]} here. In which room is the booking?", "ask_which_booking", waiting=True)
        if room is None and a.here and reading.THIS_ROOM.search(a.text):
            room = a.here
        role = role_at("DELETE /api/v1/scheduler/events/{event_id}", a.role, current_rights())  # their own they can always cancel
        a = replace(a, role=role)
        now = utc_now()
        start, end = (when.start, when.end or when.start + timedelta(minutes=1)) if when else (now, now + timedelta(days=100))
        found = [
            ev for ev in self.store.classes_between(a.tenant_id, max(start, now), end)
            if ev["status"] == "ACTIVE" and (room is None or ev["space_id"] == room["space_id"])
        ] if end > now else []
        titled = [ev for ev in found if class_title(ev).lower() in a.text]  # "cancel the guest lecture"
        rest = " ".join(rooms.without(reading.read_time(t, a.now)[1]) for t in a.texts)
        other_words = re.sub(rf"\b(?:please|cancel|delete|remove|drop|call|off|all|my|our|the|a|an|one|that|this|of|in|at|on|for|from|to|i|want|room|{reading._BOOKED_THING})\b|[^a-z0-9]+", " ", rest).split()
        found = titled or found
        mine = [ev for ev in found if a.email and ev.get("created_by") == a.email]
        only_mine = re.search(r"\b(?:my|our)\b", a.text) or not ROLE_PERMISSIONS.get(a.role, {}).get("manage_hierarchy")
        where = f" in {room['code']}" if room else ""
        if only_mine or mine:
            if not mine:
                hint = f" {class_title(found[0])} is on then, but you did not book it." if len(found) == 1 and room and when else ""
                return Answer(f"I found no booking of yours{where}{' then' if when else ''}.{hint} Nothing was changed.", "cancel_booking", waiting=True)
            found = mine
        if not found:
            return Answer(f"I found no booking{where}{' then' if when else ''}. Nothing was changed.", "cancel_booking", waiting=True)
        if len(found) > 1 or not (room or when or titled) or (other_words and not titled):  # "cancel chemistry", and only physics is booked
            return Answer(f"Which booking? {self._list(a, found)}. Say the room and the time.", "ask_which_booking", waiting=True)
        ev = found[0]
        span = campus_when(ev["start_time"], ev["end_time"], a.org)
        sure = self._sure(a, f"Cancel {class_title(ev)} in {self.store.spaces[ev['space_id']]['code']}, {span}?", f"cancel:{ev['event_id']}")
        if sure:
            return sure
        self.scheduler.cancel(a.tenant_id, a.role, ev["event_id"], a.email)
        code = self.store.spaces[ev["space_id"]]["code"]
        return Answer(
            f"Cancelled: {class_title(ev)} in {code}, {campus_when(ev['start_time'], ev['end_time'], a.org)}.",
            "cancel_booking", args={"room": code}, changed=True,
        )

    # ------------------------------------------------------------------
    # Questions. Nothing below changes anything
    # ------------------------------------------------------------------
    def _answer_question(self, a: Asked, rooms: Rooms, change: Optional[str]) -> Answer:
        text = a.text
        when, rest = reading.read_time(text, a.now)
        if when and not when.now and not when.end and re.search(r"\bbefore\s+(?:\d|noon|midday)", text) and when.start.hour > 8 and reading.is_question(text):  # "Is K15 free tomorrow before 10?"
            when = replace(when, start=when.start.replace(hour=8, minute=0), end=when.start, notes=[*when.notes, "I looked from 08:00 on."])
        if not when and (weekend := re.search(r"\b(next\s+|coming\s+)?weekend\b", text)) and reading.is_question(text) and (_FREE.search(text) or _BUSY.search(text) or _TIMETABLE.search(text)):  # "Is K15 free this weekend?"
            saturday = a.now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=(5 - a.now.weekday()) % 7 if a.now.weekday() < 6 else 6)
            saturday += timedelta(days=7 if (weekend[1] or "").startswith("next") and a.now.weekday() >= 5 else 0)
            when = When(a.now if a.now > saturday else saturday, saturday + timedelta(days=2), whole_day=True)
        named = rooms.named(rest)
        if len(named) == 1 and (i_am := re.match(r"(?:hi|hello|hey)?[\s,]*(?:i'm|i\s+am|we're|we\s+are|i\s+stand|we\s+stand)\s+(?:now\s+|just\s+|currently\s+|standing\s+)*(?:in|at|near|outside)\s+[^.,;!?]{2,30}[.,;!]\s*(?:and\s+)?(?=(?:where|how|which|what|is|are|can|who|when)\b)", a.said[0], re.IGNORECASE)):
            rest_of_it = a.said[0][i_am.end():]
            if not rooms.named(reading.plain(rest_of_it)) and not _OF_THAT_ROOM.search(reading.plain(rest_of_it)):  # "I'm in E02. Where is the porter's desk?"
                return self._answer_question(replace(a, said=[rest_of_it], here=named[0], confirmed=None), rooms, None)
        if len(named) in (1, 2) and not change and (both := self._the_room_and_another(a, rooms, text, when, named)):
            return both
        if len(named) == 1 and not change and (the_one := re.search(r"\bthe\s+(largest|biggest|smallest)\s+(?:room|hall|classroom)\b", a.said[0], re.IGNORECASE)) and re.search(r"\b(?:or|than)\b", text):
            houses = {b["building_id"] for b in rooms.building_named(text)[0]}  # "Which is bigger, the largest room in Reef House or K13?"
            some = [r for r in rooms.all if r["type"] not in LEISURE_SPACE_TYPES | HOME_SPACE_TYPES and (not houses or r["building_id"] in houses)]
            best = sorted(some, key=lambda r: (r["capacity"] if the_one[1].lower() == "smallest" else -r["capacity"], r["code"]))[:1]
            if best and best[0]["code"] != named[0]["code"]:
                in_house = re.match(r"\s+(?:in|of)\s+(?:the\s+)?.+?(?=\s*,|\s+(?:or|than|and|(?:much\s+)?(?:bigger|larger|smaller|roomier))\b|[?.!]|$)", a.said[0][the_one.end():], re.IGNORECASE) if houses else None
                rest_of_it = a.said[0][the_one.end() + (in_house.end() if in_house else 0):]
                return self._answer_question(replace(a, said=[f"{a.said[0][:the_one.start()]}{best[0]['code']}{rest_of_it}"], confirmed=None), rooms, None)
        if not named and not change and (both := self._a_class_and_its_room(a, rooms)):
            return both
        ranked = re.search(r"\b(?:used\s+(?:the\s+)?(?:most|least)|most\s+(?:popular|used)|least\s+used|busiest|quietest|loudest|warmest|coldest|coolest|brightest|cleanest)\b", text)
        if ranked and not named and re.search(r"\b(?:which|what)\s+(?:is\s+(?:the|your|our)\s+)?(?:\w+\s+){0,2}(?:rooms?|halls?|classrooms?)\b", text) and not _FREE.search(text) and not self._in_documents(a, ranked[0].split()[-1] if len(ranked[0].split()) == 1 else f"{ranked[0]} room", one_word=False):
            return Answer("I do not know that: nobody has entered it for the rooms. I know how many seats each one has, whether it has a projector and what is booked there.", "room_status")
        polite = _MAY_I.match(text)
        wanted = reading.asked_change(text[polite.end():]) if polite else None
        if wanted or change not in (None, "fault", "ghost_scan"):
            return self._how_to_say_it(a, rooms, wanted or change or "", named, when)
        if _CANNOT.match(text):
            return Answer("I cannot do that from here, so nothing was changed. Please use the screen for it.", "nothing_changed")
        if self.year and not change and not a.door_tablet and reading.is_question(text) and not _FREE.search(text) and not named and (events := self.year.named(a.tenant_id, text)):
            return Answer(" ".join(self._event(e) for e in events[:SHOWN]), "year_calendar")
        if _HOLIDAY.search(text) and not _FREE.search(text) and not named:
            return self._holidays(a, when)
        if not named and (the_one := _THE_EXTREME.search(text)) and (_FREE.search(text) or _BUSY.search(text)):  # "Is the biggest room free now?"
            inside = {b["building_id"] for b in rooms.building_named(text)[0]}
            some = [r for r in rooms.all if r["type"] not in LEISURE_SPACE_TYPES | HOME_SPACE_TYPES and (not inside or r["building_id"] in inside)]
            size = (min if the_one[1] == "smallest" else max)((r["capacity"] for r in some), default=0)
            named = [r for r in some if r["capacity"] == size][:3]
        usable = bool((not when or when.now) and _CAN_USE.search(text) or when and when.now and not named and self._people(a) and re.search(r"\b(?:which|what|any|is\s+there|are\s+there)\b[^?]*\brooms?\b", text))  # "Which rooms can I use now that have more than 30 seats?"
        place = None if named else self._about_places(a, rooms, text, when)
        if place:
            return place
        if (not when or when.now) and not (usable or _FREE.search(text) or _BUSY.search(text) or _MINE.search(text)):
            inside = [b["name"] for b in rooms.building_named(text)[0]]
            some = [r for r in rooms.all if r["type"] not in LEISURE_SPACE_TYPES | HOME_SPACE_TYPES and (not inside or self.store.buildings.get(r["building_id"], {}).get("name") in inside)]
            sizes = about_sizes(text, some, named, {b["name"]: [r for r in some if r["building_id"] == b["building_id"]] for b in rooms.buildings if not is_place(b)}, inside, lambda found: _some(list(map(self._seats, found))))
            if sizes:
                return Answer(sizes, "rooms_by_size")
        if more := self._yes_or_no_about(a, rooms, text, when, named):
            return more
        if len(named) == 1 and not when and _ROOM_FACTS.search(text) and re.search(r"\bwhere\s+is\s+it\b|^where\s+is\b", text):  # the facts of a room say where it is as well
            return Answer(self._about_room(a, named[0], text, None), "room_status", args={"rooms": [named[0]["code"]]})
        if DIRECTIONS.search(text) and not re.search(r"\bhow\s+(?:do|can|could|would)\s+(?:i|we|you)\s+get\s+(?:a|an|my|some|one|hold)\b", text) and not (_MINE.search(text) or _FREE.search(text) and not named):
            return self._directions(a, rooms, text)
        if _MINE.search(text) and not re.match(r"(?:so\s+|and\s+)?(?:may|can|could|am|are)\s+(?:i|we)\b.*\bin\s+(?:my|our)\s+(?:own\s+)?room\b", text) and not (_HOLD_MINE.search(text) and when and len(named) == 1):
            return self._my_bookings(a, when)
        if re.search(r"\b(?:ghost|no[\s-]?shows?)\b", text):
            return self._unattended(a)
        if named or (a.here and (a.door_tablet or reading.THIS_ROOM.search(text))):
            chosen = named or [a.here]
            if len(chosen) > 3:
                return Answer(rooms.which_of(named) or "Please ask about three rooms at most.")
            answers = [_yes_or_no(text, self._about_room(a, room, text, when)) for room in chosen if room]
            if room_answers.who_it_is(text):  # "Who booked B20 tomorrow?"
                answers.append("I cannot see who it is, only what is booked.")
            return Answer(" ".join(answers), "room_status", args={"rooms": [r["code"] for r in chosen if r]})
        if _SUMMARY.search(text) or _FREE_AND_BUSY.search(text) and not named and (not when or when.now):
            return self._briefing(a, rooms)
        if re.search(r"\bright[\s-]?siz\w*|\bpredictive\b|\boptimi[sz]e", text):
            return self._right_sizing(a)
        if re.search(r"\b(?:bms|hvac|energy|kwh|electricity\s+use)\b", text):
            return self._energy(a)
        if _REPAIRS.search(text) and not _FREE.search(text) and not _HOW_REPAIRS_GO.search(text):
            return self._open_repairs(a)
        unknown = rooms.unknown(reading.read_people(rest)[1])
        if unknown and (_FREE.search(text) or _BUSY.search(text) or _TIMETABLE.search(text) or _ROOM_FACTS.search(text)):
            return Answer(f"There is no room {unknown[0]} here{'. The codes look like ' + rooms.example if rooms.example else ''}.")
        if re.search(r"\b(?:in\s+use|busy|occupied|taken|booked)\b", text) and re.search(r"\b(?:rooms?|halls?|spaces?|how\s+many|what|which)\b", text) and not _FREE.search(text) or _NOT_FREE.search(text) and not named:
            return self._in_use(a, rooms, when)
        if _HOW_MANY_ROOMS.search(text) and not _FREE.search(text):
            return self._briefing(a, rooms)
        houses = rooms.building_named(text)[0]
        if len(houses) == 1 and _SEATS_OF_ALL.search(text) and not _FREE.search(text) and not when:
            inside = [r for r in rooms.all if r["building_id"] == houses[0]["building_id"] and r["type"] not in HOME_SPACE_TYPES]
            if inside:
                return Answer(f"{houses[0]['name']} has {sum(r['capacity'] for r in inside)} seats in {_count(len(inside), 'room')}: {_some(list(map(self._seats, inside)))}.", "rooms_of_building")
        extreme = _EXTREME.search(text)
        if (_FREE.search(text) or extreme and usable) and (extreme and re.search(r"\b(?:which|what|where)\b", text) or re.search(r"\bfree\s+(?:the\s+)?longest\b|\blongest\b[^?]*\bfree\b", text)) and not rooms.named(text):
            free = [r for r in self.scheduler.free_rooms(a.tenant_id, when.start.isoformat() if when and not when.now else None, when.end.isoformat() if when and when.end else None) if not houses or r["building_id"] in {b["building_id"] for b in houses}]
            people = self._people(a)
            free = [r for r in free if r["capacity"] >= (people or 1)]
            if free and not (when and when.whole_day):  # "What is the biggest free room now?", "Which room is free longest?"
                least = extreme and (extreme.group(1) == "smallest" or "fewest" in extreme.group(1))
                order = sorted(free, key=lambda r: ((r["capacity"] if least else -r["capacity"]) if extreme else 0, r["code"])) if extreme else sorted(free, key=lambda r: (r["free_until"] is not None, r["code"]) if not r["free_until"] else (True, r["free_until"]))
                best = [r for r in order if (r["capacity"] == order[0]["capacity"] if extreme else r["free_until"] == order[0]["free_until"])]
                until = f", free until {self._clock(a, best[0]['free_until'])}" if best[0]["free_until"] else ""
                span = "now" if not when or when.now else campus_when(when.start, when.end or when.start + timedelta(hours=1), a.org)
                how = f"The {'smallest' if least else 'largest'} free room" if extreme else "Free the longest"
                what = f"{how}{f' for {people} people' if people else ''} {span}{' is' if len(best) == 1 else ' are'}" if extreme else f"{how} {'is' if len(best) == 1 else 'are'}"
                return Answer(f"{what} {_some(list(map(self._seats, best)))}{until if extreme or until else ', with nothing booked in the next 24 hours'}.", "find_available_spaces", args={"min_capacity": people, "result_count": len(best)})
        if extreme and not (usable or _FREE.search(text)) and (thing := re.search(r"\b(?:biggest|largest|smallest)\s+([a-z]+)", text)) and not (
            _ABOUT_ROOMS.search(thing[1]) or thing[1] in _SAID_OF_ROOMS or thing[1] in _AFTER_LARGEST or any(thing[1] in str(r["type"]) for r in rooms.all)):
            return self._help(a, rooms)  # "What is the largest bottle you sell?"
        if extreme and not (usable or _FREE.search(text)):
            return self._by_size(rooms, text, "largest" if "most" in extreme.group(1) else "smallest" if "fewest" in extreme.group(1) else extreme.group(1))
        if not _FREE.search(text) and not when and _ALL_ROOMS.search(text):
            found = self._search(a, rooms, only_free=False)[0]
            return replace(found, tool="rooms_of_building") if houses and text.startswith("what") else found
        if re.search(r"\b(?:which|what)\s+(?:room|hall|lab|classroom)\b.*\b(?:class|lecture|lesson|seminar)\b|\b(?:which|what)\s+(?:room|hall|lab|classroom)\s+(?:is|will|are)\s+(?!free|empty|available)[\w\s]{4,40}\s(?:in|be|held)\b", text) and (taught := self._where_is_class(a, text)):
            return taught
        if re.search(r"\b(?:which|what)\s+(?:room|hall|lab|classroom)\s+(?:has|hosts|gets|got)\b", text) and not _FREE.search(text) and (taught := self._where_is_class(a, text)):  # "Which room has Chemistry tomorrow?"
            return taught
        if re.search(r"\b(?:average|on\s+average|mean\s+(?:size|number)|half\s+as|twice\s+as|double\s+the)\b", text):
            return self._help(a, rooms)
        if usable or _FREE.search(text) or _SEARCH.search(text) or _A_QUIET_PLACE.search(text) or (self._people(a) and (houses or re.search(r"\b(?:rooms?|halls?|spaces?|classrooms?|somewhere|venues?)\b", text) or when and re.search(r"\b(?:have|got|is\s+there|find)\b.*\b(?:anything|something)\b", text))):
            found = self._search(a, rooms)[0]
            whole_day = bool(when and when.whole_day and found.tool == "find_available_spaces")
            return replace(found, waiting=True) if whole_day else found  # "3 to 4 pm" may follow
        taught = self._where_is_class(a, text)
        if taught:
            return taught
        if _TIMETABLE.search(text) and when and not _IS_IT_OPEN.search(text):
            return self._what_is_on(a, rooms, when)
        return self._help(a, rooms)

    def _yes_or_no_about(self, a: Asked, rooms: Rooms, text: str, when: Optional[When], named: List[Dict[str, Any]]) -> Optional[Answer]:
        """What backend/room_answers.py knows: whether a group fits, which room is larger, where one is; and what nobody has entered anywhere."""
        if reading.FAULT.search(text) or len(named) > 3:
            return None
        houses = rooms.building_named(text)[0]
        listed = lambda found: _some(list(map(self._seats, found)))  # noqa: E731
        if not named:
            if when and not when.now or _FREE.search(text) or _BUSY.search(text):
                return None
            if len(houses) == 1 and not is_place(houses[0]):
                floors = [f["name"] for f in self.store.floors.values() if f["building_id"] == houses[0]["building_id"]]
                if said := room_answers.floors_of(text, houses[0]["name"], floors):
                    return Answer(said, "rooms_of_building")
            inside = {b["building_id"] for b in houses}
            some = sorted((r for r in rooms.all if r["type"] not in LEISURE_SPACE_TYPES | HOME_SPACE_TYPES and (not inside or r["building_id"] in inside)), key=lambda r: r["capacity"])
            floor_name = lambda r: self.store.floors.get(r.get("floor_id", ""), {}).get("name", "")  # noqa: E731
            said = room_answers.of_exactly(text, some, listed) or room_answers.without_projector(text, some, listed) or room_answers.with_projector(text, some, listed) or room_answers.on_a_floor(text, some, floor_name, listed) or room_answers.the_floors(text, some, floor_name)
            return Answer(said, "rooms_by_size") if said else None
        if room_answers.nothing_is_known(text):
            return self._help(a, rooms)
        free, people, codes = _FREE.search(text) or _BUSY.search(text), reading.read_people(text)[0] or room_answers.a_class_of(text), {"rooms": [r["code"] for r in named]}
        if left := room_answers.seats_left(text, named):
            return Answer(left, "room_status", args=codes)
        people = room_answers.in_groups(text) or people
        fits = room_answers.does_it_fit(text, named, people)
        if fits:
            return Answer(f"{fits} {self._about_room(a, named[0], text if when else 'is it free', when)}" if free or when else fits, "room_status", args=codes)
        if len(named) == 1 and _FREE.search(text) and not (when and when.whole_day) and (kind := room_answers.than_this_one(text)):
            size = named[0]["capacity"]
            found = [r for r in self.scheduler.free_rooms(a.tenant_id, when.start.isoformat() if when and not when.now else None, when.end.isoformat() if when and when.end else None) if (r["capacity"] > size if kind == "larger" else r["capacity"] < size)]
            span = "now" if not when or when.now else campus_when(when.start, when.end or when.start + timedelta(hours=1), a.org)
            return Answer(f"{'Larger' if kind == 'larger' else 'Smaller'} than {self._seats(named[0])} and free {span}: {listed(found)}." if found else f"No room that is {kind} than {self._seats(named[0])} is free {span}.", "find_available_spaces", args={"result_count": len(found)})
        if free or when and not when.now:
            return None
        place = lambda r: (self.store.buildings.get(r["building_id"], {}).get("name", ""), self.store.floors.get(r.get("floor_id", ""), {}).get("name", ""))  # noqa: E731
        said = room_answers.which_of_two(text, named, people) or room_answers.where_it_is(text, named, [b["name"] for b in houses], place)
        if not said and (thing := room_answers.thing_in_a_room(text)) and self._in_documents(a, thing, one_word=True):
            return self._help(a, rooms)  # a document speaks of it
        said = said or room_answers.what_is_in_it(text, named) or len(named) > 1 and " ".join(room_answers.does_it_fit(text, [room], people) for room in named).strip() or ""  # "Can K03 take 40 people? And B11?"
        return Answer(said, "room_status", args=codes) if said else None

    def _a_class_and_its_room(self, a: Asked, rooms: Rooms) -> Optional[Answer]:
        """ "What time is pottery tomorrow, and is the room big enough for 50?": the second part means the room that the timetable names for the first."""
        parts = re.match(r"(.+?)\s*[,;?]*\s+and\s+(.*?)\b(?:the|that)\s+room\b(.*)$", a.said[0], re.IGNORECASE)
        if not parts or not re.match(r"(?:is|does|how|has|will|where)\b", parts[2], re.IGNORECASE):
            return None
        first = self._answer_question(replace(a, said=[parts[1] + "?"], confirmed=None), rooms, None)
        codes = {r["code"] for r in rooms.named(reading.plain(first.text))} if first.tool == "timetable" else set()
        if len(codes) != 1:
            return None
        second = self._answer_question(replace(a, said=[f"{parts[2]}{codes.pop()}{parts[3]}"], confirmed=None), rooms, None)
        return replace(first, text=f"{first.text} {second.text}", args={**first.args, **second.args}) if second.tool == "room_status" else None

    def _the_room_and_another(self, a: Asked, rooms: Rooms, text: str, when: Optional[When], named: List[Dict[str, Any]]) -> Optional[Answer]:
        """ "Is K15 free now, and if not, which room is?", "Is B20 larger than K15, and is it free now?": the second part asks about another room, or only about the first one."""
        said = a.said[0]
        if len(named) == 2:
            parts = re.match(r"(.+?)[,.;?!]*\s+and\s+((?:is|are)\s+(?:it|that\s+one|the\s+(?:larger|bigger|first)\s+one)\b.+)$", said, re.IGNORECASE)
            first = parts and self._answer_question(replace(a, said=[parts[1] + "?"], confirmed=None), rooms, None)
            if not parts or not first or first.tool != "room_status" or not _FREE.search(reading.plain(parts[2])):
                return None
            it = max(named, key=lambda r: r["capacity"]) if re.search(r"\b(?:larger|bigger)\s+one\b", parts[2], re.IGNORECASE) else named[0]
            return replace(first, text=f"{first.text} {self._about_room(a, it, reading.plain(parts[2]), when)}")
        said = re.sub(r"^(?:and\s+|so\s+)?if\s+((?:the\s+|room\s+)*[\w-]+)\s+(?:is\s+not\s+(?:free|available)|isn't\s+(?:free|available)|is\s+(?:taken|booked|busy|full|occupied))\b(?:\s+(now|then))?\s*,?\s*", r"Is \1 free \2, and if not, ", said, flags=re.IGNORECASE)
        found = _IF_NOT.search(said)
        if not found or not found.start() or re.search(r"\b(?:when|how)\b", found[0], re.IGNORECASE) or not re.search(r"\b(?:rooms?|halls?|ones?|else|other|another|free|is|size|enough|sit|go|take|use|have)\b", found["rest"], re.IGNORECASE):
            return None
        first = self._answer_question(replace(a, said=[said[: found.start()] + "?"], confirmed=None), rooms, None)
        if first.tool != "room_status":
            return None
        if not re.match(r"No\b", first.text) and not re.search(rf"\b{re.escape(named[0]['code'])} is (?:booked|taken|in use|closed)\b", first.text):
            return first
        rest = reading.plain(found["rest"])
        least = max(reading.read_people(text)[0] or room_answers.a_class_of(text) or 1, named[0]["capacity"] if _AS_LARGE.search(rest) else 1)
        if _FREE.search(text) or when:
            others = self.scheduler.free_rooms(a.tenant_id, when.start.isoformat() if when and not when.now else None, when.end.isoformat() if when and when.end else None)
        else:
            others = sorted((r for r in rooms.all if r["type"] not in LEISURE_SPACE_TYPES | HOME_SPACE_TYPES), key=lambda r: r["capacity"])
        houses = {b["building_id"] for b in rooms.building_named(rest)[0]}
        fit = [r for r in others if r["capacity"] >= least and r["code"] != named[0]["code"] and (not houses or r["building_id"] in houses)]
        what = "free" if _FREE.search(text) or when else "large enough"
        return replace(first, text=f"{first.text} {'These are' if len(fit) != 1 else 'This one is'} {what}: {_some(list(map(self._seats, fit)))}." if fit else f"{first.text} No other room is {what}.")

    def _clock(self, a: Asked, moment: Any) -> str:
        """A moment in campus time, with the day unless it is today."""
        at = parse_iso(moment).astimezone(a.now.tzinfo)
        return f"{at:%H:%M}" if at.date() == a.now.date() else f"{at:%a} {at.day} {at:%b}, {at:%H:%M}"

    @staticmethod
    def _seats(room: Dict[str, Any]) -> str:
        return f"{room['code']} ({room['capacity']} {capacity_in(room)})"

    def _by_size(self, rooms: Rooms, text: str, extreme: str) -> Answer:
        """'Which is the largest classroom?' Only that kind of room is meant, and a field or a hostel room only when it is named."""
        kinds = {r["type"]: str(r["type"]).replace("_", " ") for r in rooms.all}
        kind = next((t for t, words in kinds.items() if re.search(rf"\b{re.escape(words)}s?\b", text)), None)
        some = [r for r in rooms.all if (r["type"] == kind if kind else r["type"] not in LEISURE_SPACE_TYPES | HOME_SPACE_TYPES)] or rooms.all
        homes = {b["building_id"] for b in rooms.building_named(text)[0]}
        some = [r for r in some if r["building_id"] in homes] or some
        what = f"{kinds[kind] if kind else 'room'}"
        for_so_many = re.search(r"\b(?:fits?|holds?|seats?|takes?|for|accommodates?)\s+(?:a\s+(?:class|group)\s+of\s+|us\s+)?(\d{1,4})\b", text)
        if for_so_many and extreme == "smallest":  # "What is the smallest room that fits 20?"
            n = int(for_so_many[1])
            some = [r for r in some if r["capacity"] >= n]
            if not some:
                return Answer(f"No {what} has {n} seats.")
            best = min(some, key=lambda r: (r["capacity"], r["code"]))
            return Answer(f"The smallest {what} for {n} people is {self._seats(best)}.")
        by_size = sorted(some, key=lambda r: (r["capacity"] if extreme == "smallest" else -r["capacity"], r["code"]))
        nth = re.search(r"\b(second|2nd|third|3rd|next)[\s-]+(?:largest|biggest|smallest|most\s+seats|fewest\s+seats)\b|\b(after)\s+the\s+(?:largest|biggest|smallest)\b", text)
        if nth and len(by_size) > (at := 2 if (nth[1] or "")[:1] in ("t", "3") else 1):  # "What is the second largest room?"
            return Answer(f"The {'third' if at == 2 else 'second'} {extreme} {what} is {self._seats(by_size[at])}.")
        by_size = by_size[:3]
        return Answer(f"The {extreme} {what} is {self._seats(by_size[0])}." if len(by_size) == 1 else f"The {extreme} {what}s are: {', '.join(map(self._seats, by_size))}.")

    def _list(self, a: Asked, classes: List[Dict[str, Any]]) -> str:
        return "; ".join(
            f"{class_title(ev)} in {self.store.spaces[ev['space_id']]['code']}, {campus_when(ev['start_time'], ev['end_time'], a.org)}" for ev in classes[:SHOWN]
        ) + (f"; and {len(classes) - SHOWN} more" if len(classes) > SHOWN else "")

    def _how_to_say_it(self, a: Asked, rooms: Rooms, wanted: str, named: List[Dict[str, Any]], when: Optional[When]) -> Answer:
        """'Can you release A101?' and 'How do I book a room?' are questions, so nothing is done; say how to ask for it."""
        code = named[0]["code"] if named else rooms.example
        text = "I have not changed anything."
        if wanted == "book" and named and when and not when.whole_day:
            text += " " + self._about_room(a, named[0], a.text, when)
        examples = {
            "book": "Book {} tomorrow 3 to 4 pm", "release": "Release {}", "check_in": "Check in to {}", "cancel_booking": "Cancel my booking in {} tomorrow",
            "energy": "Turn off the AC in {}", "ticket": "Prepare {} for a seminar",
        }.get(wanted, "Report a broken projector in {}")
        polite = _MAY_I.match(a.text)
        if named and polite and len(a.said[0]) == len(a.text):  # their own words, as an instruction
            example = re.split(r",?\s+or\s+(?:is|are|do|does|did|will|has|have)\b", a.said[0][polite.end():])[0].rstrip(" ?.!,")
            text += f" To do it, say '{example[:1].upper()}{example[1:]}'."
        elif code:
            text += f" To do it, say it directly, for example '{examples.format(code)}'."
        return Answer(text, "question_guard", "READ_ONLY_GUARD", args={"rooms": [code]} if wanted == "book" and named and polite else {})

    def _directions(self, a: Asked, rooms: Rooms, text: str) -> Answer:
        named = rooms.named(text)
        start: Optional[Dict[str, Any]] = None
        if len(named) == 2 and (way_from := re.search(r"\bfrom\s+(?:the\s+)?(?:room\s+)?([\w-]+(?:\s+\d+)?)", text)) and len(from_here := [r for r in rooms.named(way_from[1])]) == 1:  # "How do I get from K03 to B20?"
            start, named = from_here[0], [r for r in named if r["space_id"] != from_here[0]["space_id"]]
        which = rooms.which_of(named)
        if which:
            return Answer(which, "ask_which_room")
        room = named[0] if len(named) == 1 else None if named or rooms.unknown(text) and not rooms.by_number(text) else rooms.by_number(text)
        m = _DIRECTIONS_TO.search(text)
        wanted = re.sub(r"[?.!,]+$", "", m.group(1)).strip() if m else ""
        if wanted in ("this room", "this space", "here", "current room", "the room", "room", "me"):
            wanted = ""
        if room is None and not wanted and a.here and (a.at_door or reading.THIS_ROOM.search(text)):
            room = a.here
        if room:
            way = self.store.get_space_navigation(a.tenant_id, room["space_id"])["step_by_step"]
            begin = (start or a.here or {}).get("space_id", "") if (start or a.here) and (start or a.here or {})["building_id"] == room["building_id"] else ""
            inside = Ways(self.store).way(a.tenant_id, room["space_id"], begin)["parts"][0]
            if inside["on_plan"]:
                way = " ".join([f"{room['code']} is in {inside['building']}.", *inside["steps"]])
            name = f" ({room['name']})" if room["name"] != room["code"] else ""
            return Answer(
                f"Directions to {room['code']}{name}: {way}", "space_wayfinding", "WAYFINDING", {"room": room["code"]},
                ui_action={"type": "open_nav", "space_id": room["space_id"], "room_code": room["code"]},
            )
        buildings, _ = rooms.building_named(wanted)
        if len(buildings) == 1:
            details = self.store.building_details(buildings[0])
            words = [f"{buildings[0]['name']}: {details['address'] or 'no address has been entered'}."]
            if details["entrance_landmark"]:
                words.append(f"Entrance: {details['entrance_landmark']}.")
            return Answer(" ".join(words), "building_wayfinding", "WAYFINDING")
        taught = self._where_is_class(a, text)
        if taught:
            return taught
        if wanted:
            return Answer(f"I couldn't match '{wanted}' to a room here. Please say one room code{rooms.such_as()}.", "space_wayfinding", "WAYFINDING")
        return Answer(f"Please name a room code{rooms.such_as()}, and I will tell you where it is.", "space_wayfinding", "WAYFINDING")

    def _where_is_class(self, a: Asked, text: str) -> Optional[Answer]:
        """'Where is Chemistry tomorrow at 10?': the classes with this name, at that time or in the next 7 days."""
        asks_room = re.search(r"\b(?:where|(?:which|what)\s+(?:room|hall|lab|classroom))\b", text)
        asks_time = re.search(r"\bhow\s+long\s+(?:does|is|will)\b.*\b(?:go(?:ing)?\s+on|last|run|be)\b", text) or re.search(r"\b(?:when|what\s+time)\b", text) and re.search(r"\b(?:class|lecture|lesson|seminar|today|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b", text)
        if not asks_room and not asks_time or re.search(r"\b(?:exams?|tests?|deadline|register|sign\s+up|apply|results?)\b", text):
            return None
        when, rest = reading.read_time(text, a.now)
        start = when.start if when and not when.now else a.now
        end = when.end or when.start + timedelta(hours=1) if when else start + timedelta(days=7)
        said = set(re.findall(r"\w{4,}", rest)) - {"where", "class", "classes", "lecture", "lesson", "seminar", "course", "exam", "hall", "room", "place", "take", "takes", "held", "which", "what", "when", "time", "start", "starts", "begin", "begins", "does", "tomorrow", "today"}
        found = [ev for ev in self.store.classes_between(a.tenant_id, start, end) if ev["status"] == "ACTIVE" and set(re.findall(r"\w{4,}", class_title(ev).lower())) & said]
        return Answer(f"{self._list(a, found)}.", "timetable") if found else None

    # ---- A cafe, a playground, parking ... (backend/amenities.py) ----
    def _about_places(self, a: Asked, rooms: Rooms, text: str, when: Optional[When]) -> Optional[Answer]:
        """Where a place is, when it is open and what there is. None when the sentence is about something else."""
        text = re.sub(r"\bat\s+a\s+(?:stretch|time)\b|\bin\s+a\s+row\b|\bstay\s+(?=(?:in|at)\s+(?:the|a|this)\s+(?!(?:\w+\s+)?(?:hostel|hotel|guest|dorm\w*|flat|residence)))", "", text)  # "How long can I stay in the lab?"
        every = re.search(r"\b(?:amenit(?:y|ies)|facilities)\b", text)
        kinds = [] if every else asked_kinds(text)
        places = [{**b, **self.store.building_details(b)} for b in rooms.buildings if is_place(b)]
        whole = {b["building_id"] for b in rooms.whole_names(text)}
        called = whole or {b["building_id"] for b in rooms.building_named(text)[0]}
        of_kind = [p for p in places if every or p["kind"] in kinds]
        # The whole name counts first, then the kind that is asked for (of several of them, the one that is named), then one word of a name.
        meant = [p for p in places if p["building_id"] in whole] if whole else [p for p in of_kind if p["building_id"] in called] or of_kind if every or kinds else [p for p in places if p["building_id"] in called]
        to_do = wants_to_do(text)
        if not (every or kinds or meant) or _FREE.search(text) or not (to_do or _ABOUT_PLACE.search(text)):
            return None
        if not meant:
            types = {KINDS[k].unit_type for k in kinds} | set(kinds)
            if called or any(r["type"] in types or any(re.search(rf"\b{re.escape(KINDS[k].title.lower())}\b", r["name"].lower()) for k in kinds) for r in rooms.all):
                return None  # a building or a room of this name or kind
            if self.knowledge is not None and self.knowledge.quote(a.tenant_id, a.role, text):
                return None  # nobody has added it as a place, but a document speaks about it
            what = f"no {KINDS[kinds[0]].title.lower()}" if len(kinds) == 1 else "no place for that" if kinds else "no place besides the buildings"
            return Answer(f"There is {what} here that I know of. Your admin can add places under Find your way.", "campus_places")
        house = a_house_of_prayer(text) if not whole and kinds == ["prayer_room"] else ""
        theirs = [p for p in meant if house in f"{p['name']} {p.get('kind_name') or ''}".lower()]
        first = f"There is no {house} here that I know of. " if house and not theirs else ""
        meant = sorted(theirs or meant, key=lambda p: p["name"])
        if every or len(meant) > 4:
            listed = [f"{p['name']} ({shown(p, a.now)['title'].lower()})" for p in meant]
            return Answer(f"{_count(len(meant), 'place')} on the campus besides the buildings: {_some(listed)}.", "campus_places")
        asks_hours = _OPENING.search(text) or to_do and any(p.get("opens") for p in meant)
        yes_no = len(meant) == 1 and bool(to_do or re.match(r"(?:is|are)\b", text))
        again_and_again = reading.days_of_every_week(text)
        said = [self._on_these_days(a, p, text, again_and_again, yes_no) if asks_hours and again_and_again and p.get("opens")
                else self._open_when(a, p, when, yes_no) if asks_hours else self._this_place(a, p) for p in meant]
        return Answer(first + " ".join(said), "campus_places", args={"places": [p["name"] for p in meant]})

    def _shut(self, place: Dict[str, Any]) -> bool:
        """Closed for repairs, all of it."""
        floors = {f["floor_id"] for f in self.store.floors.values() if f["building_id"] == place["building_id"]}
        states = [z["status"] for z in self.store.zones.values() if z["floor_id"] in floors]
        return bool(states) and "ACTIVE" not in states

    def _open_when(self, a: Asked, place: Dict[str, Any], when: Optional[When], yes_no: bool) -> str:
        name, hours = place["name"], hours_in_words(place)
        now = when is None or when.now
        if now and self._shut(place):
            return f"{'No, ' if yes_no else ''}{name} is closed for repairs at the moment."
        if not hours:
            return f"Nobody has entered when {name} is open."
        if not now and when.whole_day:
            days = place.get("open_days")
            open_then, then = days is None or when.start.weekday() in days, f"on {when.start:%A}"
        else:
            open_then = bool(is_open(place, a.now if now else when.start))
            then = "now" if now else f"on {when.start:%A} at {when.start:%H:%M}"
        after = opens_next(place, a.now) if now and not open_then else None
        again = f" It opens again on {after:%A} at {after:%H:%M}." if after else ""
        return f"{('Yes, ' if open_then else 'No, ') if yes_no else ''}{name} is {'open' if open_then else 'closed'} {then}. Its times: {hours}.{again}"

    def _on_these_days(self, a: Asked, place: Dict[str, Any], text: str, days: List[int], yes_no: bool) -> str:
        """'Is it open on Sundays?', 'at weekends', 'every Friday at 7 pm': about every one of these days, not about today."""
        moment = reading.read_time(reading.one_of_them(text, days), a.now)[0]
        clock = f" at {moment.start:%H:%M}" if moment and not moment.whole_day and not moment.now else ""
        open_days = [d for d in days if (is_open(place, moment.start + timedelta(days=(d - moment.start.weekday()) % 7)) if moment and clock
                                         else place.get("open_days") is None or d in place["open_days"])]
        shut_days = [d for d in days if d not in open_days]
        parts = [f"{word} on {reading.every(some)}{clock}" for word, some in (("open", open_days), ("closed", shut_days)) if some]
        begin = ("" if not yes_no else "Yes, " if not shut_days else "No, " if not open_days else "Not on all of them: ")
        repairs = " It is closed for repairs at the moment." if self._shut(place) else ""
        return f"{begin}{place['name']} is {', '.join(parts)}. Its times: {hours_in_words(place)}.{repairs}"

    def _this_place(self, a: Asked, place: Dict[str, Any]) -> str:
        words = shown(place, a.now)
        said = [f"{place['name']} is a {words['title'].lower()}{', for ' + words['holds'] if words['holds'] else ''}."]
        if place["address"]:
            said.append(f"Address: {place['address']}.")
        if place["entrance_landmark"]:
            said.append(f"Entrance: {place['entrance_landmark']}.")
        if self._shut(place):
            said.append("It is closed for repairs at the moment.")
        elif words["hours"]:
            said.append(f"Open {words['hours']}.")
        if place["latitude"] is not None:
            said.append("Find your way has the map links to it.")
        elif not place["address"] and not place["entrance_landmark"]:
            said.append("Nobody has entered where it is.")
        return " ".join(said)

    # ---- One room ----
    def _about_room(self, a: Asked, room: Dict[str, Any], text: str, when: Optional[When]) -> str:
        if _WHEN_FREE.search(text) and (_FREE.search(text) or _BUSY.search(text)) and not (when and not when.now):
            return self._free_from(a, room)
        asks_free = _FREE.search(text) or _BUSY.search(text)
        if reading.FAULT.search(text) or _REPAIRS.search(text) or re.search(rf"\b{reading.EQUIPMENT}\b", text) and re.search(r"\bwork", text):
            return self._repairs_of(a, room)
        if (_ROOM_FACTS.search(text) or _FITS.search(text) and not when) and not asks_free:
            return self._facts(room)
        if _AFTER_THE_CLASS.search(text) and not when:  # "Is K15 free after the class?"
            return self._free_from(a, room)
        if _NEXT_THERE.search(text) and (not when or when.now or when.whole_day and when.start.date() == a.now.date()):
            return self._after_this(a, room)
        if when and when.whole_day:
            day = self._day_of(a, room, when)
            if re.match(r"(?:so\s+|and\s+)?when\b", text) and _FREE.search(text) and day.startswith("In ") and " to " not in day.split(":")[0]:  # "When is K15 free tomorrow?"
                day += " Otherwise nothing is booked there that day."
            if asks_free and re.match(r"(?:so\s+|and\s+)?(?:is|will|are)\b", text) and bool(_FREE.search(text)) != bool(_BUSY.search(text)):
                day = f"{'Yes' if bool(self._classes_in(a, room, when)) == bool(_BUSY.search(text)) else 'No'}. {day}"
            return self._off(a, when.start.date()) + day
        if when and not when.now:
            return self._then(a, room, when) + (f" {self._facts(room)}" if _ROOM_FACTS.search(text) or _FITS.search(text) else "")
        if _TIMETABLE.search(text) and re.search(r"\b(?:today|timetable|schedule|classes|bookings)\b", text):
            midnight = a.now.replace(hour=0, minute=0, second=0, microsecond=0)
            return self._day_of(a, room, When(midnight, midnight + timedelta(days=1), whole_day=True))
        state = self._now(a, room)
        both = _ROOM_FACTS.search(text) or _FITS.search(text)  # "How many people fit in S40 and is it free now?"
        return state if (asks_free or _TIMETABLE.search(text)) and not both else f"{state} {self._facts(room)}"

    def _after_this(self, a: Asked, room: Dict[str, Any]) -> str:
        """The next thing that is on in a room, without the one that is on now."""
        now = utc_now()
        later = [ev for ev in self.store.classes_by_room(a.tenant_id, now, now + timedelta(days=7)).get(room["space_id"], []) if parse_iso(ev["start_time"]) > now]
        return f"Next in {room['code']}: {self._list(a, later[:1])}." if later else f"Nothing more is booked in {room['code']} in the next 7 days."

    def _facts(self, room: Dict[str, Any]) -> str:
        building = self.store.buildings.get(room["building_id"], {}).get("name", "")
        floor = self.store.floors.get(room.get("floor_id", ""), {}).get("name", "")
        projector = "with a projector" if room.get("has_projector") else "without a projector"
        kind = str(room["type"]).replace("_", " ")
        return f"{room['code']} is a {kind} for {room['capacity']} people, {projector}, in {', '.join(p for p in (building, floor) if p)}."

    def _next_of(self, a: Asked, state: Dict[str, Any]) -> str:
        return f", then {state['next']['title']}" if state["next"] else ""

    def _now(self, a: Asked, room: Dict[str, Any]) -> str:
        """What a room is doing now, as the screen shows it."""
        state = self.store.room_states(a.tenant_id)[room["space_id"]]
        code, label = room["code"], state["live_state"]
        on = f"{state['now']['title']} until {self._clock(a, state['now']['end_time'])}" if state["now"] else ""
        if label == "MAINTENANCE_ACTIVE":
            return f"{code} is closed now, for repairs or by the staff."
        if label == "OCCUPIED":
            return f"{code} is in use now: {on}." if on else f"Somebody is in {code} now, although nothing is booked."
        if label == "GHOST_CANDIDATE":
            return f"{code} is booked now ({on}), but it looks empty: nobody has checked in."
        if label == "BOOKED":
            return f"{code} is booked now: {on}. Nobody has checked in yet."
        until = f" until {self._clock(a, state['free_until'])}{self._next_of(a, state)}" if state["free_until"] else "; nothing is booked in the next 24 hours"
        if room["type"] in HARD_EXCLUDED_SPACE_TYPES:
            return f"{code} has no booking now{until}. It is a {room['type'].replace('_', ' ')}, so ask the people who run it before you use it."
        return f"{code} is free now{until}."

    def _free_from(self, a: Asked, room: Dict[str, Any]) -> str:
        """When the room becomes free, after everything that follows on without a gap."""
        now, code = utc_now(), room["code"]
        if room["space_id"] in self.store.closed_rooms(a.tenant_id):
            return f"{code} is closed, and I do not know when it opens again."
        classes = self.store.classes_by_room(a.tenant_id, now, now + timedelta(days=7)).get(room["space_id"], [])
        live = self.store.space_live_state.get(room["space_id"], {})
        free = now
        if self.store.people_present(live, now):
            if not live.get("occupied_until"):
                return f"Somebody is in {code}, and nobody has said until when."
            free = parse_iso(live["occupied_until"])
        after = None
        for ev in classes:
            if parse_iso(ev["start_time"]) > free:
                after = ev
                break
            free = max(free, parse_iso(ev["end_time"]))
        if free == now:
            return self._now(a, room)
        taken = "No, it is taken now. " if re.match(r"(?:so\s+|and\s+)?(?:is|are)\b", a.text) and re.search(r"\bfree\b.*\bwhen\b", a.text) else ""  # "Is K15 free, and if not, when will it be?"
        until = f", until {self._clock(a, after['start_time'])} ({class_title(after)})" if after else ""
        return f"{taken}{code} is free from {self._clock(a, free.isoformat())}{until}."

    def _classes_in(self, a: Asked, room: Dict[str, Any], when: When) -> List[Dict[str, Any]]:
        end = when.end or when.start + timedelta(hours=1)
        return self.store.classes_by_room(a.tenant_id, when.start, end).get(room["space_id"], [])

    def _day_of(self, a: Asked, room: Dict[str, Any], when: When) -> str:
        classes = self._classes_in(a, room, when)
        assert when.end is not None
        days = "" if when.end - when.start <= timedelta(days=1) else f" to {when.end - timedelta(days=1):%a} {(when.end - timedelta(days=1)).day} {when.end - timedelta(days=1):%b}"
        day = f"{when.start:%a} {when.start.day} {when.start:%b}{days}"
        if not classes:
            return f"Nothing is booked in {room['code']} on {day}."
        if days:
            return f"In {room['code']}, {day}: {self._list(a, classes)}."
        times = [f"{self._hour(a, ev['start_time'])} to {self._hour(a, ev['end_time'])} {class_title(ev)}" for ev in classes]
        return f"In {room['code']} on {day}: {'; '.join(times)}."

    def _hour(self, a: Asked, moment: str) -> str:
        return f"{parse_iso(moment).astimezone(a.now.tzinfo):%H:%M}"

    def _then(self, a: Asked, room: Dict[str, Any], when: When) -> str:
        """Whether a room is free at another time, and what is on."""
        end = when.end or when.start + timedelta(hours=1)
        span = campus_when(when.start, end, a.org)
        guess = " ".join(["", *when.notes])
        if room["space_id"] in self.store.closed_rooms(a.tenant_id) and end > a.now:
            return f"{room['code']} is closed at the moment, and I do not know whether it is open again by {span}."
        classes = self._classes_in(a, room, when)
        if classes:
            return f"{room['code']} is taken {span}: {self._list(a, classes)}.{guess}"
        return f"{room['code']} is free {span}.{guess}{'' if when.end else ' I looked at one hour.'}"

    def _repairs_of(self, a: Asked, room: Dict[str, Any]) -> str:
        tickets = [w for w in self._tickets(a) if w["space_id"] == room["space_id"]]
        if not tickets:
            return f"No repair is open for {room['code']}. I cannot see the equipment itself."
        said = f": {_some([str(w['description'])[:80] for w in tickets])}" if self._is_staff(a) else ""
        return f"{_count(len(tickets), 'repair is', 'repairs are')} open for {room['code']}{said}."

    # ---- Several rooms ----
    def _search(self, a: Asked, rooms: Rooms, only_free: bool = True) -> Tuple[Answer, Optional[Dict[str, Any]]]:
        """Rooms, usually free ones at a time, for a number of people, in a building; and the smallest one that fits."""
        when = self._when(a)
        people = self._people(a)
        rest = " ".join(reading.read_people(reading.read_time(t, a.now)[1])[1] for t in a.texts)
        buildings, no_building = rooms.building_named(rest)
        if no_building:
            names = _some(sorted(b["name"] for b in rooms.buildings))
            return Answer(f"There is no building called {no_building} here. The buildings are: {names}.", "find_available_spaces"), None
        all_day = bool(when and when.whole_day and when.end and when.end - when.start <= timedelta(days=1) and only_free and reading.asked_change(a.text) is None and not a.at_door)
        if when and all_day:  # "Which rooms are free tomorrow?": the ones that are free from morning to evening
            evening = when.start.replace(hour=18, minute=0)
            all_day = a.now < evening
            when = replace(when, start=max(a.now, when.start.replace(hour=8, minute=0)), end=evening, whole_day=False) if all_day else when
        if when and when.whole_day:
            return Answer(f"At what time on {when.start:%A}, {when.start.day} {when.start:%B}? For example 'free rooms tomorrow 3 to 4 pm'.", "ask_when", waiting=True), None
        end = when.end if when else None
        start_text = when.start.isoformat() if when and not when.now else None
        sport = {t for t in LEISURE_SPACE_TYPES if re.search(rf"\b{t.split('_')[-1]}s?\b", rest)}
        if only_free:
            free = self.scheduler.free_rooms(a.tenant_id, start_text, end.isoformat() if end else None, kinds=sport)
        else:
            free = sorted(self.store.get_enriched_spaces(a.tenant_id), key=lambda r: (r["capacity"], r["code"]))
        notes = list(when.notes) if when else []
        if all_day:
            notes.append("These are free the whole time. Say from when to when, and there may be more.")
        if buildings:
            free = [r for r in free if r["building_name"] in {b["name"] for b in buildings}]
        kinds = {t: str(t).replace("_", " ") for t in {s["type"] for s in rooms.all}}
        wanted = [t for t, words in kinds.items() if t in sport or re.search(rf"\b{re.escape(words)}s?\b", rest)]
        if not wanted and re.search(r"\blabs?\b", rest):
            labs = [t for t, words in kinds.items() if words.endswith("lab")]
            wanted = [t for t in labs if t not in HARD_EXCLUDED_SPACE_TYPES] or labs
        if only_free and wanted and all(t in HARD_EXCLUDED_SPACE_TYPES for t in wanted):
            return Answer(
                f"I do not offer a {kinds[wanted[0]]} as a free room, because the people who run it decide about it. Ask about one by its code.",
                "find_available_spaces"), None
        if wanted:
            free = [r for r in free if r["type"] in wanted]
        if re.search(r"\bprojectors?\b", rest):
            free = [r for r in free if self.store.spaces[r["space_id"]].get("has_projector")]
            notes.append("Only rooms with a projector.")
        floor = re.search(r"\bfloor\s+(\d+)\b|\b(\d+(?:st|nd|rd|th)?|ground|first|second|third|fourth|fifth|sixth)\s+floor\b", rest)
        level = floor_of(floor.group(1) or floor.group(2)) if floor else None
        if level is not None:
            free = [r for r in free if floor_of(r["floor_name"]) == level]
            notes.append(f"Only floor {level}." if level else "Only the ground floor.")

        fitting = [r for r in free if r["capacity"] >= (people or 1)]
        if only_free and not wanted:  # or their number reads as if these were taken
            inside = {b["building_id"] for b in buildings}
            labs = sorted(s["code"] for s in self.store.get_enriched_spaces(a.tenant_id) if s["type"] == "wet_lab" and s.get("status", "ACTIVE") == "ACTIVE" and s["capacity"] >= (people or 1)
                          and (not inside or s["building_id"] in inside) and (level is None or floor_of(s["floor_name"]) == level))
            if labs:
                it = "it" if len(labs) == 1 else "them"
                notes.append(f"Not counted, because the people who run {it} decide about {it}: {' and '.join(labs) if len(labs) < 3 else _some(labs)}.")
        if not when or when.now:
            span = f"now, until {self._clock(a, end.isoformat())}" if end else "for the next hour"
        else:
            span = campus_when(when.start, end or when.start + timedelta(hours=1), a.org)
            if end is None:
                notes.append("I looked at one hour, because you gave no end.")
        place = f" in {' and '.join(b['name'] for b in buildings)}" if buildings else ""
        what = " or ".join(kinds[t] for t in wanted) or "room"
        size = f" with at least {people} seats" if people else ""
        tool = {"tool": "find_available_spaces", "args": {"min_capacity": people, "building_filter": [b["name"] for b in buildings], "result_count": len(fitting)}}
        if not only_free:
            text = f"{_count(len(fitting), what)}{size}{place}: {_some([self._seats(r) for r in fitting])}." if fitting else f"There is no {what}{size}{place}."
            return Answer(" ".join([text, *notes]), **tool), None
        if not fitting:
            text = " ".join([f"No {what}{size}{place} is free {span}.", *notes])
            if free and people:
                text += f" The largest free one is {self._seats(max(free, key=lambda r: r['capacity']))}."
            return Answer(text, **tool), None
        listed = [f"{r['code']} ({r['capacity']} {capacity_in(r)}{', free until ' + self._clock(a, r['free_until']) if r['free_until'] else ''})" for r in fitting]
        if people is None:
            notes.append("Any size, because you did not say for how many people.")
        text = f"{_count(len(fitting), f'{what}{size}{place} is', f'{what}s{size}{place} are')} free {span}: {_some(listed)}."
        if re.match(r"(?:so\s+|and\s+)?are\s+(?:really\s+)?(?:all|both)\b(?:\s+(?:of\s+)?(?:the|our|your))?\s+(?:\w+\s+)?(?:rooms?|halls?|classrooms?)\b", a.text) and not (people or wanted or level is not None):
            ids = {b["building_id"] for b in buildings}
            there = [r for r in rooms.all if r["type"] not in LEISURE_SPACE_TYPES | HOME_SPACE_TYPES and (not ids or r["building_id"] in ids)]
            text = f"{'Yes' if len(fitting) >= len(there) else f'No, {len(fitting)} of {len(there)}'}: {text}"
        return Answer(" ".join([text, *notes]), **tool), fitting[0]

    def _in_use(self, a: Asked, rooms: Rooms, when: Optional[When]) -> Answer:
        buildings, _ = rooms.building_named(a.text)
        ids = {b["building_id"] for b in buildings}
        place = f" in {' and '.join(b['name'] for b in buildings)}" if buildings else ""
        chosen = [s for s in rooms.all if not ids or s["building_id"] in ids]
        if when and not when.now:
            end = when.end or when.start + timedelta(hours=1)
            taken = self.store.classes_by_room(a.tenant_id, when.start, end)
            codes = sorted(s["code"] for s in chosen if s["space_id"] in taken)
            text = f"{len(codes)} of {_count(len(chosen), 'room')}{place} {'is' if len(codes) == 1 else 'are'} booked {campus_when(when.start, end, a.org)}"
            return Answer(f"{text}{': ' + _some(codes) if codes else ''}.", "rooms_in_use")
        states = self.store.room_states(a.tenant_id)
        checked_in = sorted(s["code"] for s in chosen if states[s["space_id"]]["live_state"] == "OCCUPIED")
        booked = sorted(s["code"] for s in chosen if states[s["space_id"]]["live_state"] in ("BOOKED", "GHOST_CANDIDATE"))
        text = f"{len(checked_in) + len(booked)} of {_count(len(chosen), 'room')}{place} are in use now"
        if checked_in:
            text += f". Somebody is in: {_some(checked_in)}"
        if booked:
            text += f". Booked, but nobody has checked in: {_some(booked)}"
        return Answer(f"{text}.", "rooms_in_use", args={"in_use": len(checked_in) + len(booked)})

    def _briefing(self, a: Asked, rooms: Rooms) -> Answer:
        counts = Counter(s["live_state"] for s in self.store.room_states(a.tenant_id).values())
        words = [
            f"{a.org['name']} has {_count(len(rooms.all), 'room')}: {counts['AVAILABLE']} free, {counts['OCCUPIED']} in use, "
            f"{counts['BOOKED']} booked with nobody checked in yet, {counts['GHOST_CANDIDATE']} booked but empty, {counts['MAINTENANCE_ACTIVE']} closed."
        ]
        if self._is_staff(a):
            tickets = self._tickets(a)
            late = sum(1 for w in tickets if w.get("sla_due_at") and parse_iso(w["sla_due_at"]) < utc_now())
            words.append(f"{_count(len(tickets), 'repair is', 'repairs are')} open" + (f", {late} of them late." if late else "."))
        return Answer(" ".join(words), "campus_briefing", "CAMPUS_BRIEFING", dict(counts), may_reword=True)

    @staticmethod
    def _off(a: Asked, day: date) -> str:
        names = names_on(a.org, day)
        return "" if not names else f"{day:%a} {day.day} {day:%b} is " + ("a weekly day off here, so there are no classes. " if names == [WEEKLY] else f"{' and '.join(names)}, a day without classes. ")

    @staticmethod
    def _event(entry: Dict[str, Any]) -> str:
        """'Annual function is on Fri 12 Feb at 17:30, Main auditorium.' From the year calendar, backend/year.py."""
        first, last = date.fromisoformat(entry["first_day"]), date.fromisoformat(entry["last_day"])
        days = f"on {first:%a} {first.day} {first:%b}" + (f" to {last:%a} {last.day} {last:%b}" if last != first else "")
        return f"{entry['name']} is {days}" + (f" at {entry['start']}" if entry["start"] else "") + (f", {entry['place']}" if entry["place"] else "") + "."

    def _holidays(self, a: Asked, when: Optional[When]) -> Answer:
        if when and not when.now:
            day = when.start.date()
            return Answer(self._off(a, day).strip() or f"No, {day:%a} {day.day} {day:%b} is an ordinary day here.", "days_off")
        coming = [e for e in a.org.get("days_off", []) if e["last_day"] >= a.now.date().isoformat()][:SHOWN]

        def said(entry: Dict[str, Any]) -> str:
            first, last = date.fromisoformat(entry["first_day"]), date.fromisoformat(entry["last_day"])
            return f"{entry['name']}, {first:%a} {first.day} {first:%b}" + (f" to {last:%a} {last.day} {last:%b}" if last != first else "")

        return Answer(f"The next days without classes: {'; '.join(map(said, coming))}." if coming else "No days without classes are on the list yet.", "days_off")

    def _what_is_on(self, a: Asked, rooms: Rooms, when: When) -> Answer:
        end = when.end or when.start + timedelta(hours=1)
        buildings, _ = rooms.building_named(a.text)
        chosen = {s["space_id"] for s in rooms.all if not buildings or s["building_id"] in {b["building_id"] for b in buildings}}
        classes = [ev for ev in self.store.classes_between(a.tenant_id, when.start, end) if ev["status"] == "ACTIVE" and ev["space_id"] in chosen]
        place = f" in {' and '.join(b['name'] for b in buildings)}" if buildings else ""
        if not classes:
            last = when.end - timedelta(days=1) if when.whole_day and when.end and when.end - when.start > timedelta(days=1) else None
            span = f"from {when.start:%a} {when.start.day} {when.start:%b} to {last:%a} {last.day} {last:%b}" if last else f"on {when.start:%a} {when.start.day} {when.start:%b}" if when.whole_day else campus_when(when.start, end, a.org)
            return Answer(f"{self._off(a, when.start.date())}Nothing is booked{place} {span}.", "timetable")
        which = f" Name a room to see its list, for example 'What is on in {rooms.example} tomorrow'." if len(classes) > SHOWN and rooms.example else ""
        return Answer(f"{self._off(a, when.start.date())}{_count(len(classes), 'class', 'classes')}{place}: {self._list(a, classes)}.{which}", "timetable")

    def _my_bookings(self, a: Asked, when: Optional[When]) -> Answer:
        if not a.email:
            return Answer("I do not know who you are here, so I cannot see your bookings.", "my_bookings")
        now = utc_now()
        start, end = (when.start, when.end or when.start + timedelta(hours=1)) if when and not when.now else (now, now + timedelta(days=14))
        mine = [ev for ev in self.store.classes_between(a.tenant_id, start, end) if ev["status"] == "ACTIVE" and ev.get("created_by") == a.email]
        span = "then" if when and not when.now else "in the next 14 days"
        if not mine:
            return Answer(f"You have no bookings of your own {span}. Classes that others booked are not listed here.", "my_bookings")
        return Answer(f"You have {_count(len(mine), 'booking')} {span}: {self._list(a, mine)}.", "my_bookings", args={"count": len(mine)})

    # ---- For staff ----
    def _is_staff(self, a: Asked) -> bool:
        return bool(ROLE_PERMISSIONS.get(a.role, {}).get("early_release"))

    def _tickets(self, a: Asked) -> List[Dict[str, Any]]:
        found = [w for w in self.store.work_orders.values() if w["tenant_id"] == a.tenant_id and w["status"] in OPEN_TICKET_STATES]
        return sorted(found, key=lambda w: w.get("sla_due_at") or "")

    def _open_repairs(self, a: Asked) -> Answer:
        self._need(a, "early_release", "Only staff can see the list of repairs.")
        only_late = bool(re.search(r"\b(?:late|overdue)\b", a.text))
        tickets = [w for w in self._tickets(a) if not only_late or (w.get("sla_due_at") and parse_iso(w["sla_due_at"]) < utc_now())]
        if not tickets:
            return Answer("No repair is late." if only_late else "No repairs are open.", "open_repairs")
        lines = []
        for w in tickets[:SHOWN]:
            due = w.get("sla_due_at")
            late = " (late)" if due and parse_iso(due) < utc_now() else ""
            lines.append(f"{w['ticket_id']} in {w['space_code']}, {str(w['description'])[:80]}{', due ' + self._clock(a, due) if due else ''}{late}")
        more = f"; and {len(tickets) - SHOWN} more" if len(tickets) > SHOWN else ""
        return Answer(f"{_count(len(tickets), 'repair is', 'repairs are')} {'late' if only_late else 'open'}: {'; '.join(lines)}{more}.", "open_repairs", args={"count": len(tickets)})

    def _right_sizing(self, a: Asked) -> Answer:
        a = self._as(a, "see_reports")
        self._need(a, "run_analytics", "Your account cannot run this analysis; ask the facility team or an admin.")
        found = self.right_sizing.generate_recommendations(a.tenant_id)["recommendations"]
        text = " ".join(r["suggested_action"] for r in found[:SHOWN]) if found else "Nothing to suggest: there are not enough readings yet that show a room is too large or a class ends early."
        return Answer(text, "run_predictive_right_sizing", args={"count": len(found)})  # it names classes, so no cloud model may reword it

    def _energy(self, a: Asked) -> Answer:
        self._need(a, "manage_bms", "Only the facility team and admins can see the energy controls.")
        found = self.bms.evaluate_savings(a.tenant_id)
        return Answer(found["summary"], "evaluate_bms_savings", args={"mode": found["bms_mode"]}, may_reword=True)

    def _help(self, a: Asked, rooms: Rooms) -> Answer:
        code = rooms.example
        if not code:
            return Answer("No rooms have been added yet, so there is nothing I can look up.", "help")
        can = ["'Which rooms are free tomorrow at 3 pm for 40 people?'", f"'What is on in {code} today?'", f"'When is {code} free?'", f"'Where is {code}?'"]
        if current_rights().get("book_rooms", ROLE_PERMISSIONS.get(a.role, {}).get("schedule_events")):
            can.append(f"'Book {code} tomorrow 3 to 4 pm for Physics'")
        can.append(f"'Report a broken projector in {code}'")
        start = "" if _GREETING.match(a.text) else NOTHING_FOUND + " "
        return Answer(f"{start}You can say: {', '.join(can)}.", "help")

    # ------------------------------------------------------------------
    # The cloud model
    # ------------------------------------------------------------------
    @property
    def local_model(self) -> LocalModel:
        return self.models.local

    @local_model.setter
    def local_model(self, model: LocalModel) -> None:
        self.models.local = model

    def status(self, org: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """What the page shows about the language models."""
        return {**self.models.status()["gemini"], "local": (self.models.own(org) if org else self.local_model).status(), "services": list(self.models.status().values())}

    def _build_zero_pii_context(self, tenant_id: str, role: str) -> str:
        """What the cloud model is told: rooms and their state now. No names of people or classes; repairs only for staff."""
        org = self.store._assert_tenant(tenant_id)
        staff = bool(ROLE_PERMISSIONS.get(role, {}).get("early_release"))
        spaces = self.store.get_enriched_spaces(tenant_id)
        counts = Counter(s["live_state"] for s in spaces)
        lines = []
        for s in spaces:
            protected = ",BMS_EXCLUDED" if s.get("bms_exclusion_zone") and staff else ""
            repairs = f",open_repairs:{s['open_work_orders']}" if s.get("open_work_orders") and staff else ""
            lines.append(f"{s['code']}({s['type']},{s['live_state']},seats:{s['capacity']},building:{s['building_name']}{protected}{repairs})")
        return (
            f"Institution={scrub_personal_data(org['name'])[0]} ({tenant_id}) | rooms={len(spaces)}, free={counts['AVAILABLE']}, booked={counts['BOOKED']}, "
            f"in_use={counts['OCCUPIED']}, booked_but_empty={counts['GHOST_CANDIDATE']}, closed={counts['MAINTENANCE_ACTIVE']}. Rooms: {'; '.join(lines)}"
        )

    def _may_go_outside(self, tenant_id: str, text: str) -> bool:
        """A name cannot be recognised safely, so only questions whose every word is known to be harmless may leave this server."""
        return may_go_outside(text, [s["code"] for s in self.store.list_by_tenant(self.store.spaces, tenant_id)] + [b["name"] for b in self.store.list_by_tenant(self.store.buildings, tenant_id)])

    def _ask_outside(self, org: Dict[str, Any], role: str, prompt: str, facts: Optional[str] = None) -> Tuple[Optional[str], str, str, str]:
        """(answer or None, service, model, what went wrong). It gets the question and the list of rooms, nothing else."""
        asked = f"Rooms now:\n{self._build_zero_pii_context(org['tenant_id'], role)}\n\nQuestion: {prompt}"
        if facts:
            asked += f"\n\nThe facts of the answer. Keep every number, code and time exactly:\n{facts}"
        return self.models.ask_outside(org, "question", ROOMS_ONLY, [{"role": "system", "content": ROOMS_ONLY.text}, {"role": "user", "content": asked}])
