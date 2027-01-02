import json
import unittest
from typing import Any, Dict, List
from unittest.mock import patch

from backend import campus_program
from backend.local_llm import LocalModel
from backend.second_look import is_worth_it, says_the_same, showed_its_day, showed_its_sum, taken_from
from tests.test_knowledge import ModelCase

CAMP = "Camp by the river. A tent for four people is 120 rupees a night. Firewood is sold in bundles at 35 rupees. The guard is paid 90 rupees by each group. The gate closes at 21:30."
ASKS = "We take two tents for three nights and buy four bundles of firewood. How much will our group have spent when we leave, the guard included?"


class TestASecondLook(ModelCase):
    """A model that answers at once, and thinks only where something has to be worked out."""

    def setUp(self) -> None:
        super().setUp()
        self.add(CAMP, "Camp.txt")
        self.thoughts: List[Any] = []
        self.use(LocalModel("http://model/v1", "large:12b", "", transport=self.both, thinking=False, for_sums=True))

    def both(self, url: str, body: Dict[str, Any], seconds: float) -> Dict[str, Any]:
        if body.get("reasoning_effort") == "none":
            return self.transport(url, body, seconds)
        self.asked.append(json.loads(json.dumps(body)))
        thought = self.thoughts.pop(0)
        if isinstance(thought, Exception):
            raise thought
        return {"choices": [{"message": {"role": "assistant", "reasoning": "6 tents and nights, 720, 140, 90", "content": thought}}]}

    def test_a_sum_is_thought_about(self) -> None:
        self.answers = ["You will have spent 810 rupees: 720 rupees for the tents and 90 rupees for the guard."] * 3
        self.thoughts = ["Your group will have spent 950 rupees: 720 for the tents, 140 for the firewood and 90 for the guard."]
        said = self.ask(ASKS)
        self.assertIn("950 rupees", said["response"])
        self.assertEqual(self.thoughts, [])
        self.assertIn("120 rupees a night", self.asked[-1]["messages"][1]["content"])
        self.assertNotIn("810", json.dumps(self.asked[-1]))  # its first answer is not shown to it

    def test_what_only_has_to_be_looked_up_is_answered_at_once(self) -> None:
        self.answers = ["The gate closes at 21:30."] * 2
        self.assertIn("21:30", self.ask("When does the gate of the camp close?")["response"])
        self.assertTrue(all(body.get("reasoning_effort") == "none" for body in self.asked))

    def test_when_the_server_cannot_read_what_it_thought_it_thinks_once_more(self) -> None:
        self.answers = ["You will have spent 810 rupees: 720 rupees for the tents and 90 rupees for the guard."] * 3
        self.thoughts = [OSError("HTTP Error 500: Internal Server Error"), "Your group will have spent 950 rupees: 720 for the tents, 140 for the firewood and 90 for the guard."]
        self.assertIn("950 rupees", self.ask(ASKS)["response"])
        self.assertEqual([body["temperature"] for body in self.asked[-2:]], [0, 0.5])
        self.answers, self.thoughts = ["You will have spent 810 rupees: 720 rupees for the tents and 90 rupees for the guard."] * 3, [OSError("HTTP Error 500: Internal Server Error")] * 2
        self.assertIn("810 rupees", self.ask(ASKS)["response"])
        self.assertEqual(self.thoughts, [])

    def test_when_it_thinks_in_circles_it_thinks_once_more(self) -> None:
        self.answers = ["You will have spent 810 rupees: 720 rupees for the tents and 90 rupees for the guard."] * 3
        self.thoughts = ["", "Your group will have spent 950 rupees: 720 for the tents, 140 for the firewood and 90 for the guard."]
        self.assertIn("950 rupees", self.ask(ASKS)["response"])
        self.assertEqual(self.thoughts, [])

    def test_when_thinking_leads_nowhere_it_is_asked_to_go_on(self) -> None:
        parts, whole = "The two tents cost 720 rupees for three nights, and the firewood costs 35 rupees a bundle.", "The tents cost 720 rupees and the firewood 4 x 35 = 140 rupees: 720 + 140 = 860 rupees."
        self.answers, self.thoughts = [parts, parts, whole], ["", ""]
        said = self.ask("We take two tents for three nights and four bundles of firewood. What do we pay?")
        self.assertIn("860 rupees", said["response"])
        self.assertEqual((self.answers, self.thoughts), ([], []))

    def test_a_wrong_day_after_thinking_takes_no_right_one_away(self) -> None:
        self.add("Farm work. It takes ten weeks and begins on 10 May. Send your form to Mr Oduya no later than five weeks before it begins.", "Farm.txt")
        first = "You must send the form no later than five weeks before the farm work begins. It begins on 10 May, so the deadline is 5 April."
        for thought, kept in (("You must send the form by 3 April.", "5 April"), ("You must send the form by 5 April.", "5 April"), ("The farm work ends on 19 July.", "19 July")):
            self.answers, self.thoughts = [first] * 3, [thought]
            self.assertIn(kept, self.ask("By when must Mr Oduya have my form for the farm work?")["response"], thought)
            self.assertEqual(self.thoughts, [])

    def test_what_no_source_speaks_of_stays_unknown(self) -> None:
        self.add("The bus to the camp leaves at 7:35 and needs 55 minutes.", "Bus.txt")
        self.answers, self.thoughts = ["The bus to the camp needs 55 minutes. It leaves at 7:35."] * 3, ["I do not know."]
        said = self.ask("How much earlier does the bus to the camp arrive than a taxi?")
        self.assertNotIn("55", said["response"])
        self.assertEqual((said["sources"], self.thoughts), ([], []))

    def test_whether_a_room_is_free_is_no_sum(self) -> None:
        self.add("Open day. On Saturday, 5 June 2027, the college is open to all. At 14:00 children build a windmill in A101. Entry is free.", "Open day.txt")
        self.answers, self.thoughts = ["A101 is not free at 14:00 on 5 June: children build a windmill there."] * 3, ["Yes, entry is free."]
        self.assertIn("windmill", self.ask("Is A101 free on 5 June 2027 at 14:00?")["response"])
        self.assertEqual(len(self.thoughts), 1)

    def test_nothing_known_after_thinking_changes_nothing(self) -> None:
        first = "The two tents cost 720 rupees for three nights."
        for thought in ("I do not know that.", "", "They cost 720 rupees."):
            self.answers, self.thoughts = [first] * 3, [thought] * (1 if thought else 2)
            self.assertEqual(self.ask("We take two tents for three nights and cook for ourselves. What do the tents cost?")["response"], first, thought)
            self.assertEqual(self.thoughts, [])


