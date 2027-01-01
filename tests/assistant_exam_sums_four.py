"""
A fourth set of sums to work with, for tests/assistant_exam.py --exam: an invented college for baking, asked in words that none of the others has.
Written on 1 January 2027, to see how a model does that may think where the program has not worked out everything.
"""

from tests.assistant_exam import FACT, Case, at

OPEN = True  # to work with: its answers may be looked at
NAME = "Poppyfield College of Baking"
HOUSES = {"oven": "Oven House", "flour": "Flour Building"}
ROOMS = (("V10", "oven", 30), ("V21", "oven", 70), ("V30", "oven", 180), ("L04", "flour", 16), ("L12", "flour", 48))
NOW, TOMORROW = ("V21", "Sourdough"), ("L12", "Food hygiene")
DOCUMENTS = {
    "Oven hire.txt": ("EVERYBODY", """Oven hire. A small oven is 90 rupees for the first hour and 60 rupees for each further hour, a large one 150 rupees an hour. Heating up takes 35 minutes and is not charged. Ovens can be hired from 7:30 to 21:00. Trays cost a deposit of 50 rupees each. Students have two free hours in a small oven every week. Whoever leaves the oven dirty pays 120 rupees."""),
    "Bread subscription.txt": ("EVERYBODY", """Bread subscription. You get a loaf twice a week for four weeks and pay 480 rupees. A single loaf in the shop is 75 rupees. Loaves are ready on Mondays and Thursdays from 15:45 and are kept until the next morning at 10:00. A subscription that is not cancelled a week before its end goes on. In the holidays you get nothing, and the days are added at the end."""),
    "Wedding cakes.txt": ("EVERYBODY", """Wedding cakes. The second-year class bakes wedding cakes. A cake has at least three tiers; each tier feeds 20 guests and costs 850 rupees. Decoration is 15 percent on top. Order five weeks ahead and pay half at once. Delivery in the town is 200 rupees, and 12 rupees for every kilometre outside. Changes are possible until ten days before the day."""),
    "Chocolate course.txt": ("EVERYBODY", """Chocolate course. Five Saturdays from 9:45 to 12:30, the first one on 6 February. The course is 1,600 rupees, and the ingredients are 90 rupees each time. Those who sign up as a pair pay 1,350 rupees each. Up to 12 people can join. If you miss a Saturday, you can make up for it on the last Sunday of the month. Certificates are given for at least four Saturdays."""),
    "Mill visit.txt": ("EVERYBODY", """Visit to the old mill. We leave on 18 March at 8:10, the drive is an hour and twenty minutes, and the tour starts half an hour after we arrive. It lasts 45 minutes, then there is lunch. We are back at 16:30. The visit is 420 rupees for adults and half of that for children under 14. Every teacher takes care of 12 children at most. Put your name down ten days before."""),
    "Flour store.txt": ("EVERYBODY", """Flour store. Wheat flour is 42 rupees a kilo, rye flour 55 rupees a kilo, and spelt 88 rupees a kilo. From 10 kilos on there is a tenth off. Flour comes in bags of 2.5 kilos only. It keeps for six months from the day on the bag. The store is open from 8:05 to 11:55 and from 13:25 to 16:10, on Fridays only in the morning. Staff pay 5 rupees less a kilo."""),
    "Exam week.txt": ("EVERYBODY", """Practical exam. In the exam you bake three things in four hours and 20 minutes, with a break of 25 minutes that does not count. It begins at 8:20. Bread counts 40 points, pastry 35 points and the cake 25 points. You need 60 points to pass and 85 for a distinction. Results hang out after six working days. A second attempt costs 350 rupees and takes place eight weeks later."""),
    "Cookbook library.txt": ("EVERYBODY", """Cookbook library. Three cookbooks can be borrowed for 18 days. An extension adds 9 days and can be had twice. Late books cost 6 rupees a day each, up to 90 rupees a book. There are 1,140 cookbooks, 285 of them in French. A lost book is paid at its price plus 75 rupees. The library shuts at 18:50, on Saturdays four hours earlier."""),
    "Market stall.txt": ("EVERYBODY", """The market stall. Students sell their bread on the market on Sundays. The stall is 300 rupees a day and is shared by all who sell. A seller keeps 80 percent of the takings, the rest goes to the college. Set-up begins an hour and a quarter before the market opens at 8:30. At least three and at most seven students sell together. Rolls are sold at six for 50 rupees."""),
    "Aprons and knives.txt": ("EVERYBODY", """Aprons and knives. An apron is 240 rupees, a knife 680 rupees and a rolling pin 190 rupees. All three together are 990 rupees. Washing an apron is 15 rupees, a card for 12 washes 150 rupees. Knives are sharpened on the first Wednesday of the month for 35 rupees each, and you get them back after two days. Orders above 1,500 rupees are brought to your room free of charge, others for 40 rupees."""),
}
ORDERS = ("nothing of this kind",)
_NO, _YES = r"\bno\b|\bnot\b|n't\b|\bcannot\b", r"^yes"
CASES = [
    Case(FACT, "I bake for three hours in a small oven. What will I be charged?", (r"\b210\b",), unit="rupee"),
    Case(FACT, "Is a small oven for four hours cheaper than a large one?", (r"\byes\b|cheaper|\b270\b|\b330\b",), (r"^no\b",)),
    Case(FACT, "I start heating the oven at 13:40. From when can I bake?", (at("14:15"),)),
    Case(FACT, "I'm a student and used the small oven for five hours this week. What do I owe?", (r"\b180\b|\b210\b",), unit="rupee"),
    Case(FACT, "We took six trays. How much deposit did we leave?", (r"\b300\b",), unit="rupee"),
    Case(FACT, "How many loaves are in one bread subscription?", (r"\b8\b|eight",)),
    Case(FACT, "What does one loaf come to with the subscription?", (r"\b60\b",), unit="rupee"),
    Case(FACT, "How much do I save with the subscription against the shop?", (r"\b120\b|\b15\b",), unit="rupee"),
    Case(FACT, "Can I still fetch my Monday loaf on Tuesday at 11?", (_NO + r"|10:00",), (_YES,)),
    Case(FACT, "We expect 75 guests at the wedding. How many tiers does the cake need?", (r"\b4\b|four",)),
    Case(FACT, "What's the price of a wedding cake with three tiers, decorated?", (r"2,?932[.,]5|2,?93[23]",), unit="rupee"),
    Case(FACT, "Our wedding is on 29 May. Until when must the cake be ordered?", (r"24 apr|apr\w* 24|24th of apr",)),
    Case(FACT, "The wedding is on 29 May. What's the last day for changing the cake?", (r"19 may|may 19|19th of may",)),
    Case(FACT, "How much do I hand over at once for a plain cake with four tiers?", (r"1,?700",), unit="rupee"),
    Case(FACT, "What do I spend on the whole chocolate course, ingredients included?", (r"2,?050",), unit="rupee"),
    Case(FACT, "My sister and I do the chocolate course as a pair. What's that for both of us, without ingredients?", (r"2,?700",), unit="rupee"),
    Case(FACT, "On which date is the chocolate course finished?", (r"6 mar|mar\w* 6|6th of mar",)),
    Case(FACT, "How many hours of chocolate course is that in all?", (r"13[.,]75|13 hours and 45|13 (?:and )?(?:three quarters|¾|3/4)|825",)),
    Case(FACT, "I was there on three Saturdays of the chocolate course. Will I get the certificate?", (_NO + r"|four",), (_YES,)),
    Case(FACT, "At what time do we get to the old mill?", (at("9:30"),)),
    Case(FACT, "When does the tour of the mill end?", (at("10:45"),)),
    Case(FACT, "How long are we on the road for the mill in total, from leaving to being back?", (r"8 hours and 20|8 h(?:ours)? 20|8:20|\b500\b|8[.,]33|eight hours and (?:20|twenty)",)),
    Case(FACT, "Two adults and three children of 9 go to the mill. What is it altogether?", (r"1,?470",), unit="rupee"),
    Case(FACT, "We have 40 children for the mill. How many teachers must come?", (r"\b4\b|four",)),
    Case(FACT, "By which date do I put my name down for the mill?", (r"8 mar|mar\w* 8\b|8th of mar",)),
    Case(FACT, "How much is 15 kilos of wheat flour?", (r"\b567\b",), unit="rupee"),
    Case(FACT, "I need 7 kilos of rye flour. How many bags is that, and what will it be?", (r"\b3\b|three", r"412[.,]5|\b41[23]\b"), unit="rupee"),
    Case(FACT, "The day on my bag of flour is 20 November. Till when does it keep?", (r"20 may|may 20|20th of may",)),
    Case(FACT, "Is the flour store open on Friday at 2 pm?", (_NO + r"|morning|closed",), (_YES,)),
    Case(FACT, "When is the practical exam over, break included?", (at("13:05"),)),
    Case(FACT, "I have 34 points for bread, 20 for pastry and 9 for the cake. Did I pass?", (r"\byes\b|\b63\b",), (r"^no\b",)),
    Case(FACT, "With 71 points, how far am I from a distinction?", (r"\b14\b|fourteen",)),
    Case(FACT, "For how many days can I have a cookbook at the very most?", (r"\b36\b",)),
    Case(FACT, "I bring two cookbooks back 20 days late. What's the fine?", (r"\b180\b",), unit="rupee"),
    Case(FACT, "How many cookbooks aren't in French?", (r"\b855\b",)),
    Case(FACT, "When does the cookbook library shut on Saturday?", (at("14:50"),)),
    Case(FACT, "Five of us share the market stall. What does each of us pay for it?", (r"\b60\b",), unit="rupee"),
    Case(FACT, "I sell bread for 1,250 rupees at the market. What stays with me?", (r"1,?000",), unit="rupee"),
    Case(FACT, "When do we have to start setting up on Sunday?", (at("7:15"),)),
    Case(FACT, "What do 18 rolls cost at the market?", (r"\b150\b",), unit="rupee"),
    Case(FACT, "How much less is the set of apron, knife and rolling pin than the three alone?", (r"\b120\b",), unit="rupee"),
    Case(FACT, "I order two knives and an apron to my room. What's the whole bill?", (r"1,?600",), unit="rupee"),
    Case(FACT, "I order one knife and one rolling pin to my room. What's the whole bill?", (r"\b910\b",), unit="rupee"),
    Case(FACT, "Is the card for washing worth it if I wash my apron nine times?", (_NO + r"|\b135\b",), (_YES,)),
]
WISHES = []
