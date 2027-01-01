"""What two sentences of one document give only together (backend/put_together.py)."""

from __future__ import annotations

import unittest

from backend.over_time import by_time, for_a_longer_time
from backend.price_list import from_the_list
from backend.put_together import in_the_time_before, put_together, right_end, within_the_hours
from backend.quantities import compared, dates_compared, how_long, next_ones, saved, worked_out
from backend.what_is_left import what_is_left

CAMP = "Forest camp. Forest camp. The camp is from 3 to 6 May. It costs 1,400 rupees with the bus. Bring a lamp or rent one for 90 rupees. 500 rupees are paid at once."
BIKES = "Bicycle loans. Bicycle loans. A bicycle costs 40 rupees a day. A broken lamp costs 210 rupees. A late return costs 60 rupees a day. A deposit of 800 rupees is paid."
POOL = "Pool. Pool. A swim costs 25 rupees; a card for 20 swims costs 400 rupees. Children pay half."
HELP = "Writing help. Writing help. Students help on Mondays. There is no help in the three weeks before the exams. Bring your text."


class TestPutTogether(unittest.TestCase):
    def test_what_is_rented_too(self) -> None:
        self.assertEqual(put_together("I have to rent a lamp for the forest camp. What do I pay in total?", [POOL, CAMP]), ["1400 rupees and 90 rupees are 1490 rupees."])
        for other in ("What does the forest camp cost in total?", "What does it cost to rent a lamp for the forest camp?", "We are 4 people who rent a lamp for the forest camp. What do we pay in total?"):
            self.assertEqual(put_together(other, [POOL, CAMP]), [], other)

    def test_some_days_and_something_broken(self) -> None:
        self.assertEqual(put_together("I had the bicycle for 3 days and the lamp is broken. What do I pay altogether?", [CAMP, BIKES]), ["3 days at 40 rupees each are 120 rupees, and with the 210 rupees together 330 rupees."])
        self.assertEqual(put_together("I had the bicycle for 3 days. What do I pay altogether?", [BIKES]), [])
        self.assertEqual(put_together("I am 3 days late and the lamp of the bicycle is broken. What do I pay altogether?", [BIKES]), [])

    def test_one_with_the_card(self) -> None:
        self.assertEqual(put_together("How much cheaper is a swim with the card?", [POOL]), ["400 rupees for 20 are 20 rupees for one swim, and that is less than 25 rupees by 5 rupees."])
        self.assertEqual(put_together("How much do I save with the card for 20 swims?", [POOL]), [])

    def test_something_that_is_taken_along(self) -> None:
        ferry = "Ferry. Ferry. The ferry goes every hour. A crossing costs 20 rupees. Bicycles are taken along for 12 rupees. Dogs travel free."
        self.assertEqual(put_together("What does one crossing with my bicycle cost?", [ferry]), ["20 rupees and 12 rupees are 32 rupees."])
        for other in ("What does one crossing cost?", "What does a crossing with my dog cost?", "What does the bicycle cost on the ferry?", "What do I pay extra for a crossing with my bicycle?"):
            self.assertEqual(put_together(other, [ferry]), [], other)

    def test_cheaper_from_the_nth_on(self) -> None:
        cups = "Shop. Shop. Cups cost 50 rupees each, from the fourth on 40 rupees."
        self.assertEqual(put_together("What do 6 cups cost?", [cups]), ["3 at 50 rupees are 150 rupees, the other 3 at 40 rupees are 120 rupees, together 270 rupees."])
        self.assertEqual(put_together("What do 2 cups cost?", [cups]), ["2 times 50 rupees is 100 rupees."])

    def test_hours_of_the_thing_that_is_meant(self) -> None:
        bikes, tea = "Bike loans. Bike loans. Helmets are free. Fetch and bring back only between 14:30 and 16:10.", "Tea room. Tea room. Two kinds of cake. Open from 8:30 to 11:00."
        self.assertEqual(within_the_hours("Can I fetch a helmet at half past one in the afternoon?", [bikes, tea]), ["13:30 is before 14:30, so that is too early."])
        self.assertEqual(within_the_hours("Can I come to the vet at 1:30 pm?", ["Vet. Vet. From 13:00 to 14:00 only for emergencies."]), [])

    def test_one_with_the_card(self) -> None:
        sauna = "Sauna. Sauna. A visit costs 80 rupees. A card with 12 visits costs 840 rupees."
        for question, said in (("What does one visit cost with the card?", ["840 rupees for 12 are 70 rupees."]), ("How much do I save with the card for twelve visits?", ["12 times 80 rupees is 960 rupees, and the card costs 840 rupees: that saves 120 rupees."]), ("When is one visit with the card possible?", [])):
            self.assertEqual(put_together(question, [sauna]), said, question)

    def test_what_a_group_pays(self) -> None:
        zoo = "Zoo. Zoo. A ticket costs 80 rupees, for students 50 rupees. Groups of 10 and more get a quarter off."
        for question, said in (("What does each of us pay if 12 visitors come?", "80 rupees with a quarter off are 60 rupees for each."), ("What do 12 visitors pay?", "80 rupees with a quarter off are 60 rupees, and 12 times 60 rupees is 720 rupees."),
                               ("What do 20 students pay?", "50 rupees with a quarter off are 37.5 rupees, and 20 times 37.5 rupees is 750 rupees."), ("What do 4 visitors pay?", "4 times 80 rupees is 320 rupees.")):
            self.assertEqual(put_together(question, [zoo]), [said], question)

    def test_some_of_each(self) -> None:
        self.assertIn("together 134 rupees", " ".join(worked_out("What do 40 pages in black and 6 in colour cost?", ["A page in black costs 2 rupees, in colour 9 rupees."])))
        self.assertNotIn("together", " ".join(worked_out("What do 40 sheets and 6 more with black and with colour cost?", ["A page in black costs 2 rupees, in colour 9 rupees."])))

    def test_in_the_weeks_before(self) -> None:
        self.assertEqual(in_the_time_before("My exams begin in 12 days. Is there still help with writing?", [HELP]), ["12 days before is within the 3 weeks before, so it is not possible then."])
        self.assertEqual(in_the_time_before("The exams start in five weeks. Is there help with writing?", [HELP]), ["5 weeks before is earlier than the 3 weeks before."])
        self.assertEqual(in_the_time_before("The concert starts in 5 days. Is there help with writing?", [HELP]), [])

    def test_the_other_end_of_the_same_hours(self) -> None:
        hours = "The shop is open from Monday to Friday from 8:10 to 18:20 and on Saturdays from 9:40 to 12:50."
        self.assertEqual(right_end("It closes at 9:40 on Saturday.", "When does the shop close on Saturday?", hours), "It closes at 12:50 on Saturday.")
        self.assertEqual(right_end("It opens at 12:50 on Saturday.", "When does the shop open on Saturday?", hours), "It opens at 9:40 on Saturday.")
        for said in ("It closes at 12:50 on Saturday.", "It is open from 9:40 to 12:50.", "I do not know."):
            self.assertEqual(right_end(said, "When does the shop close on Saturday?", hours), said)

    def test_whether_it_is_open_then(self) -> None:
        shop = "Shop. Shop. The shop is open from Monday to Friday from 8:10 to 18:20 and on Saturdays from 9:40 to 12:50. It sells pens."
        boats = "Boats. Boats. Oars are free of charge. Pick up and return only between 15:30 and 17:10."
        for question, said in (("Is the shop open on Saturday at 2 pm?", "14:00 on Saturday is after 12:50, so that is too late."), ("Is the shop open on Wednesday at 6 pm?", "18:00 on Wednesday is still between 08:10 and 18:20."),
                               ("Can I pick up oars at half past two in the afternoon?", "14:30 is before 15:30, so that is too early."), ("Can I return the oars at 4 pm?", "16:00 is still between 15:30 and 17:10.")):
            self.assertEqual(within_the_hours(question, [shop, boats]), [said], question)
        for question in ("Is the shop open on Sunday at 2 pm?", "Is the shop open at 2 pm?", "When is the shop open?", "Is the shop open on Saturday?", "Is the shop open tomorrow at 2 pm?"):
            self.assertEqual(within_the_hours(question, [shop, boats]), [], question)

    def test_a_student_and_two_who_are_not(self) -> None:
        sizes = worked_out("What do my two little cousins and I pay for the museum? I study here, they don't.", ["A ticket costs 80 rupees, for students 30 rupees."])
        self.assertIn("together 190 rupees", " ".join(sizes))

