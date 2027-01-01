"""Sums for what is sold by an amount or in packs, charged more for the first day, priced by its size, or paid for in part (backend/by_amount.py)."""

import unittest

from backend.by_amount import by_amount
from backend.put_together import within_the_hours
from backend.quantities import half_hours, last_of_them

CLAY = ["Clay is sold in blocks of 10 kilos at 380 rupees; porcelain is 620 rupees a block.", "Glaze is 45 rupees per 100 millilitres.", "Tools can be hired: 25 rupees for the first day and 10 rupees for each day after that."]
FIRING = ["Small pieces are fired for 15 rupees each, large ones for 60 rupees each.", "A whole kiln to yourself is 900 rupees and takes up to 70 small pieces."]


class TestByAmount(unittest.TestCase):
    def test_what_is_sold_by_an_amount(self) -> None:
        self.assertEqual(by_amount("What do I pay for 300 millilitres of glaze?", CLAY), ["300 millilitres are 3 times 100 millilitres, so 3 times 45 rupees = 135 rupees."])
        self.assertEqual(by_amount("What do I pay for 50 ml of glaze?", CLAY), ["50 ml of 100 millilitres for 45 rupees are 22.5 rupees."])
        self.assertTrue(by_amount("How many blocks do I need for 40 kilos of clay, and what do they cost?", CLAY)[0].endswith("so 4 times 380 rupees = 1520 rupees."))
        self.assertIn("5 blocks of 10 kilos", by_amount("What do 45 kilos of clay cost?", CLAY)[0])
        self.assertEqual(by_amount("What do 45 kilos of sand cost?", CLAY), [])

    def test_packs_and_what_is_off(self) -> None:
        off = [*CLAY, "First-years have 5 percent off."]
        self.assertEqual(by_amount("How much are three blocks of porcelain?", CLAY), ["3 times 620 rupees is 1860 rupees."])
        self.assertTrue(by_amount("I'm in my first year. What does a block of clay cost me?", off)[0].endswith("with 5 percent off 361 rupees."))
        self.assertTrue(by_amount("I'm a first-year and need 200 ml of glaze. What does it cost me?", off)[0].endswith("with 5 percent off 85.5 rupees."))
        self.assertFalse(any("off" in said for said in by_amount("What does a block of clay cost?", off)))

    def test_open_in_the_morning_and_in_the_afternoon(self) -> None:
        store = ["Clay store. The store is staffed on weekdays, 8:50 to 12:30 and 14:00 to 17:20."]
        self.assertIn("still between 14:00 and 17:20", within_the_hours("Is the clay store open at 4:45 pm on a Friday?", store)[0])
        self.assertIn("not possible then", within_the_hours("Can I buy clay at one in the afternoon on a Thursday?", store)[0])
        self.assertEqual(within_the_hours("Is the clay store open at 11 am on a Sunday?", store), [])

    def test_the_first_day_costs_more(self) -> None:
        self.assertEqual(by_amount("I want to hire a tool for four days. What does that come to?", CLAY), ["The first day is 25 rupees, and 3 more at 10 rupees are 30 rupees, together 55 rupees."])
        self.assertEqual(by_amount("What does a tool cost?", CLAY), [])

    def test_by_its_size(self) -> None:
        self.assertTrue(by_amount("What do I pay to have eight small bowls and one large vase fired?", FIRING)[0].endswith("together 180 rupees."))
        self.assertTrue(by_amount("I have 64 small pieces. Is the whole kiln cheaper than paying for each?", FIRING)[0].endswith("so the whole one is cheaper by 60 rupees."))
        self.assertTrue(by_amount("I have 20 small pieces. Is the whole kiln cheaper than paying for each?", FIRING)[0].endswith("dearer by 600 rupees."))

    def test_a_part_of_it(self) -> None:
        grant = ["The college pays 60 percent of what you spend on materials, up to 3,000 rupees a year."]
        self.assertEqual(by_amount("I spent 2,500 rupees on materials. How much does the grant pay?", grant), ["60 percent of 2500 rupees are 1500 rupees."])
        self.assertTrue(by_amount("I spent 6,000 rupees on materials this year. What do I get back?", grant)[0].endswith("so 3000 rupees."))
        self.assertIn("1200 rupees are left", by_amount("I sell a bowl at the show for 1,500 rupees. How much of it is mine?", ["The college keeps 20 percent of every sale."])[0])
        self.assertIn("percent of 5500 rupees", by_amount("I bought materials for 4,000 and 1,500 rupees. What does the college pay?", grant)[0])
        trip = ["The price is 4,600 rupees, of which 1,500 rupees are due on booking and the remainder by 8 February."]
        self.assertEqual(by_amount("How much is still to be paid for the study trip by 8 February?", trip), ["4600 rupees minus 1500 rupees are 3100 rupees."])
        self.assertEqual(by_amount("What does the study trip cost?", trip), [])

    def test_times_and_dates_in_other_words(self) -> None:
        self.assertIn("15:30", half_hours("It's 17 June, half past 3. Can I still get in?"))
        self.assertIn("3:30", half_hours("It's half past 3 in the night."))
        self.assertIn("10 March", last_of_them("When is the last evening of the evening class?", "Friday, 1 January 2027, 14:00", ["Each class has nine evenings of two hours, one a week, beginning on Wednesday, 13 January at 18:30."])[0])


    def test_who_joins_late_and_who_gets_something_off(self) -> None:
        course = ["Dance classes.", "A class has twelve lessons of an hour each.", "The fee is 2,400 rupees.", "Students pay a quarter less.", "Who joins late pays only for the lessons that are left."]
        self.assertTrue(by_amount("I join the dance class after the first four lessons. What do I pay?", course)[0].endswith("8 times 200 rupees = 1600 rupees."))
        self.assertEqual(by_amount("I join after the first four lessons. What do I pay?", course[:-1]), [])
        sale = ["A jacket is 950 rupees.", "Students get 15 percent off.", "An apron is 260 rupees."]
        self.assertEqual(by_amount("I'm a student. What does a helmet cost me?", sale), [])
        evening = ["The fee of 3,150 rupees includes 20 kilos of clay.", "Students of the college get a third off."]
        self.assertEqual(by_amount("I study at the college. What does a class cost me?", evening), ["The price is 3150 rupees, and with a third off 2100 rupees."])
        self.assertEqual(by_amount("What does a class cost?", evening), [])


if __name__ == "__main__":
    unittest.main()
