"""A yes or a no to questions about rooms, and questions that go on about the same room: backend/room_answers.py and backend/assistant.py."""

from datetime import timedelta
from functools import partial

from backend.core import campus_timezone, utc_now
from backend.other_languages import in_english
from backend.room_answers import the_floors
from backend.room_sizes import about_sizes
from backend.room_words import room_in_words
from tests.test_knowledge import ModelCase


class TestRoomAnswers(ModelCase):
    def says(self, *cases: "tuple[str, str]") -> None:
        for question, said in cases:
            with self.subTest(question):
                self.assertIn(said, self.ask(question)["response"])

    def test_whether_a_group_fits(self) -> None:
        self.says(("We are 70, is A101 enough for us?", "No, A101 has 60 seats, 10 too few for 70 people."), ("Could 40 people sit in A101?", "Yes, A101 has 60 seats, enough for 40 people."),
                  ("Would a group of 70 fit into A101 or is it too small?", "No, A101 has 60 seats"), ("Which is better for 100 people, A101 or S102?", "S102, because the other one is too small"))
        self.assertEqual(self.asked, [])

    def test_which_of_two_is_larger(self) -> None:
        self.says(("Does A101 or S102 have more chairs?", "S102 is the larger one"), ("Is A101 bigger than S102?", "No, A101 has 60 seats and S102 120."), ("Is A101 smaller than S102?", "Yes, A101 has 60 seats"))

    def test_where_it_is(self) -> None:
        room = next(s for s in self.store.spaces.values() if s["code"] == "A101")
        house = self.store.buildings[room["building_id"]]["name"]
        self.says((f"Is A101 in the {house}?", "Yes, A101 is in"), ("Are A101 and A102 in the same building?", "Yes, A101 is in"), (f"How many floors does the {house} have?", "floor"))

    def test_rooms_without_a_projector(self) -> None:
        said = self.ask("Which rooms have no projector?")["response"]
        without = [s["code"] for s in self.store.spaces.values() if s["tenant_id"] == "north-college" and not s.get("has_projector")]
        self.assertTrue("without a projector" in said or not without, said)
        self.assertNotIn("Only rooms with a projector", said)

    def test_what_nobody_has_entered(self) -> None:
        self.assertIn("nobody has entered that", self.ask("Is there a whiteboard in A101?")["response"])
        for question in ("Who cleans A101?", "How often is A101 used?", "What is the code of the door to A101?", "Is the AC on in A101?"):
            self.answers = ["I do not know that."] * 3
            said = self.ask(question)["response"]
            self.assertNotIn("A101 is", said, question)

    def test_a_question_goes_on_about_the_room(self) -> None:
        for question, said in (("Is it free now?", "A101 is"), ("Which building is it in?", "A101 is"), ("Is that enough for 70 people?", "No, A101 has 60 seats"), ("Is there a projector in it?", "A101 has")):
            self.ask("How many seats does A101 have?")
            self.assertIn(said, self.ask(question)["response"], question)
        self.ask("Which rooms are free now?")
        self.assertIn("at least 100 seats", self.ask("And for 100 people?")["response"])

    def test_all_day_and_before_an_hour(self) -> None:
        day = utc_now().astimezone(campus_timezone(self.store.organizations["north-college"])) + timedelta(days=200)
        self.says((f"Is A101 free on {day:%Y-%m-%d} the whole day?", "Yes. Nothing is booked"), (f"Is A101 free on {day:%Y-%m-%d} before 10?", "08:00 to 10:00"))

    def test_a_document_says_more_about_it(self) -> None:
        self.add("Food and drinks. Coffee may be taken into the classrooms on the ground floor only.", "Food.txt")
        self.answers = [[("search_documents", {"query": "coffee classroom"})], "Coffee may be taken into the classrooms on the ground floor only."]
        self.assertIn("ground floor", self.ask("Can I take my coffee into A101?")["response"])

    def test_two_buildings_with_as_many_rooms(self) -> None:
        houses = {"Barn House": [{"capacity": 20}, {"capacity": 30}], "Mill": [{"capacity": 10}, {"capacity": 20}], "Shed": [{"capacity": 10}]}
        self.assertEqual(about_sizes("which building has the most rooms?", [], [], houses, [], str), "Barn House and Mill have the most rooms, 2 each. Shed: 1.")

    def test_the_largest_free_one(self) -> None:
        self.says(("What is the biggest free room now?", "The largest free room now is"), ("Which room is free longest?", "Free the longest"), ("What is the smallest room that fits 61?", "for 61 people is"))

    def test_between_two_sizes_and_on_a_floor(self) -> None:
        self.says(("Which rooms seat between 50 and 70 people?", "with 50 to 70 seats"), ("Which rooms are on the first floor?", "on floor 1"), ("Is A101 always free?", "A101 is"),
                  ("Are all rooms free now?", "rooms are free"), ("Is the biggest room free now?", "is"), ("Who booked A101?", "I cannot see who it is"), ("Is there a bigger room than A101 free now?", "Larger than A101 (60 seats) and free now"))
        for question in ("Is A101 always free?", "Are all rooms free now?"):
            self.assertFalse(self.ask(question)["response"].startswith("Yes, A101"), question)

    def test_if_not_which_other_one(self) -> None:
        self.says(("We are 90. Do we fit into A101, and if not, which room is big enough?", "is large enough: "), ("Is A101 free now, and if not, which other room can I use?", "A101"))
        self.assertTrue(self.ask("Can A101 take 70 people? And A101?")["response"].startswith("No, A101 has 60 seats"))
        self.ask("How many seats does A101 have?")
        another = next(r["code"] for r in self.store.spaces.values() if r["tenant_id"] == "north-college" and r["capacity"] > 60)
        self.assertRegex(self.ask(f"Is it smaller than {another}?")["response"], rf"Yes, A101 has 60 seats and {another} \d+")
        self.assertRegex(self.ask(f"Is {another} larger than A101, and is it free now?")["response"], rf"Yes, {another} has \d+ seats and A101 60\. {another} ")

    def test_yes_or_no_about_a_number_or_the_largest(self) -> None:
        self.says(("Does A101 have more than 50 seats?", "Yes, A101 has 60 seats"), ("Does A101 have fewer than 50 seats?", "No, A101 has 60 seats"), ("Is A101 the largest room?", "No, the largest one"), ("Is there a room with 60 seats?", "with at least 60 seats"),
                  ("Is there a room with 5000 seats?", "No, there is no room with 5000 seats"), ("How many rooms have a projector?", "have a projector"), ("Is A101 smaller than the other rooms?", "the smallest"))
        self.assertNotIn("name a room code", self.ask("How do I get a parking space at the college?")["response"])

    def test_groups_and_seats_that_are_left(self) -> None:
        self.says(("Will 2 groups of 25 fit into A101?", "Yes, A101 has 60 seats, enough for 50 people"), ("Will three groups of 25 fit into A101?", "No, A101 has 60 seats, 15 too few for 75 people"),
                  ("If 40 people are in A101, how many seats are left?", "so 20 are left"), ("Is there room for 30 more people in A101 if 40 are already there?", "No, A101 has 60 seats, 10 too few for 70 people"),
                  ("Which rooms have more than 20 and fewer than 70 seats?", "with more than 20 and fewer than 70 seats"), ("Are there any rooms on the ninth floor?", "room"))

    def test_the_way_from_one_room_to_another(self) -> None:
        another = next(r["code"] for r in self.store.spaces.values() if r["tenant_id"] == "north-college" and r["capacity"] > 60)
        self.assertTrue(self.ask(f"How do I get from A101 to {another}?")["response"].startswith(f"Directions to {another}"))
        self.assertTrue(self.ask(f"How do I get to A101 from {another}?")["response"].startswith("Directions to A101"))

    def test_my_lunch_is_no_booking(self) -> None:
        self.answers = ["I do not know whether lunch is allowed in A101."] * 3
        said = self.ask("Can I take my lunch into A101, or is there another room for that?")["response"]
        self.assertNotIn("bookings", said)
        self.assertNotIn("A101 is", said)

    def test_it_goes_on_with_a_time_or_the_largest(self) -> None:
        for question, said in (("And what's on there tomorrow morning?", "A101"), ("And tomorrow morning?", "A101"), ("And is anything on tomorrow?", "A101 on")):
            self.ask("How many seats does A101 have?")
            answer = self.ask(question)["response"]
            self.assertIn(said, answer, question)
            self.assertNotIn("is a classroom", answer, question)
        for question in ("And the biggest one?", "Which of them is the smallest?"):
            self.ask("Which rooms are free now?")
            self.assertIn("free room now is", self.ask(question)["response"], question)

    def test_a_thing_of_a_document_is_no_room(self) -> None:
        self.add("Bottles. We sell bottles of 30 ml and of 100 ml. On Saturday 5 June 2027 there is a flea market from 9:00 to 13:00.", "Bottles.txt")
        self.answers = ["The largest bottle holds 100 ml."] * 3
        self.assertIn("100 ml", self.ask("What is the largest bottle you sell?")["response"])
        self.answers = ["There is a flea market from 9:00 to 13:00."] * 3
        self.assertIn("flea market", self.ask("What's on on 5 June 2027?")["response"])
        self.assertIn("largest rooms are", self.ask("What is the largest room?")["response"])

    def test_a_fault_and_a_question(self) -> None:
        another = next(r["code"] for r in self.store.spaces.values() if r["tenant_id"] == "north-college" and r["capacity"] > 60)
        for question, said in ((f"The lamp over the board in A101 is broken, and is {another} free now?", f"{another} is"), (f"The heating in A101 is off, and is {another} free now?", f"{another} is"), ("The projector in A101 is broken. Which other room can I use now?", "ree now")):
            answer = self.ask(question)
            self.assertIn(said, answer["response"], question)
            self.assertRegex(answer["suggestion"], r"^Report a fault: The (?:(?:lamp over the board|projector) in A101 is broken|heating in A101 is off)$")
            self.assertNotIn("A101 (", answer["response"])

    def test_what_a_document_says_about_a_room(self) -> None:
        self.add("Chess club. The chess club meets in A101 on Wednesdays from 18:00 to 20:00. The pool is 9 metres deep. Lockers stand beside the porter's desk.", "Club.txt")
        for question in ("Who is in A101 on Wednesday evening?", "What is A101 used for?", "Is there a room with a pool?", "Which room has the lockers?", "Which rooms does the chess club use?", "I'm in A101. Where is the porter's desk?"):
            self.answers = ["A document says it."] * 3
            self.assertEqual(self.ask(question)["response"], "A document says it.", question)
        self.answers = ["I do not know that."] * 3
        self.assertNotRegex(self.ask("I need a room to sleep tonight")["response"], r"rooms are free (?!tomorrow)")
        for question, said in (("Is A101 free on Friday at 9?", "A101 is"), ("How many seats does A101 have?", "60"), ("Which rooms are free now?", "free"), ("What's the difference between A101 and A102?", "A101 is a classroom for 60 people")):
            self.answers = ["A document says it."] * 3
            self.assertIn(said, self.ask(question)["response"], question)

    def test_what_no_list_of_rooms_tells(self) -> None:
        for question in ("Do I need a key for the lab?", "I lost my umbrella in a lecture room", "What rooms can a wheelchair get into?", "Free rooms now? And tomorrow at 9?", "Is the largest room free now and the smallest?"):
            self.answers = ["I do not know that."] * 3
            said = self.ask(question)["response"]
            self.assertIn("do not know", said, question)
        for question, said in (("Which rooms are not free now?", "in use now"), ("Which room is used the most?", "I do not know that"), ("How many rooms are free now and how many are in use?", "booked with nobody checked in yet"), ("Which floor is A101 on and is S102 bigger?", "A101 is a classroom"), ("How many seats are there in total?", "rooms together have"), ("What is the second largest room?", "The second largest room is"), ("Is A101 smaller than the largest room?", "Yes, A101 has 60 seats"), ("Is A101 free all week?", "booked in A101"),
                               ("Somewhere to sit with 60 friends tomorrow at 9?", "at least 61 seats"), ("What classes are there next week?", ""), ("Which floor has the most rooms?", "floor")):
            self.assertIn(said, self.ask(question)["response"], question)

    def test_something_is_lost(self) -> None:
        self.add("Lost and found. Things that are found are kept for ten weeks at the porter's desk.", "Lost.txt")
        self.answers = ["Ask at the porter's desk."] * 3
        self.assertIn("porter", self.ask("I left my bag in A101")["response"])
        self.assertIn("Where do lost things go", str(self.asked[0]))

    def test_a_class_and_its_room(self) -> None:
        start = self.days_from_now(1)
        self.add_class("A101", start, start + 50, "Basket weaving")
        said = self.ask("What time is basket weaving tomorrow and is the room big enough for 900?")["response"]
        self.assertIn("Basket weaving in A101", said)
        self.assertIn("No, A101 has 60 seats", said)

    def test_not_free_in_other_languages(self) -> None:
        for question in ("अभी कौन से कमरे खाली नहीं हैं?", "હાલ કયા રૂમ ખાલી નથી?"):
            self.assertIsNone(in_english(question), question)
        self.assertEqual(in_english("कोई कमरा अभी खाली है या नहीं?"), "which rooms are free now?")

    def test_rooms_on_floors(self) -> None:
        rooms = [{"capacity": 10, "f": "Ground floor"}, {"capacity": 20, "f": "Floor 1"}, {"capacity": 30, "f": "Floor 1"}]
        said = partial(the_floors, rooms=rooms, floor_name=lambda r: r["f"])
        self.assertEqual(said("which floor has the most rooms?"), "Floor 1 has the most rooms. Ground floor: 1 room, Floor 1: 2 rooms.")
        self.assertEqual(said("are all rooms on the same floor?"), "No. Ground floor: 1 room, Floor 1: 2 rooms.")
        self.assertEqual(said("how many seats are there altogether?"), "All 3 rooms together have 60 seats.")
        self.assertEqual(said("which rooms are free?"), "")

    def test_in_other_languages(self) -> None:
        self.assertEqual(room_in_words("No, K15 has 48 seats, 12 too few for 60 people.", "Passen 60 Leute in K15?"), "Nein, K15: 48 Plätze.")
        self.assertEqual(room_in_words("The largest free room now is K15 (48 seats), free until Sun 3 Jan, 10:00.", "Welcher freie Raum ist der größte?"), "K15 (48 Plätze) ist jetzt frei.")
