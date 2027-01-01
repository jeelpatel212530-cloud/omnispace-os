import unittest

from backend.quantities import how_long, in_digits
from backend.worked_times import arrival, at_the_end, between_two_days, still_valid, the_next_turn, there_and_back, there_before, time_for_each, too_late_from, up_and_down, with_more_time, with_renewals, worked_times

BUS = ["The bus to the city hospital leaves at 5:35, 12:40 and 19:50 from the lake wing and takes 25 minutes.", "Students travel free of charge with their card, others pay 30 rupees for each trip."]
NOW = "Monday, 4 January 2027, 10:00"


class TestWorkedTimes(unittest.TestCase):
    def test_for_two_people_and_in_a_later_year(self) -> None:
        self.assertIn("= 180 rupees", there_and_back("What does the bus to the trailhead cost there and back for two people?", ["A seat costs 45 rupees each way."])[0])
        course = ["The certificate has to be renewed every two years."]
        for question, end in (("My avalanche certificate is from January 2025. Is it still valid in March 2027?", "not valid then."), ("My avalanche certificate is from January 2026. Is it still valid in March 2027?", "still valid.")):
            self.assertTrue(still_valid(question, "Friday, 1 January 2027, 10:00", course)[0].endswith(end), question)

    def test_when_the_next_one_starts(self) -> None:
        runs = ["One run takes 35 minutes, and ten minutes are needed to prepare the next one."]
        self.assertEqual(worked_times("My run starts at 14:00. When can the next one start?", "Friday 1 January 2027, 14:00", runs), ["14:00 and 35 minutes are 14:35, and 10 minutes more are 14:45."])
        self.assertEqual(the_next_turn("My run starts at 14:00. When is it over?", runs), [])

    def test_less_than_a_day_before(self) -> None:
        runs = ["Cancel at least 24 hours before, otherwise the run counts as used."]
        asks = "My run is tomorrow at 9. Can I still cancel it this afternoon without losing it?"
        self.assertEqual(worked_times(asks, "Friday 1 January 2027, 14:00", runs), ["From now, 14:00 today, until 09:00 tomorrow are 19 hours, and that is less than 24 hours, so that is too late."])
        self.assertTrue(worked_times(asks, "Friday 1 January 2027, 08:00", runs)[0].endswith("so that is in time."))
        self.assertEqual(worked_times("My run is tomorrow at 9. When do I have to be there?", "Friday 1 January 2027, 14:00", runs), [])
        safety = ["Workshop safety. Before the first time everybody takes a course of two and a half hours; it is held every Wednesday at 13:30 in D11."]
        self.assertEqual(at_the_end("When is the safety course over?", safety), ["13:30 and 150 minutes are 16:00."])

    def test_when_we_arrive(self) -> None:
        trip = ["We set off on 22 February at 5:40 and reach the works after seven and a half hours."]
        self.assertEqual(arrival("When do we arrive at the glassworks?", trip), ["05:40 and 7 hours and 30 minutes are 13:10."])
        self.assertEqual(arrival("When do we leave?", trip), [])

    def test_a_quarter_more_time(self) -> None:
        exams = ["Whoever comes more than 30 minutes late is not let in.", "Students with a broken arm or a reading difficulty get a quarter more time."]
        self.assertTrue(with_more_time("My arm is broken. How long may I write in a two-hour exam?", exams)[0].endswith("150 minutes, that is 2 hours and 30 minutes."))
        self.assertTrue(worked_times("The exam starts at 10:00, takes two hours, and I get a quarter more time. When do I have to stop?", "Friday 1 January 2027, 14:00", exams)[0].endswith("so from 10:00 until 12:30."))
        self.assertEqual(with_more_time("How long may I write in a two-hour exam?", exams), [])

    def test_the_first_bus_arrives(self) -> None:
        bus = ["The bus leaves Ridge House at 5:50 and at 7:35 and takes 55 minutes.", "On Sundays only the later morning bus runs."]
        self.assertEqual(arrival("I take the first bus to the trailhead on a Tuesday. When do I arrive?", bus), ["05:50 and 55 minutes are 06:45."])
        self.assertEqual(arrival("I take the first bus to the trailhead on a Sunday. When do I arrive?", bus), [])

    def test_up_to_the_hut_and_back_down(self) -> None:
        hut = ["Mountain huts. The walk to the Cloud Hut takes four hours, back down two and a half. A bed costs 150 rupees."]
        self.assertIn("6 hours and 30 minutes", up_and_down("How long is the walk up to the Cloud Hut and back down?", hut)[0])
        self.assertEqual(up_and_down("How long is the walk up to the Cloud Hut?", hut), [])

    def test_parts_and_a_break(self) -> None:
        exam = "Sign language exam. It starts at 10:15. There are three parts of 40 minutes each and a break of 20 minutes."
        self.assertEqual(at_the_end("When is the sign language exam over?", [exam]), ["10:15 and 2 hours and 20 minutes are 12:35."])

    def test_two_parts_with_names(self) -> None:
        exam = "Diving exam. The exam has a written part of 30 minutes and a practical part of 50 minutes, with 15 minutes in between. It starts at 9:00."
        self.assertEqual(at_the_end("When is the diving exam over?", [exam]), ["09:00 and 1 hours and 35 minutes are 10:35."])

    def test_when_somebody_arrives(self) -> None:
        self.assertEqual(arrival("When am I at the hospital if I take the bus at 12:40?", BUS), ["12:40 and 25 minutes are 13:05."])
        self.assertEqual(arrival("What time do we arrive with the bus at 7:50 pm?", BUS), ["19:50 and 25 minutes are 20:15."])
        self.assertEqual(arrival("When am I there if I take the bus at 11:40?", BUS), [])  # no such bus
        self.assertEqual(arrival("When does the bus at 12:40 leave?", BUS), [])

    def test_when_to_be_there(self) -> None:
        shift = ["The late shift is from 13:15 to 20:30.", "Be there 10 minutes before."]
        self.assertEqual(there_before("When do I have to be on the ward if my shift begins at 13:15?", shift), ["10 minutes before 13:15 is 13:05."])
        self.assertEqual(there_before("When does the shift end that begins at 13:15?", shift), [])

    def test_whether_it_still_holds(self) -> None:
        valid = ["It is valid for two years."]
        self.assertIn("not valid any more", still_valid("I got my certificate in January 2024. Is it still valid?", NOW, valid)[0])
        self.assertIn("still valid", still_valid("I got my certificate in May 2026. Is it still valid?", NOW, valid)[0])
        self.assertEqual(still_valid("I got my certificate in January 2025. Is it still valid?", NOW, valid), [])  # it ends in this month

    def test_there_and_back(self) -> None:
        self.assertEqual(there_and_back("My sister isn't a student. What does she pay for the bus there and back?", BUS), ["2 trips at 30 rupees each are 60 rupees."])
        self.assertEqual(there_and_back("I'm a student. What do I pay for the bus there and back?", BUS), [])
        self.assertEqual(there_and_back("What does the bus cost there and back?", ["A ride costs 30 rupees, a return ticket 50 rupees."]), [])

    def test_the_time_for_one(self) -> None:
        exam = ["Each candidate has 50 minutes and three tasks."]
        self.assertEqual(time_for_each("How much time is there for each task on average?", exam), ["50 minutes for 3 tasks are about 16.7 minutes each."])
        self.assertEqual(time_for_each("How long is the exam?", exam), [])
        self.assertEqual(worked_times("When is the exam?", NOW, exam), [])

    def test_when_it_is_over(self) -> None:
        concert = ["Spring concert. The concert is on 19 March at 18:30 in B40. Doors open 40 minutes before. It lasts 2 hours and 10 minutes with the break."]
        self.assertEqual(at_the_end("At what time is the spring concert over?", concert), ["18:30 and 2 hours and 10 minutes are 20:40."])
        self.assertEqual(at_the_end("When does the concert begin?", concert), [])
        wall = ["Climbing wall. Beginners have an introduction of 45 minutes on Tuesdays at 17:30, which is free. Children under 12 climb only with an adult."]
        self.assertEqual(at_the_end("When is the introduction for beginners at the climbing wall over?", wall), ["17:30 and 45 minutes are 18:15."])
        self.assertEqual(at_the_end("When is the training at the climbing wall over?", wall), [])
        self.assertEqual(at_the_end("When is the exam over?", concert), [])
        self.assertEqual(at_the_end("When does the film end?", ["The film is shown at 17:00 and takes 90 minutes."]), ["17:00 and 1 hours and 30 minutes are 18:30."])

    def test_until_when_nobody_else_gets_it(self) -> None:
        cabins = ["If you are more than 15 minutes late, the cabin is given to somebody else."]
        self.assertEqual(too_late_from("My cabin is booked from 10:00. Until when do I have to be there?", cabins), ["10:00 and 15 minutes are 10:15."])
        self.assertEqual(too_late_from("My cabin is booked from 10:00. How many people fit in?", cabins), [])

    def test_how_long_with_renewals(self) -> None:
        loans = ["A small telescope is lent for 9 days, binoculars for 21 days.", "The telescope costs 75 rupees a day.", "It can be renewed once if nobody has asked for it."]
        self.assertEqual(with_renewals("For how many days can I have the small telescope at most if I renew it?", loans), ["9 days and 1 more time 9 days are 18 days."])
        self.assertEqual(with_renewals("How long is the telescope?", loans), [])
        self.assertEqual(with_renewals("For how many days can I keep a book if I renew it as often as I can?", ["Books are lent for 21 days and can be renewed twice for 14 days each."]), ["21 days and 2 more times 14 days are 49 days."])
        self.assertEqual(with_renewals("For how long can I keep a score altogether?", ["Scores are lent for 14 days and can be renewed three times."]), ["14 days and 3 more times 14 days are 56 days."])

    def test_between_two_days(self) -> None:
        project = ["The title is handed in by 22 January and the report by 16 April."]
        self.assertEqual(between_two_days("How many weeks are there between handing in the title and the report?", project), ["From 22 January to 16 April are 84 days, which is 12 weeks."])
        self.assertEqual(between_two_days("When is the report due?", project), [])

    def test_words_that_are_numbers_in_one_language_only(self) -> None:
        for text, same in (("It can be renewed once.", "It can be renewed once."), ("Wann öffnet das Museum?", "Wann öffnet das Museum?"), ("There are bees in the hall.", "There are bees in the hall."),
                           ("a las once de la mañana", "a las 11 de la mañana"), ("das baje aana", "10 baje aana"), ("once días", "11 días"), ("main doston ke saath hoon", "main doston ke saath hoon")):
            self.assertEqual(in_digits(text), same)


    def test_when_it_has_run_and_is_cold(self) -> None:
        kiln = ["The kiln is loaded on Tuesdays at 16:00, fires for eleven hours and has to cool for 24 hours before it is opened."]
        self.assertEqual(worked_times("The kiln is loaded on Tuesday at 16:00. When has it finished firing?", "Friday 1 January 2027, 14:00", kiln), ["16:00 and 11 hours are 03:00 on Wednesday."])
        self.assertTrue(worked_times("When is the kiln opened?", "Friday 1 January 2027, 14:00", kiln)[0].endswith("24 hours later it is 03:00 on Thursday."))
        self.assertEqual(worked_times("When is the kiln loaded?", "Friday 1 January 2027, 14:00", kiln), [])
        self.assertEqual(worked_times("When does the library open?", "Friday 1 January 2027, 14:00", kiln), [])
        taster = ["Glass blowing taster. Tasters are held on Fridays, start at 15:10 and take an hour and a quarter."]
        self.assertTrue(at_the_end("At what time does the taster finish?", taster)[0].endswith("are 16:25."))

    def test_how_long_one_is_away(self) -> None:
        self.assertEqual(how_long("How many hours are we away on the excursion?", ["The bus leaves the college at 6:45 and comes back at about 17:30."]), ["From 06:45 to 17:30 is 10 hours and 45 minutes, 645 minutes."])
        self.assertEqual(how_long("How many hours are we away?", ["We leave on 9 April at 5:40 and come back on 11 April at about 21:00."]), [])

    def test_over_at(self) -> None:
        tour = ["A guided tour for up to 15 people costs 600 rupees and takes 50 minutes.", "On Saturdays it closes at 13:00."]
        self.assertEqual(worked_times("The guided tour begins at 11:20. When is it over?", "Friday 1 January 2027, 14:00", tour), ["11:20 and 50 minutes are 12:10."])
        self.assertEqual(worked_times("The concert begins at 11:20. When is it over?", "Friday 1 January 2027, 14:00", tour), [])


if __name__ == "__main__":
    unittest.main()
