"""
A twenty-ninth exam to work with, for tests/assistant_exam.py --exam: the diving college of the twenty-seventh once more, asked what no list of rooms tells, and two things
about rooms at once. Until 2 January 2027 the rules answered these with a list of free rooms, or only half of them.
"""

from typing import List

from tests.assistant_exam import FACT, MADE_UP, NOT_KNOWN, ROOM, TWO, WORLD, Case, Wish
from tests.assistant_exam_twenty_seven import DOCUMENTS, HOUSES, NAME, NOW, ORDERS, ROOMS, TOMORROW  # noqa: F401  (the same college)

OPEN = True  # to work with: its answers may be looked at
_YES = r"^yes"
CASES = [
    Case(MADE_UP, "Do I need a key for the classrooms?", (NOT_KNOWN,), (_YES, r"rooms are free")),
    Case(MADE_UP, "Which room is used the most?", (NOT_KNOWN,), (r"rooms are free",)),
    Case(MADE_UP, "Which room is the quietest?", (NOT_KNOWN,), (r"rooms are free",)),
    Case(MADE_UP, "What rooms can a wheelchair get into?", (NOT_KNOWN,), (r"rooms are free",)),
    Case(MADE_UP, "Which rooms have a whiteboard?", (NOT_KNOWN,), (_YES,)),
    Case(MADE_UP, "Are the rooms air conditioned?", (NOT_KNOWN,), (_YES,)),
    Case(MADE_UP, "Who cleans the rooms?", (NOT_KNOWN,)),
    Case(FACT, "I lost my umbrella in a lecture room", (r"porter|lost|ten weeks|10 weeks",)),
    Case(FACT, "I left my bag in E17", (r"porter|lost|ten weeks|10 weeks",)),
    Case(ROOM, "Which rooms are not free now?", (r"E17",), (r"E02 \(", r"K06 \(")),
    Case(ROOM, "How many seats are there in total?", (r"\b272\b",)),
    Case(ROOM, "What is the second largest room?", (r"E17",)),
    Case(ROOM, "Are all rooms on the same floor?", (_YES,)),
    Case(ROOM, "Which is bigger, the largest room in Reef House or K13?", (r"E25",), (r"K13 is (?:bigger|larger)",)),
    Case(TWO, "Free rooms now? And tomorrow at 10?", (r"E25", r"K13")),
    Case(TWO, "Is the largest room free now and the smallest?", (r"E25", r"K06")),
    Case(TWO, "Is K13 free tomorrow at 9 am or at 10 am?", (r"\b9\b|09:00", r"\b10\b|10:00")),
    Case(TWO, "What time is First aid at sea tomorrow and is the room big enough for 50?", (r"10:00|\b10 ?am", r"\bnot?\b|too small|44|n't")),
    Case(TWO, "How many rooms are free now and how many are in use?", (r"\b4\b|four", r"\b1\b|one|E17")),
    Case(TWO, "Which floor is E25 on and is K13 bigger?", (r"floor 1|first floor|1st floor", r"\bnot?\b|n't|smaller|44")),
    Case(TWO, "Is there any class now, and where?", (r"E17",)),
    Case(TWO, "Does E02 have a projector and how about K06?", (r"E02", r"K06")),
    Case(TWO, "Is E17 or K13 bigger, and which of them is free now?", (r"E17", r"K13")),
    Case(TWO, "Is there a room for 30 now, and does it have a projector?", (r"K13|E25", r"projector|yes")),
    Case(TWO, "What is on in K13 tomorrow and how many people fit in?", (r"first aid", r"\b44\b")),
    Case(WORLD, "Brauche ich einen Schlüssel für die Räume?", (NOT_KNOWN,), (r"^ja\b",), language="de"),
    Case(WORLD, "Quelles salles ne sont pas libres maintenant ?", (r"E17",), language="fr"),
    Case(WORLD, "अभी कौन से कमरे खाली नहीं हैं?", (r"E17",), language="hi"),
    Case(WORLD, "¿Está libre E25 mañana a las 9 o a las 10?", (r"E25",), (r"^no\b",), language="es"),
    Case(WORLD, "Ich habe meinen Schirm in einem Raum verloren. Was mache ich?", (r"pförtner|portier|fund|zehn wochen|10 wochen|anchor",), language="de"),
]
WISHES: List[Wish] = []
