"""What two sentences of one document give only together (backend/put_together.py)."""

from __future__ import annotations

import unittest

from backend.put_together import in_the_time_before, put_together, right_end, within_the_hours
from backend.quantities import worked_out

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
        for question in ("Three of us have the menu with three courses and two drinks each. What does it cost?", "Three of us have the menu and a drink each. What does it cost?"):
            self.assertFalse(any("one person" in said for said in worked_out(question, lunch)))

if __name__ == "__main__":
    unittest.main()