class TestWhenItIsWorthIt(unittest.TestCase):
    def test_sums_and_dates(self) -> None:
        camp = {"Camp.txt": CAMP}
        for question, answer in (("What do 3 nights cost?", "120 rupees."), ("How much do we pay altogether?", "You pay 120 rupees and 35 rupees."), ("When are we back?", "You are back in time."),
                                 ("Is that enough for 9 people?", "Yes."), ("What does firewood cost?", "It costs 70 rupees.")):
            self.assertTrue(is_worth_it(question, answer, camp), question)
        for question, answer in (("When does the gate close?", "At 21:30."), ("What does a tent cost?", "120 rupees a night."), ("Who is paid?", "The guard is paid 90 rupees."), ("Is there a guard?", "Yes.")):
            self.assertFalse(is_worth_it(question, answer, camp), question)
        rooms = {"Rooms.txt": "A single room costs 5,200 rupees a month. The deposit is two months' rent. The office opens at 9:10. Sign up ten days before the course."}
        for question, before in (("How much deposit do I pay for a room?", ""), ("What's the deposit for a single room?", ""), ("And for a year?", "What does a single room cost a month?"), ("By which date do I sign up for the course?", ""), ("We are a pair. What's that for both of us?", "")):
            self.assertTrue(is_worth_it(question, "It is 5,200 rupees.", rooms, before), question)
        self.assertFalse(is_worth_it("When does the office open?", "At 9:10.", rooms))
        self.assertFalse(is_worth_it("What do 3 nights cost?", "I do not know.", {"Dogs.txt": "Dogs are welcome."}))

    def test_what_the_campus_data_said(self) -> None:
        club, told = {"Club.txt": "The film club meets on Mondays at 19:10 in T18. Coming is free. Popcorn is 25 rupees."}, ["T18 is booked now: Roman roads until 14:12.", "Nothing is booked on Sat 9 Jan."]
        first = "The club meets in T18. It is not free now, it is booked until 14:12."
        self.assertEqual(taken_from(told, first, club), told[:1])
        self.assertFalse(is_worth_it("Which room is the film club in, and is it free now?", first, club, "", told))  # 14:12 is no number that it has reckoned
        self.assertEqual(taken_from(told, "The club meets in T18, and coming is free.", club), [])
        self.assertEqual(taken_from(["B20 has 30 seats."], "B20 is large enough.", club), ["B20 has 30 seats."])

    def test_a_sum_that_it_showed(self) -> None:
        workshop = {"Workshop.txt": "It costs 90 rupees each time, or 400 rupees for five times."}
        self.assertTrue(showed_its_sum("You save 50 rupees by paying 400 rupees for five workshops instead of 90 rupees each time.", "How much do I save with the card for five workshops?", workshop))
        self.assertFalse(showed_its_sum("You save 50 rupees.", "How much do I save with the card?", workshop))
        self.assertFalse(showed_its_sum("It costs 90 rupees, or 400 rupees for five times.", "What does it cost?", workshop))

    def test_the_same(self) -> None:
        self.assertTrue(says_the_same("You pay 950 rupees for the 3 nights.", "It is 950 rupees.", "What do three nights cost?"))
        self.assertFalse(says_the_same("You pay 810 rupees.", "It is 950 rupees."))
        self.assertFalse(says_the_same("Yes, 6 weeks.", "No, 6 weeks."))
        self.assertFalse(says_the_same("It lasts five Saturdays. The first is on 6 February, so it ends on 13 March.", "It ends on 6 March."))
        self.assertFalse(says_the_same("Die Reparatur dauert drei Arbeitstage ab Montag.", "Sie ist am Donnerstag fertig, nach drei Arbeitstagen."))
        self.assertFalse(says_the_same("Empieza el 6 de febrero y termina el 13 de marzo, 6 semanas.", "Termina el 13 de abril, 6 semanas."))

    def test_a_day_that_was_shown_step_by_step_stays(self) -> None:
        sources = {"Internship": "The internship takes ten weeks and begins on 10 May. Send your form no later than five weeks before it begins."}
        first = "You must send it no later than five weeks before the internship begins. Since it starts on 10 May, the deadline is 5 April."
        self.assertTrue(showed_its_day(first, "You must send it no later than 3 April.", sources))
        self.assertFalse(showed_its_day(first, "You must send it no later than 4 April.", sources))  # counted in another way
        self.assertFalse(showed_its_day("The deadline is 5 April.", "The deadline is 3 April.", sources))  # not shown
        self.assertFalse(showed_its_day("It begins on 10 May and takes 10 weeks, so it ends on 12 July.", "It ends on 19 July.", sources))
        self.assertFalse(showed_its_day("It begins on 10 May, and 5 weeks later is 14 June.", "It ends on 19 July.", sources))  # both can be

    def test_the_computer_of_the_institution_decides(self) -> None:
        with patch.object(campus_program, "_ask_model") as ask:
            for setting, first in ((True, False), (False, True), ("sums", False), ("sums", True)):
                campus_program.do({"model_url": "http://m/v1", "chat": "a", "thinking": setting}, {"kind": "chat", "content": {"think_first": True} if first else {}, "seconds": 5})
        self.assertEqual([call.args[1].get("reasoning_effort") for call in ask.call_args_list], [None, "none", "none", None])
        self.assertTrue(all("think_first" not in call.args[1] for call in ask.call_args_list))

    def test_the_setting(self) -> None:
        for setting, at_once, sums in (("", False, False), ("no", True, False), ("sums", True, True)):
            with patch.dict("os.environ", {"LOCAL_LLM_URL": "http://x/v1", "LOCAL_LLM_MODEL": "m", "LOCAL_LLM_THINKING": setting}):
                model = LocalModel.from_env()
            self.assertEqual((not model.thinking, model.thinks_for_sums), (at_once, sums), setting)


if __name__ == "__main__":
    unittest.main()
