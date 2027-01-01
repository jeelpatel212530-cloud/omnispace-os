"""What is missing, still fits or is left, and dates so many days before or after another one."""

import unittest

from backend.quantities import counted
from backend.what_is_left import what_is_left

POOL = "Swimming badge. The badge needs 40 points. At most 12 people may be in the water. Nobody swims more than an hour; members may come up to 8 times a month. The course starts on 3 May and lasts 4 weeks. The exam is on 20 June, and you sign up 10 days before."
KIOSK = "Kiosk job. Helpers earn 80 rupees an hour and work at most 15 hours a week. After 20:00 they get 50 percent more."


class TestWhatIsLeft(unittest.TestCase):
    def test_what_a_question_needs(self) -> None:
        for question, said in (
            ("I've got 31 points for the badge, how many do I still need?", "40 - 31 = 9 points are missing."),
            ("I have 44 points. Are any missing?", "44 is not less than 40, so none are missing."),
            ("There are already 9 people in the water. May 4 others join?", "9 and 4 are 13, and 13 is more than 12, so that is over the limit."),
            ("I have been swimming 6 times this month. How many times may I still come?", "8 - 6 = 2 times are left."),
            ("When is the last day of the swimming course?", "4 weeks after 3 May is 31 May."),
            ("By when do I have to sign up for the swimming exam?", "10 days before 20 June is 10 June."),
            ("What can I earn in the kiosk job per week at most?", "15 hours at 80 rupees are 1200 rupees."),
            ("What do I get for 2 hours after 20:00?", "80 rupees and 50 percent more are 120 rupees an hour, and 2 times 120 rupees is 240 rupees."),
        ):
            self.assertEqual(what_is_left(question, 2027, [POOL, KIOSK]), [said], question)

    def test_nothing_is_said_in_doubt(self) -> None:
        for question in ("When does the swimming exam begin?", "What do I pay for the badge?", "How many people are in the water?", "What do I get for 2 hours after 18:00?", "When is the library open?"):
            self.assertEqual(what_is_left(question, 2027, [POOL, KIOSK]), [], question)

    def test_a_time_or_a_date_is_no_count_of_people(self) -> None:
        for question in ("Is the pool open at 10 pm?", "Is the pool open on 15 February?"):
            self.assertEqual(counted(question, ["At most 12 people may be in the water."]), [], question)
        self.assertTrue(counted("Can 15 of us come?", ["At most 12 people may be in the water."]))


if __name__ == "__main__":
    unittest.main()
