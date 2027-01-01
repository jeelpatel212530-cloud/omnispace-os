"""The first hour free, a highest late fee, and a monthly fee for a whole year."""

import unittest

from backend.over_time import all_evenings, by_time, capped, deposit_in_rents, first_free, first_hours_at_one_price, for_a_longer_time
from backend.price_list import from_the_list
from backend.put_together import put_together
from backend.quantities import worked_out

SKATES = "Skates. Skates. The first two hours are free, every further hour costs 30 rupees. A late return costs 20 rupees a day, but at most 100 rupees."
LOCKERS = "Lockers. Lockers. A small locker costs 50 rupees a month. Keys are at the desk."
CHOIR = "Choir. Choir. The fee is 400 rupees for half a year; students pay half."


class TestOverTime(unittest.TestCase):
    def test_the_first_hours_are_free(self) -> None:
        for question, said in (("What do skates cost for five hours?", ["2 hours are free, and 3 at 30 rupees are 90 rupees."]), ("What do I pay for two hours with skates?", []), ("What do skates cost for 2 hours?", ["The first 2 hours are free, so it costs nothing."])):
            self.assertEqual(first_free(question, [SKATES]), said, question)
        self.assertIsNone(first_free("What does a locker cost for 3 hours?", [LOCKERS]))

    def test_a_highest_fee(self) -> None:
        def others(question: str) -> list:
            return put_together(question, [SKATES]) or worked_out(question, SKATES.split(". ")) or from_the_list(question, SKATES.split(". "))
        self.assertEqual(capped(["9 days at 20 rupees each are 180 rupees."], [SKATES]), ["9 days at 20 rupees each are 180 rupees, but it is never more than 100 rupees, so 100 rupees."])
        self.assertEqual(capped(["3 days at 20 rupees each are 60 rupees."], [SKATES]), ["3 days at 20 rupees each are 60 rupees."])
        self.assertEqual(by_time("When is the desk open?", [SKATES], others), [])

    def test_a_week_late_is_seven_days(self) -> None:
        fee = ["A late film costs 4 rupees a day."]
        for question, said in (("My film is a week late. What do I owe?", "7 days at 4 rupees each are 28 rupees."), ("Three films of mine are two weeks late. What do I pay?", "3 times 14 days at 4 rupees each are 168 rupees."), ("My film is three days late. What do I owe?", "3 days at 4 rupees each are 12 rupees.")):
            self.assertEqual(worked_out(question, fee), [said], question)

    def test_the_fee_of_the_thing_that_is_late(self) -> None:
        fees = ["A late book costs 5 rupees a day, a late chart 20 rupees a day."]
        for question, said in (("I return a star chart four days late. What does it cost?", "4 days at 20 rupees each are 80 rupees."), ("My book is four days late. What do I owe?", "4 days at 5 rupees each are 20 rupees.")):
            self.assertEqual(worked_out(question, fees), [said], question)

    def test_the_deposit_in_rents(self) -> None:
        flat = "Flats. Flats. A small flat costs 4,000 rupees a month, a large flat 7,000 rupees. The deposit is three months' rent."
        self.assertEqual(deposit_in_rents("How much is the deposit for a large flat?", [flat]), ["The deposit is 3 times 7000 rupees, which is 21000 rupees."])
        self.assertEqual(deposit_in_rents("What do I pay for a small flat with the first month and the deposit together?", [flat]), ["The deposit is 3 times 4000 rupees, which is 12000 rupees, and with the first month of 4000 rupees that is 16000 rupees."])
        self.assertEqual(deposit_in_rents("How much is the deposit for a flat?", [flat]), [])

    def test_a_course_of_some_evenings(self) -> None:
        pots = "Pottery course. Pottery course. It has six lessons and costs 1,800 rupees, and the clay 50 rupees each lesson."
        for question, said in (("What does the pottery course cost with the clay for all lessons?", ["1800 rupees, and 6 times 50 rupees for the clay, which is 300 rupees, are 2100 rupees."]), ("What does one lesson of the pottery course cost?", ["1800 rupees for 6 lessons are 300 rupees for one lesson."]), ("What does the pottery course cost?", None)):
            self.assertEqual(all_evenings(question, [pots]), said, question)

    def test_the_first_hours_at_one_price(self) -> None:
        hall = "Dance hall. Dance hall. It costs 500 rupees for the first three hours and 150 rupees for each hour after that. Cleaning is 200 rupees."
        for question, said in (("What does the dance hall cost for five hours?", ["The first 3 hours are 500 rupees, and 2 more at 150 rupees are 300 rupees, together 800 rupees."]), ("What does the dance hall cost for two hours?", ["The first 3 hours are 500 rupees, so that is the price."]),
                               ("What does the dance hall cost for two hours with cleaning?", []), ("What does the dance hall cost?", None)):
            self.assertEqual(first_hours_at_one_price(question, [hall]), said, question)

    def test_for_a_whole_year(self) -> None:
        for question, text, said in (("What does a small locker cost for a whole year?", LOCKERS, "12 months at 50 rupees each are 600 rupees."), ("What do I pay for a locker for 4 months?", LOCKERS, "4 months at 50 rupees each are 200 rupees."),
                                     ("What does the choir cost for a whole year?", CHOIR, "2 times 400 rupees is 800 rupees."), ("I'm a student. What does the choir cost me for a whole year?", CHOIR, "Half of 400 rupees is 200 rupees, and 2 times 200 rupees is 400 rupees.")):
            self.assertEqual(for_a_longer_time(question, [text]), [said], question)
        for question in ("What does a locker cost?", "What does a bicycle cost for a whole year?", "Is the desk open for a whole year?"):
            self.assertEqual(for_a_longer_time(question, [LOCKERS, CHOIR]), [], question)


if __name__ == "__main__":
    unittest.main()
