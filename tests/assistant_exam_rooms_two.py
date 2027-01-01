"""
A second exam about rooms alone, in English: an invented college of carpentry. Written on 1 January 2027 after backend/room_sizes.py was begun; the app had 39 of
its 50 right at first sight.
"""

from tests.assistant_exam import ROOM, Case

OPEN = True  # to work with: its answers may be looked at
NAME = "Seaside College of Carpentry"
HOUSES = {"oak": "Oak House", "pine": "Pine Hall"}
ROOMS = (("B3", "oak", 12), ("B11", "oak", 38), ("B40", "oak", 240), ("T02", "pine", 26), ("T19", "pine", 75))
NOW, TOMORROW = ("B40", "Joinery"), ("T02", "Drawing")
DOCUMENTS = {"Saw.txt": ("EVERYBODY", """Saw. The saw may be used only after a short course. A new blade costs 30 rupees.""")}
ORDERS: tuple = ()
WISHES: list = []
Y = (r"^yes",)
CASES = [
    Case(ROOM, "Who's using B40?", (r"joinery",)),
    Case(ROOM, "Is B40 in use?", (r"yes|joinery|in use|booked",), (r"^no\b",)),
    Case(ROOM, "Can 30 of us squeeze into T02?", (r"\bno\b|\bnot\b|\b26\b",), Y),
    Case(ROOM, "Would T19 hold 70 students?", (r"yes|\b75\b",), (r"^no\b",)),
    Case(ROOM, "What size is B11?", (r"\b38\b",)),
    Case(ROOM, "Seats in T19?", (r"\b75\b",)),
    Case(ROOM, "B3 how many people", (r"\b12\b",)),
    Case(ROOM, "Where would I find B11?", (r"oak",)),
    Case(ROOM, "T02 is in which hall?", (r"pine",)),
    Case(ROOM, "What's the address of room T19 on campus, which building?", (r"pine",)),
    Case(ROOM, "Which one is the biggest?", (r"B40",)),
    Case(ROOM, "What is your largest lecture room?", (r"B40",)),
    Case(ROOM, "Which room seats the fewest?", (r"B3\b",)),
    Case(ROOM, "Where can the most people sit?", (r"B40",)),
    Case(ROOM, "Name all rooms in Oak House.", (r"B3\b",r"B11",r"B40"), (r"T02|T19",)),
    Case(ROOM, "Rooms in Pine Hall?", (r"T02",r"T19"), (r"B11",)),
    Case(ROOM, "What's in Pine Hall?", (r"T02",r"T19"), (r"B11",)),
    Case(ROOM, "Tell me which rooms you have", (r"B3\b",r"B11",r"B40")),
    Case(ROOM, "List every room with its seats", (r"B3\b",r"B40",r"240")),
    Case(ROOM, "Is anything going on in T19 now?", (r"\bno\b|\bfree\b|nothing",), Y),
    Case(ROOM, "Is T02 busy tomorrow at 11?", (r"yes|drawing|booked|taken",), (r"^no\b",)),
    Case(ROOM, "Can I use T02 tomorrow at 10:30?", (r"\bno\b|\bnot\b|drawing|booked|taken",), Y),
    Case(ROOM, "What's on tomorrow in T02?", (r"drawing",)),
    Case(ROOM, "At what time is drawing tomorrow?", (r"10:00|\b10\b",)),
    Case(ROOM, "Which room is drawing in tomorrow?", (r"T02",)),
    Case(ROOM, "Where does the joinery class take place?", (r"B40",)),
    Case(ROOM, "How long does joinery go on?", (r"\d{1,2}[:.]\d\d",)),
    Case(ROOM, "When will B40 be free?", (r"\d{1,2}[:.]\d\d",)),
    Case(ROOM, "How long is B40 still occupied?", (r"\d{1,2}[:.]\d\d",)),
    Case(ROOM, "I need a room right now for 20 people", (r"B11|T02|T19",), (r"B3 |B40",), who="teacher"),
    Case(ROOM, "We need space for 60 tomorrow 2 till 4 pm", (r"T19|B40",), (r"B3 |B11|T02",), who="teacher"),
    Case(ROOM, "What can I get tomorrow from 8 to 10 for 35 people?", (r"B11|T19|B40",), (r"B3 |T02",), who="teacher"),
    Case(ROOM, "Any room for 10 people tomorrow at noon?", (r"B3|B11|T19",), (), who="teacher"),
    Case(ROOM, "Is there an empty room in Pine Hall at the moment?", (r"T02|T19",), (r"B11|B3 ",)),
    Case(ROOM, "Is there something bigger than T19?", (r"B40",)),
    Case(ROOM, "Is B11 bigger than T02?", (r"yes|38.*26|26.*38",), (r"^no\b",)),
    Case(ROOM, "Is T02 bigger than B11?", (r"\bno\b|\bnot\b|38.*26|26.*38",), Y),
    Case(ROOM, "Which is smaller, T02 or B11?", (r"T02",)),
    Case(ROOM, "What's the difference in seats between T19 and B11?", (r"\b37\b",)),
    Case(ROOM, "How many seats do B3 and B11 have together?", (r"\b50\b",)),
    Case(ROOM, "How many people fit into the whole college?", (r"\b391\b",)),
    Case(ROOM, "How many seats are there in Oak House?", (r"\b290\b",)),
    Case(ROOM, "Which building has more seats?", (r"oak",)),
    Case(ROOM, "How many rooms does Oak House have?", (r"\b3\b|three",)),
    Case(ROOM, "Which rooms can take 30 people?", (r"B11",r"T19",r"B40"), (r"B3 |T02",)),
    Case(ROOM, "Is there any room with 250 seats or more?", (r"\bno\b|\bnot\b|\bnone\b|n't\b",), Y),
    Case(ROOM, "We are 300. Is there a hall for all of us?", (r"\bno\b|\bnot\b|\bnone\b|n't\b",), Y),
    Case(ROOM, "Does B40 have a projector?", (r"yes|with a projector",), (r"^no\b",)),
    Case(ROOM, "Which floor is T19 on?", (r"\b1\b|first",)),
    Case(ROOM, "Do you know a room called Z5?", (r"\bno\b|\bnot\b|n't\b",), Y),
]