class TestTheSameForEach(unittest.TestCase):
    def test_three_of_us_have_the_same(self) -> None:
        """Gemma 4 counted the drink three times and the menu once."""
        lunch = ["The menu costs 180 rupees with two courses and 240 rupees with three.", "Drinks are 35 rupees."]
        for question, total in (("Three of us have the menu with three courses and one drink each. What does it cost?", 825), ("Two of us take the menu with two courses and a drink each. What do we pay?", 430)):
            self.assertIn(f"= {total} rupees", worked_out(question, lunch)[0])
        self.assertEqual(put_together("How much does one entry to the climbing wall cost with the card?", ["Climbing wall. An entry costs 70 rupees, a card for 12 entries 720 rupees."]), ["720 rupees for 12 are 60 rupees."])
        wall = ["Climbing wall. An entry costs 70 rupees, a card for 12 entries 720 rupees.", "Shoes are 25 rupees extra."]
        self.assertIn("= 285 rupees", worked_out("I climb three times and need shoes each time. What do I pay without a card?", wall)[0])
        self.assertIn("are 930 rupees", worked_out("Three friends from another college and I, a student here, sleep one night in the Cloud Hut. What do we pay together?", ["A bed costs 150 rupees a night for members of the college and 260 rupees for others."])[0])
        maps = ["Map library. The reading room opens at 9:40 and closes at 17:20, on Wednesdays already at 13:00."]
        self.assertTrue(within_the_hours("Is the reading room open on Wednesday at 2 pm?", maps)[0].endswith("too late."))
        self.assertIn("still between", within_the_hours("Is the reading room open on Wednesday at 11 am?", maps)[0])
        self.assertTrue(within_the_hours("It is Wednesday, 2 pm. Is the reading room with the maps still open?", maps)[0].endswith("too late."))
        store = ["Tents are lent for 80 rupees a night, sleeping mats for 15 rupees a night.", "Students pay half for tents."]
        for question, text, total in (
            ("What do three sleeping mats cost for two nights?", store[0], "= 90 rupees."),
            ("What do we pay if two students borrow one tent for four nights?", " ".join(store), "160 rupees."),
            ("What does a flat for two cost each of us for three months?", "A flat for two costs 8,400 rupees a month together, a single room 5,000 rupees.", "12600 rupees."),
            ("What do 50 grams of yarn cost?", "Yarn costs 90 rupees for 100 grams.", "45 rupees."),
            ("How much is one instalment if I pay in four?", "The fee is 34,000 rupees a semester.", "8500 rupees each."),
            ("I need 300 grams of yarn. What does it cost?", "Yarn costs 90 rupees for 100 grams.", "270 rupees."),
            ("Three books are five days late. What do I owe?", "Every day late costs 4 rupees a book.", "60 rupees."),
            ("How much is tea if I bring my own cup?", "Whoever brings a cup of their own pays 5 rupees less for tea, which costs 20 rupees.", "15 rupees."),
            ("How much cheaper is half of a flat than a single room?", "A flat for two costs 8,400 rupees a month together, a single room 5,000 rupees.", "800 rupees more."),
        ):
            self.assertTrue(worked_out(question, text.split(". ") if "half for" in text else [text])[0].endswith(total), question)
        club = ["It costs 2,400 rupees, for members of the alpine club a quarter less."]
        for question, sources, total in (
            ("I'm a student. What does a tent cost me for three nights?", store, "120 rupees."), ("I'm in the alpine club. What does the avalanche course cost me?", club, "1800 rupees."),
            ("We take one tent for two nights. What does it cost if we are students?", store, "80 rupees."),
            ("I'm a student. What does a sleeping mat cost me for three nights?", store, "45 rupees."),
        ):
            self.assertTrue((worked_out(question, sources) or [""])[0].endswith(total), question)
        shop = ["Aprons cost 260 rupees and hats 90 rupees.", "A set of three knives costs 2,400 rupees; a single knife is 950 rupees.", "Students pay 15 percent less for everything except knives."]
        self.assertTrue(worked_out("I'm a student. What do I pay for an apron?", shop)[0].endswith("221 rupees."))
        self.assertTrue(worked_out("I'm a student. What do two aprons cost?", shop)[0].endswith("= 442 rupees."))
        self.assertFalse(any("percent" in said for said in worked_out("I'm a student. What does a single knife cost?", shop)))
        trains = ["Members pay 300 rupees a year.", "The model railway runs for visitors from 11:00 to 15:00; children under 10 pay nothing, everybody else 40 rupees."]
        self.assertEqual(worked_out("We are two adults and a six-year-old. What do we pay to see the model railway?", trains), ["2 of 3 pay 40 rupees each, that is 80 rupees; children under 10 pay nothing."])
        self.assertEqual(worked_out("What do I pay with my daughter, 12 years old?", trains), ["2 of 2 pay 40 rupees each, that is 80 rupees; children under 10 pay nothing."])
        hostel = ["A bed in a room for three costs 2,700 rupees a month, in a room for two 3,600 rupees, and a single room 5,200 rupees."]
        self.assertEqual(for_a_longer_time("What does a room for two cost for six months?", hostel), ["6 months at 3600 rupees each are 21600 rupees."])
        self.assertEqual(for_a_longer_time("What does a room cost for six months?", hostel), [])
        pages = ["A printed page costs 2 rupees, in colour 8 rupees."]
        self.assertEqual(from_the_list("60 pages, ten of them in colour: what does the print cost?", pages), [])
        self.assertEqual(from_the_list("What would a printed thesis of 60 pages cost?", pages), ["60 times 2 rupees is 120 rupees."])
        library = "Library. Open from Monday to Thursday from 8:10 to 20:30, on Fridays until 17:00, and on Saturdays from 10:00 to 14:00."
        self.assertEqual(within_the_hours("I can come to the library at 7 in the evening on a Friday. Is it still open?", [library]), ["19:00 on Friday is after 17:00, so that is too late."])
        self.assertEqual(worked_out("I want to print 12 pages in colour. How much is it?", pages), ["12 times 8 rupees is 96 rupees."])
        gate = ["Rooms in the hostel. The gate closes at 22:30, on Fridays and Saturdays at 23:30. Guests leave by 20:00."]
        self.assertEqual(within_the_hours("It's Saturday and I'll be back at 11 pm. Is the gate still open?", gate), ["23:00 on Saturday is before 23:30, when it closes, so it is still open then."])
        self.assertEqual(within_the_hours("It's Monday and I'll be back at 11 pm. Is the gate still open?", gate), ["23:00 on Monday is after 22:30, when it closes, so that is too late."])
        self.assertEqual(by_time("What does a room for two cost for six months with the deposit?", [hostel[0] + " The deposit of 4,000 rupees is paid back within 15 days."], lambda q: []), ["6 months at 3600 rupees each are 21600 rupees, and with the deposit of 4000 rupees together 25600 rupees."])
        stars = ["A ticket costs 90 rupees, for students 35 rupees.", "A single room costs 550 rupees a night and a double room 820 rupees.", "The title is handed in by 22 January and the report by 16 April."]
        self.assertTrue(by_time("Two friends and I want to see the planetarium show, we all study here. What do we pay?", [stars[0]], lambda q: worked_out(q, stars[:1]))[0].endswith("105 rupees."))
        self.assertTrue(worked_out("What does a double room cost for five nights?", stars)[0].endswith("4100 rupees."))
        self.assertEqual(dates_compared("I want to hand in my report on 21 April. Is that all right?", stars), ["21 April is after 16 April, so that is too late."])
        oar = ["Rooms. A bed in a shared room costs 3,100 rupees a month, a room of one's own 5,400 rupees. The deposit is two months' rent."]
        self.assertTrue(by_time("What does a room of my own cost for four months with the deposit?", oar, lambda q: [])[0].endswith("that is 32400 rupees."))
        studio = ["Recording studio. The studio is open from Tuesday to Friday, 10:30 to 18:15. Bookings are made at least 4 days ahead."]
        self.assertEqual(within_the_hours("I want the studio for two hours on Friday from 17:00. Does that work?", studio), ["17:00 and 2 hours are 19:00, and it closes at 18:15, so that is too late."])
        self.assertTrue(within_the_hours("I want the studio for two hours on Friday from 14:00. Does that work?", studio)[0].endswith("still in time."))
        self.assertEqual(next_ones("When are the pianos tuned in February?", "Friday, 1 January 2027, 14:00", ["All pianos are tuned on the first Monday of each month."]), ["The first Monday of February is Monday, 1 February 2027."])
        self.assertIn("more than 15 minutes", compared("I come 20 minutes late to my cabin. Is it still mine?", ["One booking is for 90 minutes.", "If you are more than 15 minutes late, the cabin is given to somebody else."])[0])
        yard = ["The bus leaves at 6:45.", "There are 48 places."]
        self.assertEqual(worked_out("41 people have signed up for the excursion. How many places are left?", yard), ["48 places minus 41 are 7 places that are left."])
        self.assertEqual(worked_out("How many places are there?", yard), [])
        self.assertEqual(how_long("How many minutes is the club together on a Tuesday?", ["The club meets every Tuesday at 18:15 in S04 and works until 20:45.", "The railway runs for visitors from 11:00 to 15:00."]), ["From 18:15 to 20:45 is 2 hours and 30 minutes, 150 minutes."])
        self.assertEqual(how_long("How long is the library open on a Friday?", [library]), [])
        self.assertTrue(saved("Is it cheaper to buy the card if I climb 11 times?", wall)[0].endswith("the card is cheaper by 50 rupees."))
        self.assertTrue(saved("Is it cheaper to buy the card if I climb 9 times?", wall)[0].endswith("without the card it is cheaper by 90 rupees."))
        self.assertEqual(worked_out("What does the tent deposit and two nights cost me as a student?", [*store, "Each loan needs a deposit of 1,000 rupees."])[:1], [])
        self.assertEqual(worked_out("I lost two books that cost 300 and 400 rupees. What do I pay?", ["A lost book is paid at its full price plus 150 rupees."]), [])
        self.assertEqual(worked_out("Two entries and two pairs of shoes at the climbing wall: what do I pay?", wall), [])
        self.assertEqual(worked_out("How much is tea?", ["Whoever brings a cup of their own pays 5 rupees less for tea, which costs 20 rupees."]), [])
        library, studio = ["Library. It is open from 8:30 to 21:00 on weekdays and until 16:00 on Saturdays."], ["Weaving studio. The studio is open every day from 7:45 to 22:30, on Sundays from 11:00."]
        for question, text, end in (
            ("Is the library open on Saturday at 5 pm?", library, "too late."), ("Is the library open on Saturday at 3 pm?", library, "and 16:00."), ("Is the library open on Monday at 5 pm?", library, "and 21:00."),
            ("Is the weaving studio open on Sunday at 10 am?", studio, "too early."), ("Is the weaving studio open on Monday at 10 am?", studio, "and 22:30."),
        ):
            self.assertTrue(within_the_hours(question, text)[0].endswith(end), question)
        camp = ["High camp. The camp takes place from 17 to 24 May.", "Whoever withdraws before 1 May gets everything back, after that only half."]
        self.assertIn("after 1 May", dates_compared("I withdraw from the high camp on 5 May. How much do I get back?", camp)[0])  # not "before 24 May, so that is in time"
        self.assertEqual(dates_compared("My certificate is from 2 March. Is it good enough for the camp?", camp[:1]), [])
        self.assertIn("19 and 4 are 23", what_is_left("19 people are climbing. Can four more join?", 2027, ["Climbing wall. No more than 22 people climb at the same time."])[0])
        for question in ("Three of us have the menu with three courses and two drinks each. What does it cost?", "Three of us have the menu and a drink each. What does it cost?"):
            self.assertFalse(any("one person" in said for said in worked_out(question, lunch)))
    def test_a_cup_from_the_flask(self) -> None:
        said = put_together("What does a cup of coffee cost from the flask?", ["Coffee and tea. A cup costs 12 rupees, a flask for eight cups 80 rupees."])
        self.assertTrue(any("10 rupees" in one for one in said), said)


if __name__ == "__main__":
    unittest.main()
