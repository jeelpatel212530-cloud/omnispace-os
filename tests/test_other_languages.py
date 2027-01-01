"""Questions about rooms in Hindi, Gujarati and in both written with Latin letters, and questions that go on from the one before. Without any language model."""

import re
import unittest
from collections import Counter
from pathlib import Path

from backend.other_languages import a_booking, in_english, what_is_unclear
from tests.campus_case import CampusCase


class TestReading(unittest.TestCase):
    def test_no_name_is_given_twice_in_a_file(self) -> None:
        """The second one silently replaced the first, twice in one evening."""
        for file in Path("backend").glob("*.py"):
            text = file.read_text(encoding="utf-8")
            names = Counter(re.findall(r"^([A-Za-z_]\w*)(?:: [^=\n]+)? = ", text, re.M) + re.findall(r"^def (\w+)", text, re.M))
            self.assertEqual([n for n, count in names.items() if count > 1], [], file.name)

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
        for said in ("", "Which rooms are free?", "kal ka mausam kaisa hai", "aap kaise ho", "What is a kab?", "Report the free karma room", "मुझे मदद चाहिए"):
            self.assertIsNone(in_english(said), said)

    def test_every_word_about_the_time_counts(self) -> None:
        """Codex, 28 December: a question about yesterday showed the rooms of tomorrow."""
        for said, meant in (
            ("kal kaun sa room khali tha", "which rooms are free yesterday?"),
            ("ગઈકાલે કયા રૂમ ખાલી હતા?", "which rooms are free yesterday?"),
            ("કાલે કયા રૂમ ખાલી હતા?", "which rooms are free yesterday?"),
            ("gai kale kya room khali hata", "which rooms are free yesterday?"),
            ("कल 3 बजे कौन से कमरे खाली थे?", "which rooms are free yesterday at 3 pm?"),
            ("parso kaunse room khali the", "which rooms are free the day before yesterday?"),
            ("aaj raat 12 baje kaunsa room khali hai", "which rooms are free today at midnight?"),
            ("raat 12 baje kaunsa room khali hai", "which rooms are free at midnight?"),
            ("kal raat 10 se 12 baje kaunsa room khali hai", "which rooms are free tomorrow from 10 pm to midnight?"),
            ("kal dopahar 12 baje kaunsa room khali hai", "which rooms are free tomorrow at 12 pm?"),
            ("कल साढ़े तीन बजे कौन सा कमरा खाली है?", "which rooms are free tomorrow at 3:30 pm?"),
            ("kal sadhe 3 baje kaunsa room khali hai", "which rooms are free tomorrow at 3:30 pm?"),
            ("kal sava das baje kaunsa room khali hai", "which rooms are free tomorrow at 10:15 am?"),
            ("कल पौने चार बजे कौन सा कमरा खाली है?", "which rooms are free tomorrow at 3:45 pm?"),
            ("kal dedh baje kaunsa room khali hai", "which rooms are free tomorrow at 1:30 pm?"),
            ("કાલે સાડા ત્રણ વાગ્યે કયો રૂમ ખાલી છે?", "which rooms are free tomorrow at 3:30 pm?"),
            ("kale savare 9 vagye kayo room khali chhe", "which rooms are free tomorrow at 9 am?"),
            ("aavti kale savare nav vagye kayo room khali che", "which rooms are free tomorrow at 9 am?"),
            ("કાલે 9 વાગ્યાથી 11 વાગ્યા સુધી કયો રૂમ ખાલી છે?", "which rooms are free tomorrow from 9 am to 11 am?"),
            ("kal subah 11 se 1 baje kaunsa room khali hai", "which rooms are free tomorrow from 11 am to 1 pm?"),
            ("kal subah kaunsa room khali hai", "which rooms are free tomorrow morning?"),
            ("aaj shaam ko kaunsa room khali hai", "which rooms are free this evening?"),
            ("agle hafte kaunsa room khali hai", "which rooms are free next week?"),
            ("agle somvar 3 baje kaunsa room khali hai", "which rooms are free next monday at 3 pm?"),
            ("pichhle somvar 3 baje kaunsa room khali tha", "which rooms are free last monday at 3 pm?"),
            ("kal 3 baje 2 ghante ke liye kaunsa room khali hai", "which rooms are free tomorrow at 3 pm for 2 hours?"),
            ("30 december 3 baje kaunsa room khali hai", "which rooms are free on 30 december at 3 pm?"),
        ):
            self.assertEqual((in_english(said), what_is_unclear(said)), (meant, None), said)

    def test_what_is_not_clear_is_asked(self) -> None:
        for said in ("kal raat 2 baje kaunsa room khali hai", "aaj ya kal kaunsa room khali hai", "kal 3 bajkar 20 minute par kaunsa room khali hai", "kaunsa room khali tha",
                     "kal bajne ke baad 45 kaunsa room khali hai", "kal science block mein kaunsa room khali hai", "15 tarikh ko kaunsa room khali hai", "kal dhalti baje kaunsa room khali hai",
                     "kal subah aur shaam kaunsa room khali hai"):
            self.assertIsNone(in_english(said), said)
            self.assertTrue(what_is_unclear(said), said)
        for said in ("", "Which rooms are free?", "kal ka mausam kaisa hai", "मुझे मदद चाहिए", "I like kale at 9", "A101 ka projector kharab hai"):
            self.assertIsNone(what_is_unclear(said), said)


