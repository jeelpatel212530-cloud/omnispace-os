"""Numbers that follow from others, step by step (backend/steps.py)."""

from __future__ import annotations

import unittest

from backend.steps import follows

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
            ({"82", "50"}, "That is 82.50 rupees for each of you.", "A table costs 330 rupees. We are 4."),
        ):
            self.assertTrue(follows(missing, answer, given), answer)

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
