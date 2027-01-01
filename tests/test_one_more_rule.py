import unittest

from backend.one_more_rule import how_many_groups, leaves_something_out, one_more_rule
from backend.over_time import by_time
from backend.quantities import counted, worked_out

ROOMS = ["Student rooms. A single room costs 5,200 rupees a month, a place in a double room 3,100 rupees. Electricity is included, internet is another 180 rupees a month."]
MAPS = ["Map shop. A printed map costs 110 rupees, on waterproof paper 190 rupees. Students get 20 percent off printed maps."]
VISIT = ["Mineral collection. A visit is 40 rupees, and children under 10 never pay. A guided tour for up to 15 people costs 600 rupees."]


class OneMoreRuleTest(unittest.TestCase):
    def test_with_something_that_costs_more(self) -> None:
        self.assertEqual(one_more_rule("What does a place in a double room with internet cost a month?", ROOMS), ["3100 rupees and 180 rupees are 3280 rupees."])
        self.assertEqual(one_more_rule("What does a single room with internet cost?", ROOMS), ["5200 rupees and 180 rupees are 5380 rupees."])
        self.assertEqual(one_more_rule("What does a single room with electricity cost?", ROOMS), [])
        self.assertEqual(worked_out("What does a place in a double room with internet cost a month?", ROOMS[0].split(". ")), [])

    def test_the_difference(self) -> None:
        self.assertEqual(one_more_rule("How much more is a waterproof map than a normal one?", MAPS), ["190 rupees minus 110 rupees are 80 rupees."])
        self.assertEqual(one_more_rule("How much do I save with my own rope?", ["The price is 1,100 rupees, with your own rope 950 rupees."]), ["1100 rupees minus 950 rupees are 150 rupees."])
        self.assertEqual(one_more_rule("How much more is a globe than a map?", MAPS), [])

    def test_a_student_buys_one(self) -> None:
        self.assertEqual(by_time("What does a student pay for a printed map?", MAPS, lambda _: []), ["The price is 110 rupees, and with 20 percent off 88 rupees."])

    def test_all_prizes(self) -> None:
        prizes = ["The first prize is 20,000 rupees, the second 12,000 and the third 6,000 rupees."]
        self.assertEqual(one_more_rule("How much money do all three prizes come to?", prizes), ["20000 and 12000 and 6000 rupees are 38000 rupees."])
        self.assertEqual(one_more_rule("How much is the first prize?", prizes), [])

    def test_the_rest_and_the_deposit(self) -> None:
        trip = ["The excursion is from 12 to 15 February. It costs 3,900 rupees with bus. Sign up by 29 January and pay 1,200 rupees at once, the rest on the bus."]
        self.assertEqual(one_more_rule("How much do I still have to pay on the bus?", trip), ["3900 rupees minus 1200 rupees are 2700 rupees."])
        hammers = ["Hammers are lent for 30 rupees a day. A deposit of 400 rupees is taken for each hammer."]
        self.assertEqual(one_more_rule("We need five hammers. How much deposit is that?", hammers), ["5 times 400 rupees is 2000 rupees."])
        self.assertEqual(one_more_rule("How much deposit is that?", hammers), [])

    def test_how_many_groups(self) -> None:
        self.assertEqual(how_many_groups("We are 31 visitors and all want the guided tour. How many tours do we need?", VISIT), ["31 people with at most 15 in each tour need 3 tours."])
        self.assertEqual(how_many_groups("How many tents do we need for 45 people?", ["Each tent sleeps four people."]), ["45 people with at most 4 in each tent need 12 tents."])
        self.assertEqual(counted("We are 30 visitors. How many tours do we need?", VISIT), [])
        self.assertTrue(counted("Can 20 people go on one guided tour?", VISIT)[0].endswith("over the limit."))

    def test_an_age_is_no_number_of_things(self) -> None:
        self.assertEqual(worked_out("My daughter is 7. Does she pay for the collection?", VISIT[0].split(". ")), [])
        self.assertEqual(worked_out("I'm 17. What does a visit cost?", VISIT[0].split(". ")), [])
        self.assertIn("280 rupees", worked_out("What do 7 visits cost?", VISIT[0].split(". "))[0])

    def test_what_other_rules_would_take_for_a_price_for_each(self) -> None:
        stall = ["The market stall. The stall is 300 rupees a day and is shared by all who sell. Rolls are sold at six for 50 rupees."]
        self.assertEqual(by_time("Five of us share the market stall. What does each of us pay?", stall, lambda _: ["5 times 300 rupees is 1500 rupees."]), ["300 rupees shared by 5 is 60 rupees each."])
        self.assertEqual(by_time("What do 18 rolls cost?", stall, lambda _: []), ["18 are 3 times 6, so 3 times 50 rupees = 150 rupees."])
        self.assertEqual(by_time("What do 20 rolls cost?", stall, lambda _: ["20 times 50 rupees is 1000 rupees."]), [])
        self.assertEqual(by_time("We took six trays. How much deposit is that?", ["Trays cost a deposit of 50 rupees each."], lambda _: []), ["6 times 50 rupees is 300 rupees."])

    def test_better_nothing_than_a_part(self) -> None:
        flour = ["Wheat flour is 42 rupees a kilo. From 10 kilos on there is a tenth off."]
        self.assertTrue(leaves_something_out("How much is 15 kilos of wheat flour?", "15 times 42 rupees is 630 rupees.", flour))
        self.assertFalse(leaves_something_out("How much is 5 kilos of wheat flour?", "5 times 42 rupees is 210 rupees.", flour))
        late = ["Late books cost 6 rupees a day each, up to 90 rupees a book."]
        self.assertTrue(leaves_something_out("I bring a book back 20 days late. What's the fine?", "20 times 6 rupees is 120 rupees.", late))
        cake = ["Each tier costs 850 rupees. Order five weeks ahead and pay half at once."]
        self.assertTrue(leaves_something_out("How much do I pay at once for four tiers?", "4 times 850 rupees is 3400 rupees.", cake))


if __name__ == "__main__":
    unittest.main()
