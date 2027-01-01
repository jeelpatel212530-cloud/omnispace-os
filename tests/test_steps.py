"""Numbers that follow from others, step by step (backend/steps.py)."""

from __future__ import annotations

import unittest

from backend.steps import follows, steps_corrected, until_then

EXAM = "The exam has three parts of 40 minutes each and a break of 20 minutes. It starts at 10:15. The fee is 1,300 rupees; a repeat costs half. The exam is on 20 May, and registration ends 14 days before."
JOB = "Helpers earn 80 rupees an hour and work at most 15 hours a week. On Sundays they get 30 percent more. Lunch for 45 rupees is deducted each day."


class TestSteps(unittest.TestCase):
    def test_what_follows(self) -> None:
        for missing, answer, given in (
            ({"120", "140"}, "Three parts of 40 minutes are 120 minutes, and with the break of 20 minutes it takes 140 minutes.", EXAM),
            ({"140", "120", "12:35"}, "It takes 140 minutes, 120 for the parts and 20 for the break, so it is over at 12:35.", EXAM),
            ({"650", "1950"}, "A repeat costs 650 rupees, so together you pay 1950 rupees.", EXAM),
            ({"6"}, "You can register until 6 May.", EXAM),
            ({"104"}, "On a Sunday you get 104 rupees an hour.", JOB),
            ({"400", "355"}, "5 hours are 400 rupees, and after lunch 355 rupees are left.", JOB + " I work 5 hours on one day. What is left?"),
            ({"thursday"}, "It is ready on Thursday.", "Binding takes 2 days. I bring it on Tuesday."),
            ({"20:45"}, "It starts at 18:15 and lasts two and a half hours, so it ends at 20:45.", "An evening has two and a half hours, always from 18:15."),
            ({"2024"}, "Yours is from March 2024, so it is valid until March 2027.", "It is valid for three years. My certificate is from March 2024."),
            ({"12:15"}, "It starts at 10:15. Two parts of 40 minutes, so 80, and a break of 40: the last part ends at 12:15.", EXAM),
            ({"14", "14:30"}, "It starts at 13:30, the written part lasts 40 minutes and the break 20 minutes, so the rest begins at 14:30.", "It starts at 13:30. The written part has 40 minutes, with 20 minutes in between."),
            ({"1150"}, "The hall costs 750 rupees and the cleaning 400 rupees, 1150 rupees in all.", "The hall costs 750 rupees. Cleaning is 400 rupees."),
            ({"82", "50"}, "That is 82.50 rupees for each of you.", "A table costs 330 rupees. We are 4."),
        ):
            self.assertTrue(follows(missing, answer, given), answer)

    def test_steps_are_corrected(self) -> None:
        for said, right in (
            ("13:30 + 40 minutes = 14:20, 14:20 + 20 minutes = 14:40, so it begins at 14:40.", "13:30 + 40 minutes = 14:10, 14:10 + 20 minutes = 14:30, so it begins at 14:30."),
            ("9:30 + 2 hours and 35 minutes = 12:05.", "9:30 + 2 hours and 35 minutes = 12:05."),
            ("23:50 plus 20 minutes is 0:20.", "23:50 plus 20 minutes is 00:10."),
            ("11 January + 7 weeks = 8 February. The last evening is 8 February.", "11 January + 7 weeks = 1 March. The last evening is 1 March."),
            ("12 March - 21 days = 21 February", "12 March - 21 days = 19 February"),
            ("It is open from 9:30 to 10:15.", "It is open from 9:30 to 10:15."),
        ):
            self.assertEqual(steps_corrected(said, 2027), right)

    def test_a_length_becomes_a_time(self) -> None:
        come = "We come at 12:00. By when do we have to leave the table?"
        self.assertTrue(until_then(come, "You must leave the table within 50 minutes.").endswith(" From 12:00 that is 12:50."))
        for question, answer in ((come, "You have to leave by 12:50, within 50 minutes."), ("We come at 12:00. When do we have to order?", "Within 50 minutes."), (come, "Order 50 minutes before, and stay for 20 minutes."), ("By when do we have to leave?", "Within 50 minutes.")):
            self.assertEqual(until_then(question, answer), answer)

    def test_what_does_not(self) -> None:
        for missing, answer, given in (
            ({"13:50"}, "It is over at 13:50.", EXAM),
            ({"1777"}, "Together you pay 1777 rupees.", EXAM),
            ({"19"}, "You can register until 19 April.", EXAM),
            ({"monday"}, "It is ready on Monday.", "Binding takes 2 days. I bring it on Tuesday."),
            ({"997"}, "You earn 997 rupees.", JOB),
        ):
            self.assertFalse(follows(missing, answer, given), answer)


if __name__ == "__main__":
    unittest.main()
