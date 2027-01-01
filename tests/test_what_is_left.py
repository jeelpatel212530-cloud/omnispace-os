"""What is missing, still fits or is left, and dates so many days before or after another one."""

import unittest

from backend.quantities import counted
from backend.what_is_left import in_these_months, what_is_left

POOL = "Swimming badge. The badge needs 40 points. At most 12 people may be in the water. Nobody swims more than an hour; members may come up to 8 times a month. The course starts on 3 May and lasts 4 weeks. The exam is on 20 June, and you sign up 10 days before."
KIOSK = "Kiosk job. Helpers earn 80 rupees an hour and work at most 15 hours a week. After 20:00 they get 50 percent more."


class TestWhatIsLeft(unittest.TestCase):
    def test_within_days_of_buying(self) -> None:
        grant = ["Grant for materials. Hand in the receipts within 30 days of buying. The money arrives about two weeks later."]
        self.assertEqual(what_is_left("I bought glaze on 10 March. Until when can I hand in the receipt?", 2027, grant), ["30 days after 10 March is 9 April."])

    def test_two_dates_in_one_sentence(self) -> None:
        work = ["Internship. The contract is brought to the office at least three weeks before the start, and the report of 15 to 20 pages is due 30 days after the last day."]
        self.assertEqual(what_is_left("My internship starts on 31 May. By when does the contract have to be in the office?", 2027, work), ["3 weeks before 31 May is 10 May."])
        self.assertEqual(what_is_left("My last day is 2 August. When is the report due?", 2027, work), ["30 days after 2 August is 1 September."])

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

    def test_a_second_try_and_what_is_not_provided(self) -> None:
        dance = "Dance exam. It costs 300 rupees, and whoever fails can try again for 120 rupees. Music is provided, shoes are not."
        half = "Dance exam. The fee is 300 rupees; a repeat costs half."
        self.assertEqual(what_is_left("I failed the dance exam once. What do I pay altogether with the second try?", 2027, [dance]), ["300 rupees and 120 rupees for the second time are 420 rupees."])
        self.assertEqual(what_is_left("What do the dance exam and one repeat cost together?", 2027, [half]), ["300 rupees and 150 rupees for the second time are 450 rupees."])
        self.assertEqual(what_is_left("Do I have to bring shoes to the dance exam?", 2027, [dance]), ["Shoes are not provided, so everybody has to bring their own."])
        for question in ("Do I have to bring music to the dance exam?", "What does the dance exam cost?", "What does the second try of the dance exam cost?"):
            self.assertEqual(what_is_left(question, 2027, [dance]), [], question)

    def test_everybody_together_and_points_for_being_late(self) -> None:
        tour = "Museum tour. Two guides and 25 visitors come along. An essay that is late loses 3 points for each day, and after 4 days it is not accepted."
        for question, said in (("How many people go on the museum tour altogether?", ["2 guides and 25 visitors are 27 people."]), ("My essay is 2 days late. How many points do I lose?", ["2 days at 3 points each are 6 points."]),
                               ("My essay is five days late. How many points do I lose?", ["5 days late is more than 4 days, so it is not accepted any more."]), ("How many guides come along?", []), ("How many points does the essay have?", [])):
            self.assertEqual(what_is_left(question, 2027, [tour]), said, question)

    def test_some_time_before_closing(self) -> None:
        hall = "Ice hall. The hall is open from Monday to Friday from 9:10 to 20:15. Skates are handed out until half an hour before closing. The lights go off at night."
        for question, said in (("Until what time can I get skates?", ["30 minutes before 20:15 is 19:45."]), ("Until when is the hall open?", []), ("When do the lights go off?", [])):
            self.assertEqual(what_is_left(question, 2027, [hall]), said, question)

    def test_some_days_before_or_after_a_weekday(self) -> None:
        shop = "Copy shop. Large orders are announced three days ahead. Binding takes 2 days."
        for question, said in (("We want to place a large order for Friday. By which day do we announce it?", ["3 days before Friday is Tuesday."]), ("I bring my thesis for binding on Saturday. When is it ready?", ["2 days after Saturday is Monday."]),
                               ("Is the copy shop open on Friday?", []), ("When is the copy shop open on Friday?", [])):
            self.assertEqual(what_is_left(question, 2027, [shop]), said, question)

    def test_the_second_sunday_and_all_groups(self) -> None:
        fair = "Book fair. The fair is on the second Sunday in October, the sale on the last Friday of February. Four clubs get money, up to 5,000 rupees each."
        for question, said in (("On which date is the book fair?", ["The second Sunday in October 2027 is 10 October."]), ("When is the sale in 2028?", ["The last Friday in February 2028 is 25 February."]),
                               ("How much money does the book fair give at most?", ["4 times 5000 rupees is 20000 rupees."]), ("How much can our club get from the book fair at most?", [])):
            self.assertEqual(what_is_left(question, 2027, [fair]), said, question)

    def test_the_last_of_some_weeks(self) -> None:
        yoga = "Yoga. A yoga course has six lessons. It costs 900 rupees."
        self.assertEqual(what_is_left("The yoga course begins on 20 January and is held once a week. When is the last lesson?", 2027, [yoga]), ["6 times, once a week: 5 weeks after 20 January is 24 February."])

    def test_nothing_is_said_in_doubt(self) -> None:
        for question in ("When does the swimming exam begin?", "What do I pay for the badge?", "How many people are in the water?", "What do I get for 2 hours after 18:00?", "When is the library open?"):
            self.assertEqual(what_is_left(question, 2027, [POOL, KIOSK]), [], question)

    def test_a_time_or_a_date_is_no_count_of_people(self) -> None:
        for question in ("Is the pool open at 10 pm?", "Is the pool open on 15 February?"):
            self.assertEqual(counted(question, ["At most 12 people may be in the water."]), [], question)
        self.assertTrue(counted("Can 15 of us come?", ["At most 12 people may be in the water."]))

    def test_kinds_from_the_college_in_the_mountains(self) -> None:
        for question, text, said in (
            ("When is the rescue training after the next one?", "Rescue training. The training is every second Saturday from 8:30 to 13:00, next on 9 January.", "is 23 January."),
            ("On which date does the avalanche course end?", "Avalanche course. The course lasts three days and starts on 29 January at 9:15.", "the last one is 31 January."),
            ("I had 30 right answers in the avalanche test. Did I pass?", "Avalanche course. The test has 40 questions, and 32 right answers are needed.", "that is not enough."),
            ("I had 33 right answers in the avalanche test. Did I pass?", "Avalanche course. The test has 40 questions, and 32 right answers are needed.", "that is enough."),
        ):
            self.assertTrue(what_is_left(question, 2027, [text])[0].endswith(said), question)
        flats = ["Student flats. Heating is included from November to February; in other months it costs 20 rupees an hour."]
        self.assertEqual(in_these_months("Do I pay for heating in January?", flats), ["January is one of the months from November to February."])
        self.assertEqual(in_these_months("What does the heating cost in April?", flats), ["April is not among the months from November to February."])
        self.assertEqual(in_these_months("Is there a bus in April?", flats), [])

    def test_a_day_that_is_counted_from_ones_own_date(self) -> None:
        library = "Library. Students borrow up to eight books for 21 days. A lost book is paid at its full price."
        work = "Internship. Every student does an internship of eight weeks after the fourth semester. The contract is handed in three weeks before you begin. The report has 12 pages and is due ten days after the last day."
        for question, day in (
            ("I borrowed a book on 4 January. When is it due?", "25 January"), ("My internship starts on 1 June. When must the contract be in?", "11 May"), ("My internship ends on 25 July. When is the report due?", "4 August"),
            ("The last exam is on 3 May. When do we get our results?", "24 May"),
        ):
            self.assertTrue(what_is_left(question, 2027, [library, work, "Exam rules. Results come out 21 days after the last exam."])[0].endswith(f" is {day}."), question)
        self.assertEqual(what_is_left("I lost a book on 4 January. What do I pay?", 2027, [library]), [])
        self.assertEqual(what_is_left("The canteen was closed on 4 January. When does it open again?", 2027, [library, work]), [])

    def test_until_when_one_pays_after_giving_notice(self) -> None:
        rule = ["Student flats. Whoever wants to leave gives notice by the 15th for the end of the next month."]
        for day, until in (("20 March", "31 May"), ("10 March", "30 April"), ("20 December", "29 February"), ("15 December", "31 January")):
            self.assertIn(f"until {until}.", what_is_left(f"I give notice for my flat on {day}. Until when do I pay?", 2027, rule)[0])
        self.assertEqual(what_is_left("I give notice on 20 March. Until when do I pay?", 2027, ["Notice is given six weeks before."]), [])


    def test_the_day_on_which_a_trip_ends(self) -> None:
        trip = "Trip to the dam. We set off on 27 March at 6:10 and get there at noon. We sleep for five nights in tents."
        self.assertEqual(what_is_left("On which day are we back from the dam?", 2027, [trip]), ["5 nights from 27 March: 1 April."])
        self.assertEqual(what_is_left("When do we set off to the dam?", 2027, [trip]), [])

    def test_days_before_something_that_has_its_own_day(self) -> None:
        kiln = "Firing your pieces. The kiln is loaded on Tuesdays at 16:00. Bring pieces at least two days before loading. What is not collected within six weeks is thrown away."
        self.assertEqual(what_is_left("By which day do I have to bring my pieces?", 2027, [kiln]), ["2 days before Tuesday is Sunday."])
        self.assertEqual(what_is_left("By which day do I have to bring my pieces?", 2027, [kiln.replace("on Tuesdays", "on Tuesdays and Fridays")]), [])
        self.assertEqual(what_is_left("They opened it on 6 January. How long may I wait to collect my pieces?", 2027, [kiln]), ["6 weeks after 6 January is 17 February."])


    def test_days_before_the_opening(self) -> None:
        show = "End-of-year show. The show runs from 4 June to 17 June. Labels are due ten days before the opening. Works are fetched two days after the end."
        self.assertEqual(what_is_left("Until when do I have to hand in my labels?", 2027, [show]), ["10 days before 4 June is 25 May."])
        self.assertEqual(what_is_left("When are the works fetched?", 2027, [show]), ["2 days after 17 June is 19 June."])


if __name__ == "__main__":
    unittest.main()
