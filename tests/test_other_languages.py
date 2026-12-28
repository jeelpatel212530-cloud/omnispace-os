"""Questions about rooms in Hindi, Gujarati and in both written with Latin letters, and questions that go on from the one before. Without any language model."""

import unittest

from backend.other_languages import in_english
from tests.campus_case import CampusCase


class TestReading(unittest.TestCase):
    def test_the_same_question_in_many_ways(self) -> None:
        for said, meant in (
            ("kal 3 baje kaunsa room khali hai 40 logon ke liye?", "which rooms are free tomorrow at 3 pm for 40 people?"),
            ("कल 3 बजे 40 लोगों के लिए कौन सा कमरा खाली है?", "which rooms are free tomorrow at 3 pm for 40 people?"),
            ("કાલે ૩ વાગ્યે ૪૦ લોકો માટે કયો રૂમ ખાલી છે?", "which rooms are free tomorrow at 3 pm for 40 people?"),
            ("aaj subah 9 se 11 baje tak kaun se kamre khali hain", "which rooms are free today from 9 am to 11 am?"),
            ("abhi koi room khaali hai kya", "which rooms are free now?"),
            ("A101 kab khali hoga?", "when is A101 free?"),
            ("A101 ક્યારે ખાલી છે?", "when is A101 free?"),
            ("क्या A101 कल शाम 5 बजे खाली है?", "is A101 free tomorrow at 5 pm?"),
            ("LH-204 kahan hai", "where is LH-204?"),
            ("A101 ક્યાં છે?", "where is A101?"),
            ("A101 kaise jaun", "directions to A101"),
            ("aaj A101 mein kaun si class hai", "what is on in A101 today?"),
            ("આજે A101 માં કયો ક્લાસ છે?", "what is on in A101 today?"),
            ("somvar ko chhutti hai kya", "is monday a holiday?"),
            ("A101 ka projector kharab hai", "report a broken projector in A101"),
            ("A101 में पंखा खराब है", "report a broken fan in A101"),
            ("A101 kal 3 se 4 baje book karo", "book A101 tomorrow from 3 pm to 4 pm"),
        ):
            self.assertEqual(in_english(said), meant, said)

    def test_what_it_does_not_understand_it_leaves_alone(self) -> None:
        for said in ("", "Which rooms are free?", "kal ka mausam kaisa hai", "aap kaise ho", "What is a kab?", "Report the free karma room", "मुझे मदद चाहिए", "kal kaun sa room khali tha"):
            self.assertIsNone(in_english(said), said)


class TestTheAssistant(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        self.post("/api/v1/copilot/chat", self.student, prompt="hello")

    def ask(self, text: str, who: dict | None = None) -> dict:
        res = self.post("/api/v1/copilot/chat", who or self.student, prompt=text)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_a_hindi_question_gets_the_same_answer_as_an_english_one(self) -> None:
        self.assertEqual(self.ask("S102 kahan hai?")["response"], self.ask("Where is S102?")["response"])
        self.assertIn("S102", self.ask("कल 3 बजे 100 लोगों के लिए कौन सा कमरा खाली है?")["response"])

    def test_nothing_is_changed_by_a_translation_alone(self) -> None:
        before = len(self.store.schedules)
        said = self.ask("A101 kal 3 se 4 baje book karo", self.teacher)
        self.assertEqual((said["changed"], len(self.store.schedules)), (False, before))
        self.assertEqual(said["suggestion"], "book A101 tomorrow from 3 pm to 4 pm")
        self.assertIn("I understood", said["response"])

    def test_a_question_goes_on_from_the_one_before(self) -> None:
        self.ask("Which rooms are free tomorrow at 3 pm for 100 people?")
        on = self.ask("And the day after tomorrow?")["response"]
        self.assertIn("S102", on)
        self.assertNotIn("did not understand", on)
        self.ask("What is on in A101 tomorrow?")
        other = self.ask("What about A102?")["response"]
        self.assertEqual(other, self.ask("What is on in A102 tomorrow?")["response"])

    def test_another_person_does_not_go_on_from_it(self) -> None:
        self.ask("Which rooms are free tomorrow at 3 pm for 100 people?")
        self.assertIn("did not understand", self.ask("And the day after tomorrow?", self.teacher)["response"])

    def test_a_change_is_never_repeated_by_going_on(self) -> None:
        self.ask("Book A101 tomorrow 3 to 4 pm for Physics", self.teacher)
        before = len(self.store.schedules)
        self.assertFalse(self.ask("And A102?", self.teacher)["changed"])
        self.assertEqual(len(self.store.schedules), before)


if __name__ == "__main__":
    unittest.main()
