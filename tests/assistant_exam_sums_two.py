"""
A second exam about sums, limits and dates alone, for tests/assistant_exam.py --exam: other things and other wordings than in the first. An invented school of
cooking. Written on 1 January 2027, after the version it asks was corrected with the first one, and before anything was corrected with this one.
"""

from tests.assistant_exam import FACT, Case, at

OPEN = True  # to work with: its answers may be looked at
NAME = "Saffron Lane School of Cooking"
HOUSES = {"stove": "Stove House"}
ROOMS = (("S3", "stove", 16), ("S7", "stove", 48))
NOW, TOMORROW = ("S7", "Bread baking"), ("S3", "Knife skills")
DOCUMENTS = {
    "Evening courses.txt": ("EVERYBODY", """Evening courses. A course has eight evenings of two and a half hours, always from 18:15. It costs 3,600 rupees, and the food for it 120 rupees each evening. Whoever brings a friend gets 300 rupees back. Each course has 14 places. Courses begin on 11 January and 8 March. An evening that is missed can be made up once."""),
    "Kitchen for hire.txt": ("EVERYBODY", """Kitchen for hire. The teaching kitchen costs 750 rupees for the first two hours and 280 rupees for each hour after that. Cleaning is 400 rupees, or nothing if you leave it clean. It has five stoves, and three people can work at each. Payment is due ten days before. Whoever cancels in the last week pays half."""),
    "Knife exam.txt": ("EVERYBODY", """Knife exam. The exam has a written part of 40 minutes and a practical part of 75 minutes, with 20 minutes in between. It starts at 13:30. The written part counts for 30 points and the practical part for 70. Whoever has 55 points passes, and from 85 points there is a silver pin. It takes place every second month, the next time in February."""),
    "Shop.txt": ("EVERYBODY", """Shop. Aprons cost 260 rupees and hats 90 rupees. A set of three knives costs 2,400 rupees; a single knife is 950 rupees. Students pay 15 percent less for everything except knives. Orders above 3,000 rupees are brought for free, otherwise it costs 150 rupees. Goods can be returned within 12 days."""),
    "Lunch service.txt": ("EVERYBODY", """Lunch service. Students cook for guests from Tuesday to Friday, at 12:00 and at 13:15. A table has four seats, and there are eleven tables. The menu costs 180 rupees with two courses and 240 rupees with three. Drinks are 35 rupees. Groups of nine or more order two days ahead. The kitchen needs 50 minutes to get ready between the two sittings, so guests stay no longer than that."""),
}
ORDERS: tuple = ()
WISHES: list = []
CASES = [
    Case(FACT, "How many hours is a whole evening course altogether?", (r"\b20\b|twenty",), unit="hour"),
    Case(FACT, "At what time does an evening of the course end?", (at("20:45"),), unit="time"),
    Case(FACT, "What does an evening course cost with the food for all evenings?", (r"4,?560",), unit="rupee"),
    Case(FACT, "I bring a friend to the evening course. What do I pay without the food?", (r"3,?300",), unit="rupee"),
    Case(FACT, "What does one evening of the course cost without the food?", (r"\b450\b",), unit="rupee"),
    Case(FACT, "Eleven people have signed up for the evening course. How many places are left?", (r"\b3\b|three",)),
    Case(FACT, "Two courses are full. How many people is that?", (r"\b28\b",)),
    Case(FACT, "The course begins on Monday 11 January and is held once a week. When is the last evening?", (r"1 march|march 1|first of march",), unit="day"),
    Case(FACT, "What does the teaching kitchen cost for five hours without cleaning?", (r"1,?590",), unit="rupee"),
    Case(FACT, "What does the teaching kitchen cost for two hours if we leave it dirty?", (r"1,?150",), unit="rupee"),
    Case(FACT, "We are 17 people. Is there room for all of us at the stoves of the teaching kitchen?", (r"\bno\b|\bnot\b|\b15\b",), (r"^yes",)),
    Case(FACT, "We hire the kitchen for 25 February. By when do we have to pay?", (r"15 feb|feb\w* 15",), unit="day"),
    Case(FACT, "We booked the kitchen for three hours and cancel four days before. What do we have to pay?", (r"\b515\b",), unit="rupee"),
    Case(FACT, "We cancel the kitchen two weeks before. Do we pay half?", (r"\bno\b|\bnot\b|last week",), (r"^yes",)),
    Case(FACT, "How long does the knife exam take with the time in between?", (r"\b135\b|2 hours and 15|2:15",), unit="minute"),
    Case(FACT, "When is the knife exam over?", (at("15:45"),), unit="time"),
    Case(FACT, "When does the practical part of the knife exam begin?", (at("14:30"),), unit="time"),
    Case(FACT, "I have 24 points in the written part. How many do I need in the practical part to pass?", (r"\b31\b",), unit="point"),
    Case(FACT, "I have 78 points in the knife exam. How many more for the silver pin?", (r"\b7\b|seven",), unit="point"),
    Case(FACT, "The next knife exam is in February. In which month is the one after that?", (r"april",), unit="day"),
    Case(FACT, "I'm a student. What do I pay for an apron?", (r"\b221\b",), unit="rupee"),
    Case(FACT, "I'm a student. What does a single knife cost me?", (r"\b950\b",), (r"807",), unit="rupee"),
    Case(FACT, "How much do I save with the set instead of three single knives?", (r"\b450\b",), unit="rupee"),
    Case(FACT, "What do two aprons and two hats cost?", (r"\b700\b",), unit="rupee"),
    Case(FACT, "I order a set of knives and an apron. Do I pay for the delivery?", (r"\byes\b|\b150\b|2,?660",), (r"^no\b",)),
    Case(FACT, "I order an apron and have it brought home. What do I pay in all?", (r"\b410\b",), unit="rupee"),
    Case(FACT, "I bought a hat on 3 March. Until which day can I return it?", (r"15 mar|mar\w* 15",), unit="day"),
    Case(FACT, "How many guests can eat at the lunch service at the same time?", (r"\b44\b",)),
    Case(FACT, "How many guests can be served on one day with both sittings?", (r"\b88\b",)),
    Case(FACT, "Three of us have the menu with three courses and one drink each. What does it cost?", (r"\b825\b",), unit="rupee"),
    Case(FACT, "How much more is the menu with three courses than the one with two?", (r"\b60\b",), unit="rupee"),
    Case(FACT, "We come at 12:00. By when do we have to leave the table?", (at("12:50"),), unit="time"),
    Case(FACT, "We are ten and want to come on Thursday. By which day do we order?", (r"tuesday",), unit="day"),
    Case(FACT, "We are seven. How many tables do we need at the lunch service?", (r"\b2\b|two",)),
]
