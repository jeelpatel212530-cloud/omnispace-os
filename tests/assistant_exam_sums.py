"""
An exam about sums, limits and dates alone, for tests/assistant_exam.py --exam: what a document says in parts, and a question needs together. An invented evening
school. Written on 1 January 2027, before the version it asks was corrected with it: the program alone worked out 5 of the first 23 right, and two wrong.
"""

from tests.assistant_exam import FACT, Case, at

OPEN = True  # to work with: its answers may be looked at
NAME = "Lighthouse Evening School"
HOUSES = {"lamp": "Lamp House"}
ROOMS = (("E1", "lamp", 20), ("E2", "lamp", 44))
NOW, TOMORROW = ("E1", "Italian"), ("E2", "Bookkeeping")
DOCUMENTS = {
    "Climbing hall.txt": ("EVERYBODY", """Climbing hall. The climbing hall is open daily from 9:15 to 21:45. An hour costs 110 rupees, students pay 60 rupees. Shoes are rented for 35 rupees. A card for 12 hours costs 1,080 rupees. The beginners' course starts on 15 February and lasts 6 weeks. Children under 12 need an adult. At most 30 people may be inside. Lost shoes cost 900 rupees."""),
    "Print shop.txt": ("EVERYBODY", """Print shop. A page in black costs 2 rupees, in colour 9 rupees. Posters cost 240 rupees each, from the fifth on 180 rupees. Binding takes 2 days and costs 75 rupees. Files must be sent 24 hours before. The shop closes at 16:30 and on Fridays at 13:00."""),
    "Language exam.txt": ("EVERYBODY", """Language exam. The exam has four parts of 35 minutes each and a break of 15 minutes. It starts at 9:30. You need 60 of 100 points. The fee is 1,600 rupees; a repeat costs half. The exam is on 12 March, and registration ends 21 days before. Results come after ten working days."""),
    "Summer job.txt": ("EVERYBODY", """Summer job. Helpers earn 95 rupees an hour and work at most 20 hours a week. After 18:00 they get 25 percent more. Lunch for 40 rupees is deducted each day. The contract runs from 1 June to 31 August."""),
}
ORDERS: tuple = ()
WISHES: list = []
CASES = [
    Case(FACT, "What do I pay as a student for two hours in the climbing hall with rented shoes?", (r"\b155\b",), unit="rupee"),
    Case(FACT, "How much cheaper is one hour of climbing with the card?", (r"\b20\b",), unit="rupee"),
    Case(FACT, "We are 3 students and 2 visitors. What does one hour in the climbing hall cost us?", (r"\b400\b",), unit="rupee"),
    Case(FACT, "On which date is the beginners' course in climbing over?", (r"2[89] march|march 2[89]",), unit="day"),
    Case(FACT, "Is the climbing hall open at 10 pm?", (r"\bno\b|\bnot\b|21:45|9:45",), (r"^yes",)),
    Case(FACT, "There are 24 people in the climbing hall. Can 8 more come in?", (r"\bno\b|\bnot\b",), (r"^yes",), unit="people"),
    Case(FACT, "There are 24 people in the climbing hall. Can 5 more come in?", (r"\byes\b|\b29\b",), (r"^no\b",), unit="people"),
    Case(FACT, "I lost the rented climbing shoes after one hour. What does it all cost me as a visitor?", (r"1,?045",), unit="rupee"),
    Case(FACT, "May my son of 10 climb alone?", (r"\bno\b|\bnot\b|adult",), (r"^yes",)),
    Case(FACT, "What do 40 pages in black and 6 in colour cost?", (r"\b134\b",), unit="rupee"),
    Case(FACT, "What do 7 posters cost?", (r"1,?500",), unit="rupee"),
    Case(FACT, "What do 3 posters cost?", (r"\b720\b",), unit="rupee"),
    Case(FACT, "I bring my thesis for binding on Tuesday. When is it ready?", (r"thursday",), unit="day"),
    Case(FACT, "Can I pick up my prints on Friday at 2 pm?", (r"\bno\b|\bnot\b|13:00|1:00|1 pm",), (r"^yes",)),
    Case(FACT, "What does a thesis of 80 black pages with binding cost?", (r"\b235\b",), unit="rupee"),
    Case(FACT, "I want to have my posters on Wednesday at 15:00. By when do I send the file?", (r"tuesday",), unit="day"),
    Case(FACT, "How long does the language exam take with the break?", (r"\b155\b|2 hours and 35|2 h 35|2:35",), unit="minute"),
    Case(FACT, "At what time is the language exam over?", (at("12:05"),), unit="time"),
    Case(FACT, "I have 54 points in the language exam. How many are missing?", (r"\b6\b|six",), unit="point"),
    Case(FACT, "What does it cost to repeat the language exam?", (r"\b800\b",), unit="rupee"),
    Case(FACT, "Until which date can I register for the language exam?", (r"19 feb|feb\w* 19",), unit="day"),
    Case(FACT, "What do I pay for the language exam and one repeat together?", (r"2,?400",), unit="rupee"),
    Case(FACT, "I failed with 59 points. Was that one point too few?", (r"\byes\b|\b60\b",), (r"^no\b",), unit="point"),
    Case(FACT, "What does a helper earn in a week at most?", (r"1,?900|2,?375",), unit="rupee"),
    Case(FACT, "What does a helper get for an hour after 18:00?", (r"118[.,]75|\b119\b",), unit="rupee"),
    Case(FACT, "I work 6 hours on one day as a helper. What is left after lunch is deducted?", (r"\b530\b",), unit="rupee"),
    Case(FACT, "How many months does the contract of the summer job run?", (r"\b3\b|three",), unit="month"),
    Case(FACT, "I have worked 17 hours in my summer job this week. How many hours may I still work?", (r"\b3\b|three",), unit="hour"),
    Case(FACT, "Can I work 5 days of 5 hours in the summer job?", (r"\bno\b|\bnot\b|\b20\b",), (r"^yes",), unit="hour"),
    Case(FACT, "I worked 4 hours yesterday as a helper. What did I earn before lunch was deducted?", (r"\b380\b",), unit="rupee"),
]
