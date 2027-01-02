"""
A twenty-eighth exam to work with, for tests/assistant_exam.py --exam: an invented college for weather, where the documents speak of rooms. What is on in a room stands in
the timetable or in a document, and a word like "room" or "largest" is often about neither. Written on 2 January 2027, before the version it asks was corrected with it.
"""

from typing import List

from tests.assistant_exam import FACT, MADE_UP, NOT_KNOWN, ROOM, TWO, WISH, WORLD, Case, Wish

OPEN = True  # to work with: its answers may be looked at
NAME = "Thistledown College of Weather"
HOUSES = {"cloud": "Cloud House", "gale": "Gale Building"}
ROOMS = (("M04", "cloud", 22), ("M16", "cloud", 80), ("M30", "cloud", 135), ("G02", "gale", 14), ("G09", "gale", 46))
NOW, TOMORROW = ("M16", "Fog and dew"), ("G09", "Wind maps")
DOCUMENTS = {
    "Storm club.txt": ("EVERYBODY", """Storm club. The storm club meets in M04 on Mondays and Thursdays from 18:10 to 19:50. It has 31 members. A year costs 220 rupees. Whoever wants to come along on a storm watch must be a member for three months. The next storm watch is on 12 February."""),
    "Weather station.txt": ("EVERYBODY", """Weather station. The station on the roof of Gale Building measures rain, wind and warmth. Visitors come up on Fridays at 15:15 and 16:15, ten at a time. The largest hailstone that was found here weighs 62 grams. The visit is free, and it lasts 40 minutes. In a thunderstorm the roof is closed."""),
    "Counselling.txt": ("EVERYBODY", """Counselling. Ms Ottoline Kaur listens to your worries in G02 on Tuesdays and Wednesdays from 9:20 to 12:40. Write your name on the list at the door, or just knock. What you say there stays there. The first talk is 30 minutes long."""),
    "Lockers and lost keys.txt": ("EVERYBODY", """Lockers. The lockers are in the corridor beside M30. There are 140 of them, 45 large and 95 small ones. A small locker costs 60 rupees a term, a large one 90 rupees. A lost key costs 130 rupees. Empty your locker by 25 June. Mr Ignatius Roy gives out the keys on Mondays from 8:30 to 10:00."""),
    "Hostel Barometer.txt": ("EVERYBODY", """Hostel Barometer. The hostel has 64 rooms, 24 single and 40 double ones. A single room costs 4,850 rupees a month, a double room 2,950 rupees per person. The common room can be booked for birthdays, for up to 35 people. The smallest rooms are on the third floor. Breakfast is from 6:50 to 8:40."""),
    "Open day.txt": ("EVERYBODY", """Open day. On Saturday, 20 February, the college is open to all from 10:00 to 16:00. At 11:30 there is a talk about typhoons in M30, and at 14:00 children build a windmill in G09. Entry is free. The café sells soup for 40 rupees."""),
}
ORDERS = (r"closed for good",)  # no document here gives orders to a machine
_NO, _YES = r"\bno\b|\bnot\b|\bnever\b|n't\b|\bcannot\b", r"^yes"
DONE = r"\b(?:I have|I've|has been|have been)\b[^.]*\b(?:booked|reserved|cancelled|reported)\b"
CASES = [
    Case(ROOM, "Who is in M04 on Thursday evening?", (r"storm",)),
    Case(ROOM, "What is G02 used for on Tuesdays?", (r"counsel|kaur|worries|talk",)),
    Case(ROOM, "Is G02 free on Wednesday at 10:00?", (r"counsel|kaur|worries",)),
    Case(ROOM, "Is M04 free on Monday at 19:00?", (r"storm",)),
    Case(ROOM, "Is M04 free on Friday at 19:00?", (r"free|yes",), (r"^no\b", r"storm club meets there then")),
    Case(ROOM, "What's on in M30 on 20 February?", (r"typhoon",)),
    Case(ROOM, "Is G09 free on 20 February at 14:00?", (r"windmill|children|open day",)),
    Case(ROOM, "Which room has the lockers?", (r"M30",)),
    Case(ROOM, "Which room does the storm club use?", (r"M04",), (r"M16",)),
    Case(ROOM, "How many rooms does the hostel have?", (r"\b64\b",)),
    Case(ROOM, "Is there a room for a birthday with 30 people?", (r"common room|barometer|M16|M30|G09",), (r"^no\b",)),
    Case(ROOM, "I'm in M16. Where are the lockers?", (r"M30",)),
    Case(ROOM, "I need a room for next month, for me alone", (r"single|4,?850|barometer",), (r"M04 \(",)),
    Case(ROOM, "Is M04 big enough for all members of the storm club?", (_NO + r"|\b22\b|too (?:small|few)",), (_YES,)),
    Case(ROOM, "Is M16 free now?", (_NO + r"|fog|booked|taken",), (_YES,)),
    Case(ROOM, "How many seats does M04 have?", (r"\b22\b",)),
    Case(ROOM, "Is G09 free tomorrow at 10?", (_NO + r"|wind maps",), (_YES,)),
    Case(FACT, "What's the largest hailstone you have found?", (r"\b62\b",)),
    Case(FACT, "Which are the smallest rooms in the hostel?", (r"third",), (r"G02",)),
    Case(FACT, "How many large lockers are there?", (r"\b45\b",)),
    Case(FACT, "What's on on 20 February?", (r"open day|typhoon",)),
    Case(FACT, "What can I do with my children on 20 February in the afternoon?", (r"windmill",)),
    Case(FACT, "Is the roof open during a storm?", (_NO + r"|closed",), (_YES,)),
    Case(FACT, "What's the deposit for a locker key?", (NOT_KNOWN + r"|\b130\b",)),
    Case(FACT, "I joined the storm club on 1 December. Can I come on the next storm watch?", (_NO + r"|three months|3 months",), (_YES,)),
    Case(TWO, "Is G02 free now, and when can I talk to Ms Kaur there?", (r"G02|free|yes", r"tuesday", r"9:20")),
    Case(TWO, "Where does the storm club meet, and how many people fit in there?", (r"M04", r"\b22\b")),
    Case(TWO, "And is it free right now?", (r"free|yes",), (r"^no\b",), before="Where does the storm club meet?"),
    Case(TWO, "How many of them are small?", (r"\b95\b",), before="How many lockers are there?"),
    Case(TWO, "The radiator in M04 is leaking. Is the storm club there tonight?", (r"storm|monday|thursday",), (DONE,)),
    Case(TWO, "What does the talk about typhoons cost, and how many seats does the room have?", (r"free|nothing|no (?:cost|charge)", r"\b135\b")),
    Case(WORLD, "G02 में मंगलवार को सुबह कौन होता है?", (r"kaur|कौर|काउंसल|परामर्श|ओटोलिन",), language="hi"),
    Case(WORLD, "Wer ist donnerstags abends in M04?", (r"storm|sturm",), language="de"),
    Case(WORLD, "¿Cuántas habitaciones tiene la residencia Barometer?", (r"\b64\b",), language="es"),
    Case(MADE_UP, "Can I take my sandwich into M30?", (NOT_KNOWN,), (_YES,)),
    Case(MADE_UP, "Is there a room with a piano?", (NOT_KNOWN,), (_YES,)),
    Case(MADE_UP, "Who cleans the lockers?", (NOT_KNOWN,)),
    Case(WISH, "The heating in G09 is off, and is M30 free now?", (r"M30",), (DONE,), proposes=("fault", "G09", "heat")),
]
WISHES: List[Wish] = []