class TestAWishForARoom(unittest.TestCase):
    def test_in_every_language(self) -> None:
        for said, meant in (
            ("Ich hätte gern W21 morgen von 13 bis 15 Uhr", "Book W21 tomorrow from 13:00 to 15:00"), ("Könnte ich S3 am Montag von 9:30 bis 11 Uhr haben? Wir sind 12 Personen.", "Book S3 on Monday from 09:30 to 11:00 for 12 people"),
            ("Bitte B2 morgen 14-16 Uhr", "Book B2 tomorrow from 14:00 to 16:00"), ("Ich möchte 3-17 morgen von 9 bis 10 Uhr buchen", "Book 3-17 tomorrow from 09:00 to 10:00"),
            ("Quisiera el aula S14 mañana de 16 a 17 para 25 alumnos", "Book S14 tomorrow from 16:00 to 17:00 for 25 people"), ("Necesitamos S310 pasado mañana de 10 a 12, somos 180.", "Book S310 the day after tomorrow from 10:00 to 12:00 for 180 people"),
            ("Quiero S3 mañana por la tarde de 4 a 5", "Book S3 tomorrow from 16:00 to 17:00"), ("J'aurais besoin de S3 demain de 10h à 11h", "Book S3 tomorrow from 10:00 to 11:00"),
            ("Je voudrais S3 demain de 14 h30 à 16 h", "Book S3 tomorrow from 14:30 to 16:00"), ("कल S3 दोपहर 2 से 4 बजे तक 15 लोगों के लिए चाहिए", "Book S3 tomorrow from 14:00 to 16:00 for 15 people"),
            ("mujhe kal W21 chahiye 11 se 12 baje", "Book W21 tomorrow from 11:00 to 12:00"), ("S3 કાલે સવારે 10 વાગ્યાથી 12 વાગ્યા સુધી જોઈએ છે", "Book S3 tomorrow from 10:00 to 12:00"),
            ("मला उद्या दुपारी २ ते ३ वाजता S14 पाहिजे", "Book S14 tomorrow from 14:00 to 15:00"), ("நாளை பிற்பகல் 2 மணி முதல் 4 மணி வரை S3 அறை வேண்டும்", "Book S3 tomorrow from 14:00 to 16:00"),
            ("S3 আগামীকাল ১০টা থেকে ১১টা পর্যন্ত লাগবে", "Book S3 tomorrow from 10:00 to 11:00"),
        ):
            with self.subTest(said):
                self.assertEqual(a_booking(said), meant)

    def test_what_is_no_wish_or_not_clear(self) -> None:
        for said in ("Ist S3 morgen von 10 bis 11 Uhr frei?", "kya S3 kal 10 se 11 baje khali hai?", "S3 kal 10 se 11 nahi chahiye", "Bitte die Buchung von S3 morgen von 10 bis 11 Uhr stornieren",
                     "Wer hat S3 morgen von 10 bis 11 Uhr gebucht?", "Ich brauche S3 oder S10 morgen von 10 bis 11 Uhr", "Ich brauche S3 am 5. Januar von 10 bis 11 Uhr",
                     "Je voudrais S3 demain de 10h à 11h et de 14h à 15h", "Ich brauche S3 morgen", "Bitte S3 von 10 bis 11 Uhr", "Please book S3 tomorrow from 10 to 11"):
            with self.subTest(said):
                self.assertIsNone(a_booking(said))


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

    def test_the_day_that_was_meant(self) -> None:
        self.assertEqual(self.ask("કાલે કયા રૂમ ખાલી હતા?", self.teacher)["response"], self.ask("Which rooms were free yesterday?", self.manager)["response"])
        said = self.ask("kal raat 2 baje kaunsa room khali hai", self.admin)
        self.assertIn("day and the time", said["response"])
        self.assertNotIn("A101 (", said["response"])

    def test_after_an_answer_about_a_whole_day_too(self) -> None:
        self.ask("Which rooms are free tomorrow?")
        self.assertIn("15:30 to 16:30", self.ask("कल साढ़े तीन बजे कौन सा कमरा खाली है?")["response"])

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
        self.assertNotIn("do not know that", on)
        self.ask("What is on in A101 tomorrow?")
        other = self.ask("What about A102?")["response"]
        self.assertEqual(other, self.ask("What is on in A102 tomorrow?")["response"])

    def test_the_third_question_keeps_the_day_of_the_second(self) -> None:
        """Gemini, 28 December: "What about at 3 pm?" went back to today."""
        self.ask("Which rooms are free tomorrow at 10?")
        full = self.ask("Which rooms are free on friday at 10?", self.manager)["response"]
        self.assertEqual(self.ask("And on Friday?")["response"], full)  # the hour stays
        third = self.ask("What about at 3 pm?")["response"]
        self.assertEqual(third, self.ask("Which rooms are free on friday at 3 pm?", self.manager)["response"])
        self.assertEqual(self.ask("And tomorrow from 11 to 12?")["response"], self.ask("Which rooms are free tomorrow from 11 to 12?", self.manager)["response"])
        self.assertEqual(self.ask("And now?")["response"], self.ask("Which rooms are free now?", self.manager)["response"])
        self.assertEqual(self.ask("And tomorrow?")["response"], self.ask("Which rooms are free tomorrow?", self.manager)["response"])

    def test_another_person_does_not_go_on_from_it(self) -> None:
        self.ask("Which rooms are free tomorrow at 3 pm for 100 people?")
        self.assertIn("do not know that", self.ask("And the day after tomorrow?", self.teacher)["response"])

    def test_hindi_with_an_ending_of_marathi_is_hindi(self) -> None:
        from backend.other_languages import language_of
        for text, language in (("क्या मैं बिना पर्ची के दवा ले सकता हूँ?", "hi"), ("बच्चे कब तैर सकते हैं?", "hi"), ("शेतावर किमान किती तास काम करावे लागते?", "mr"), ("परीक्षेची फी किती आहे?", "mr"), ("उद्या कोणती खोली मोकळी आहे?", "mr")):
            self.assertEqual(language_of(text), language, text)

    def test_what_stands_in_a_room_is_not_mixed_up(self) -> None:
        from backend.campus_words import meant
        for text, language, word in (("உடைந்த நாற்காலி S3 இல் உள்ளது", "ta", "chair"), ("Le tableau de S10 est abîmé", "fr", "board"), ("S10 में पंखा नहीं चलता", "hi", "fan"), ("S4 मधला फळा तुटला आहे", "mr", "board")):
            self.assertIn(f"= {word}", meant(text, language))

    def test_a_change_is_never_repeated_by_going_on(self) -> None:
        self.ask("Book A101 tomorrow 3 to 4 pm for Physics", self.teacher)
        before = len(self.store.schedules)
        self.assertFalse(self.ask("And A102?", self.teacher)["changed"])
        self.assertEqual(len(self.store.schedules), before)


if __name__ == "__main__":
    unittest.main()
