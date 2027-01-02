"""A yes or a no to questions about rooms, and questions that go on about the same room: backend/room_answers.py and backend/assistant.py."""

from datetime import timedelta

from backend.core import campus_timezone, utc_now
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

    def test_in_other_languages(self) -> None:
        self.assertEqual(room_in_words("No, K15 has 48 seats, 12 too few for 60 people.", "Passen 60 Leute in K15?"), "Nein, K15: 48 Plätze.")
        self.assertEqual(room_in_words("The largest free room now is K15 (48 seats), free until Sun 3 Jan, 10:00.", "Welcher freie Raum ist der größte?"), "K15 (48 Plätze) ist jetzt frei.")
