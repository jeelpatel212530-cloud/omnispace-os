import unittest

from backend.price_list import apart, beds, brought_back_dirty, for_so_much, given_back, half_for, limits_of_things, longer, price_list, priced, waited_long_enough

SHOP = ["The farm shop sells milk for 58 rupees a litre, eggs for 7 rupees each and honey for 320 rupees a jar.", "Students get 10 percent off everything except honey.", "Orders above 1,000 rupees are brought to your door free of charge."]
SOIL = ["A soil test takes 6 working days and costs 90 rupees for students and 260 rupees for farmers."]


class TestPriceList(unittest.TestCase):
    def says(self, found: "list[str]", *words: str) -> None:
        self.assertEqual(len(found), 1, found)
        for word in words:
            self.assertIn(word, found[0])

    def test_each_thing_has_its_own_price(self) -> None:
        self.assertEqual([(set(p.thing) & {"milk", "egg", "honey"}, p.rupees, p.unit) for p in price_list(SHOP)], [({"milk"}, 58, "litre"), ({"egg"}, 7, ""), ({"honey"}, 320, "jar")])
        self.assertEqual([(p.rupees, p.who) for p in price_list(SOIL)], [(90, "student"), (260, "farmer")])
        self.assertEqual(price_list(["The best film wins 25,000 rupees.", "A deposit of 500 rupees is returned.", "Helpers earn 420 rupees a day."]), [])

    def test_some_of_a_thing(self) -> None:
        self.says(priced("What do 6 litres of milk cost?", SHOP), "348 rupees")
        self.says(priced("How much is a dozen eggs?", SHOP), "84 rupees")
        self.says(priced("What do 10 eggs cost me as a student?", SHOP), "70 rupees before", "63 rupees with 10 percent off")
        self.says(priced("What do 2 jars of honey cost me as a student?", SHOP), "is 640 rupees.")
        self.says(priced("What would 4 soil tests cost me as a student?", SOIL), "360 rupees")
        self.says(priced("I need 20 pots. What will that be?", ["Seeds are free, pots cost 15 rupees each."]), "300 rupees")

    def test_several_things_that_come_back_dirty(self) -> None:
        store = ["Costumes are lent for five days, 60 rupees each.", "Bring them back washed; otherwise the cleaning costs 140 rupees for each costume."]
        self.says(brought_back_dirty("I brought two costumes back dirty. What will they charge me?", store), "280 rupees")
        self.assertEqual(brought_back_dirty("I brought two costumes back. What will they charge me?", store), [])

    def test_whether_enough_time_has_passed(self) -> None:
        blood = ["Men can give blood every three months, women every four months."]
        self.says(waited_long_enough("I'm a man and gave blood two months ago. May I give blood again?", blood), "too early")
        self.says(waited_long_enough("I'm a woman and gave blood 3 months ago. Can I give blood again?", blood), "4 months", "too early")
        self.says(waited_long_enough("As a man I gave blood 14 weeks ago, can I again?", blood), "long enough")
        self.assertEqual(waited_long_enough("I gave blood two months ago. May I give blood again?", blood), [])  # who?
        self.says(waited_long_enough("I borrowed a tent a week ago, may I borrow one again?", ["You can borrow a tent once in 14 days."]), "too early")
        self.assertEqual(waited_long_enough("I lost my card a week ago. Can I get another card?", ["The laundry washes cards every 2 weeks.", "A new card costs 50 rupees."][1:]), [])

    def test_nothing_where_it_is_not_sure(self) -> None:
        self.assertEqual(priced("What do 4 soil tests cost?", SOIL), [])  # for whom?
        self.assertEqual(priced("What do a dozen eggs cost?", ["A dozen eggs cost 84 rupees."]), [])
        self.assertEqual(priced("What do I pay for lunch with three courses?", ["Lunch with three courses costs 140 rupees."]), [])
        self.assertEqual(priced("What is left to pay on 29 January?", ["The trip costs 2,000 rupees."]), [])
        self.assertEqual(priced("What do 3 kilos of milk cost?", SHOP), [])
        self.assertEqual(priced("What do 70 units of electricity and the rent cost?", ["Electricity costs 6 rupees a day."]), [])
        self.assertEqual(priced("When do 6 cows give milk?", SHOP), [])

    def test_half_a_difference_and_some_of_it_back(self) -> None:
        clinic = ["A check-up costs 250 rupees, a vaccination 180 rupees.", "Students pay half for the check-up."]
        self.says(half_for("What does a check-up for my dog cost me as a student?", clinic), "125 rupees")
        self.assertEqual(half_for("What does a check-up cost?", clinic), [])
        self.says(apart("How much more does a farmer pay for a soil test than a student?", SOIL), "170 rupees")
        trip = ["The price is 2,950 rupees with the bus, both nights and breakfast.", "Until 15 February you get 60 percent back if you withdraw, after that nothing."]
        self.says(given_back("If I withdraw on 12 February, how much do I get back?", trip), "1770 rupees")
        self.assertEqual(given_back("If I withdraw on 20 February, how much do I get back?", trip), [])

    def test_what_the_money_is_enough_for(self) -> None:
        self.says(for_so_much("How many eggs can I buy with 70 rupees without a discount?", SHOP), "enough for 10")
        self.says(for_so_much("How many litres of milk can we get for 200 rupees?", SHOP), "enough for 3", "26 rupees are left")
        self.assertEqual(for_so_much("How many students can I invite with 70 rupees?", SHOP), [])

    def test_limits_without_a_usual_unit(self) -> None:
        self.says(limits_of_things("I'm 17, can I get the licence?", ["You must be at least 18 years old."]), "less than 18", "not old enough")
        self.says(limits_of_things("My sister is 19, may she come?", ["You must be at least 18 years old."]), "so that is old enough")
        self.says(limits_of_things("My daughter is ten. Can she go alone?", ["Children under 12 come only with an adult."]), "10 is under 12")
        self.says(limits_of_things("I have 350 grams of soil. Is that enough?", ["Bring at least 500 grams of dry soil."]), "not enough")
        self.says(limits_of_things("Could I hand in seven soil samples?", ["No more than five samples from one person in a week."]), "over the limit")
        self.says(limits_of_things("I've got 130 credits. Can I start?", ["You need 120 credits before you can start."]), "so that is enough")
        self.assertEqual(limits_of_things("I'm 20 minutes late, may I come in?", ["You must be at least 18 years old."]), [])
        self.says(limits_of_things("May I have two tables?", ["Every student can have one table for a project."]), "over the limit")
        self.assertEqual(limits_of_things("May I have two chairs?", ["Every student can have one table for a project."]), [])
        self.assertEqual(limits_of_things("We are 5 friends", ["Bring at least 500 grams of dry soil."]), [])

    def test_longer_and_beds(self) -> None:
        thesis = ["The thesis is written within 16 weeks.", "The time can be made longer once, by 4 weeks, if you are ill."]
        self.says(longer("How many weeks do I have with the extension?", thesis), "20 weeks")
        self.assertEqual(longer("How many weeks do I have?", thesis), [])
        self.says(beds("How many people can sleep in the hostel?", ["There are 9 double rooms."]), "18 people")
        self.says(beds("How many students can stay there?", ["There are 4 single rooms and 6 double rooms."]), "together 16")


if __name__ == "__main__":
    unittest.main()
