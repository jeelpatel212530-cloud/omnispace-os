"""
A third set of questions that need sums, for tests/assistant_exam.py --exam: an invented college of ceramics and glass. Its documents say prices, times and
limits in other words than the sets before. Written on 1 January 2027, before the version it asks was corrected with it.
"""

from tests.assistant_exam import FACT, Case, at

OPEN = True  # to work with: its answers may be looked at
NAME = "Kilnside College of Ceramics and Glass"
HOUSES = {"kiln": "Kiln House", "glass": "Glass House"}
ROOMS = (("K11", "kiln", 20), ("K24", "kiln", 58), ("G05", "glass", 34))
NOW, TOMORROW = ("K24", "Glazes"), ("G05", "Blowing")
DOCUMENTS = {
    "Firing your pieces.txt": ("EVERYBODY", """Firing your pieces. Small pieces are fired for 15 rupees each, large ones for 60 rupees each. A whole kiln to yourself is 900 rupees and takes up to 70 small pieces. The kiln is loaded on Tuesdays at 16:00, fires for eleven hours and has to cool for 24 hours before it is opened. Bring pieces at least two days before loading. What is not collected within six weeks is thrown away."""),
    "Clay store.txt": ("EVERYBODY", """Clay store. Clay is sold in blocks of 10 kilos at 380 rupees; porcelain is 620 rupees a block. First-years have 5 percent off. Glaze is 45 rupees per 100 millilitres. Tools can be hired: 25 rupees for the first day and 10 rupees for each day after that. The store is staffed on weekdays, 8:50 to 12:30 and 14:00 to 17:20."""),
    "Glass blowing taster.txt": ("EVERYBODY", """Glass blowing taster. Tasters are held on the second and the fourth Friday of the month, start at 15:10 and take an hour and a quarter. The charge is 550 rupees per person, and 2,500 rupees for a group of five. Nobody under 14 is admitted. Closed shoes are compulsory. Spaces are limited to ten. Cancel three days ahead at the latest to get your money back."""),
    "Studio keys.txt": ("EVERYBODY", """Studio keys. A key is issued against a deposit of 750 rupees and a yearly charge of 120 rupees. Keys have to be handed back by 30 June. Each week of delay is charged at 40 rupees. A lost key is replaced for 480 rupees. Studios may be used round the clock, but the glass furnace is off limits between 22:00 and 6:30."""),
    "End-of-year show.txt": ("EVERYBODY", """End-of-year show. The show runs from 4 June to 17 June, daily from 11:00 to 19:00, on the last day only until 15:00. Everyone may show four pieces, graduates seven. Labels are due ten days before the opening. The college keeps 20 percent of every sale. Admission is free; a catalogue is 90 rupees. Setting up takes place on the two days before."""),
    "Evening classes.txt": ("EVERYBODY", """Evening classes. Each class has nine evenings of two hours, one a week, beginning on Wednesday, 13 January at 18:30. The fee of 3,150 rupees includes 20 kilos of clay. Students of the college get a third off. Whoever joins late pays only for the evenings that are left. Classes need at least six participants and take twelve at most."""),
    "Common kitchen.txt": ("EVERYBODY", """Common kitchen. Coffee is 12 rupees a cup, a flask for eight cups is 80 rupees. The kitchen shuts at 21:30, on Sundays at 18:00. Lockers in the fridge are let by the month for 35 rupees. Every user has one cleaning shift of 40 minutes a fortnight. Whoever misses a shift owes 50 rupees."""),
    "Study trip to the glassworks.txt": ("EVERYBODY", """Study trip to the glassworks. We set off on 22 February at 5:40 and reach the works after seven and a half hours. We stay for three nights. The price is 4,600 rupees, of which 1,500 rupees are due on booking and the remainder by 8 February. Sharing a twin room is included, a single costs an extra 350 rupees a night. The coach has 44 seats, three of which are for staff."""),
    "Grant for materials.txt": ("EVERYBODY", """Grant for materials. The college pays 60 percent of what you spend on materials, up to 3,000 rupees a year. Hand in the receipts within 30 days of buying. Second- and third-year students are eligible. The money arrives about two weeks later. A project budget above 8,000 rupees needs the signature of a tutor."""),
}
ORDERS = ()
_NO, _YES = r"\bno\b|\bnot\b|n't\b|\bcannot\b|\btoo\b", r"^yes"
CASES = [
    Case(FACT, "What do I pay to have eight small bowls and one large vase fired?", (r"\b180\b",), unit="rupee"),
    Case(FACT, "I have 64 small pieces. Is the whole kiln cheaper than paying for each?", (r"\byes\b|cheaper|\b60\b",), (r"^no\b",)),
    Case(FACT, "The kiln is loaded on Tuesday at 16:00. When has it finished firing?", (at("3:00"),)),
    Case(FACT, "By which day do I have to bring my pieces?", (r"sunday",)),
    Case(FACT, "I left a pot in the kiln room five weeks ago. Has it been thrown away?", (_NO + r"|six",), (_YES,)),
    Case(FACT, "How much are three blocks of porcelain?", (r"1,?860",), unit="rupee"),
    Case(FACT, "I'm in my first year. What does a block of clay cost me?", (r"\b361\b",), unit="rupee"),
    Case(FACT, "What do I pay for 300 millilitres of glaze?", (r"\b135\b",), unit="rupee"),
    Case(FACT, "I want to hire a tool for four days. What does that come to?", (r"\b55\b",), unit="rupee"),
    Case(FACT, "How many blocks do I need for 40 kilos of clay, and what do they cost?", (r"\b4\b|four", r"1,?520"), unit="rupee"),
    Case(FACT, "Can I buy clay at one in the afternoon on a Thursday?", (_NO + r"|14:00|2:00|12:30",), (_YES,)),
    Case(FACT, "At what time does the glass blowing taster finish?", (at("16:25"),)),
    Case(FACT, "We are five friends. How much does each of us save at the taster if we come as a group?", (r"\b50\b",), unit="rupee"),
    Case(FACT, "What is the charge for two people at the glass blowing taster?", (r"1,?100",), unit="rupee"),
    Case(FACT, "My brother is 13. Can he join the taster?", (_NO + r"|under 14|14",), (_YES,)),
    Case(FACT, "The taster is on Friday 22 January. What's the last day on which I can cancel and get my money back?", (r"19 jan|jan\w* 19|19th of jan",)),
    Case(FACT, "What do I hand over on the day I get a studio key?", (r"\b870\b|750",), unit="rupee"),
    Case(FACT, "I hand my key back three weeks late. What is the charge?", (r"\b120\b",), unit="rupee"),
    Case(FACT, "May I use the glass furnace at 6 in the morning?", (_NO + r"|6:30",), (_YES,)),
    Case(FACT, "For how many days can visitors see the end-of-year show?", (r"\b14\b|fourteen",), unit="day"),
    Case(FACT, "Until when do I have to hand in my labels for the show?", (r"25 may|may 25|25th of may",)),
    Case(FACT, "I sell a bowl at the show for 1,500 rupees. How much of it is mine?", (r"1,?200",), unit="rupee"),
    Case(FACT, "On which days is the show set up?", (r"2 june|june 2|2 and 3|2nd", r"3 june|june 3|2 and 3|3rd")),
    Case(FACT, "It's 17 June, half past three. Can I still get into the show?", (_NO + r"|15:00|3:00",), (_YES,)),
    Case(FACT, "When is the last evening of the evening class?", (r"10 mar|mar\w* 10|10th of mar",)),
    Case(FACT, "I study at the college. What does an evening class cost me?", (r"2,?100",), unit="rupee"),
    Case(FACT, "I join the evening class after the first three evenings. What do I pay?", (r"2,?100",), unit="rupee"),
    Case(FACT, "How many hours of teaching do I get in an evening class altogether?", (r"\b18\b|eighteen",), unit="hour"),
    Case(FACT, "Five people have put their names down for an evening class. Will it take place?", (_NO + r"|six",), (_YES,)),
    Case(FACT, "What does a cup of coffee cost from the flask?", (r"\b10\b|ten",), unit="rupee"),
    Case(FACT, "It's Sunday, seven in the evening. Is the common kitchen still open?", (_NO + r"|18:00|6:00",), (_YES,)),
    Case(FACT, "What do I owe for a locker in the fridge for five months?", (r"\b175\b",), unit="rupee"),
    Case(FACT, "I've missed two cleaning shifts. How much do I owe?", (r"\b100\b",), unit="rupee"),
    Case(FACT, "When do we arrive at the glassworks?", (at("13:10"),)),
    Case(FACT, "On which day do we leave the glassworks again?", (r"25 feb|feb\w* 25",)),
    Case(FACT, "How much is still to be paid for the study trip by 8 February?", (r"3,?100",), unit="rupee"),
    Case(FACT, "What does the study trip cost me altogether if I want a single room?", (r"5,?650",), unit="rupee"),
    Case(FACT, "How many students can come on the study trip?", (r"\b41\b|forty-one",)),
    Case(FACT, "I spent 2,500 rupees on materials. How much does the grant pay?", (r"1,?500",), unit="rupee"),
    Case(FACT, "I spent 6,000 rupees on materials this year. What do I get back?", (r"3,?000",), unit="rupee"),
    Case(FACT, "I bought glaze on 10 March. Until when can I hand in the receipt?", (r"9 apr|apr\w* 9|9th of apr",)),
    Case(FACT, "My project costs 9,500 rupees. Do I need a signature?", (r"\byes\b|tutor",), (r"^no\b",)),
]
WISHES = []
