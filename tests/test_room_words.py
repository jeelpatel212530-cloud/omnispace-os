"""What the rules say about rooms, in other languages and without a language model."""

from __future__ import annotations

import re

from backend.room_words import _SAID, room_in_words
from tests.test_knowledge import ModelCase

ASKS = {"hi": "कौन सा कमरा खाली है?", "gu": "કયો રૂમ ખાલી છે?", "mr": "कोणती खोली रिकामी आहे?", "ta": "எந்த அறை காலியாக உள்ளது?", "bn": "কোন ঘর খালি আছে?", "es": "¿Qué aula está libre?", "fr": "Quelle salle est libre ?", "de": "Welcher Raum ist frei?",
        "hinglish": "kaunsa room khaali hai bhai?"}


class TestRoomWords(ModelCase):
    def setUp(self) -> None:
        super().setUp()
        self.answers = []

    def test_every_sentence_of_the_rules_in_every_language(self) -> None:
        self.add_class("S101", self.days_from_now(1), self.days_from_now(1) + 60, "Chemistry")
        for question, kind in (("Which rooms are free tomorrow from 11:00 to 12:00?", "list"), ("Which rooms are free for 50 people now?", "list now"), ("Which room has the most seats?", "largest"), ("Which room has the fewest seats?", "smallest"),
                               ("Is S102 free tomorrow from 11:00 to 12:00?", "free"), ("Is S102 free now?", "free now"), ("How many seats does S102 have?", "facts")):
            said = self.ask(question)["response"]
            for language, ask in ASKS.items():
                theirs = room_in_words(said, ask)
                self.assertTrue(theirs, (kind, language, said))
                self.assertNotIn("{", theirs)
                for code in set(re.findall(r"\bS10\d\b", said)) if kind not in ("largest", "smallest") else ():
                    self.assertIn(code, theirs)

    def test_what_is_taken_and_until_when(self) -> None:
        for said, right in (("No, H32 is taken Thu 31 Dec, 11:00 to 12:00: Economics in H32, Thu 31 Dec, 10:00 to 12:00.", "Nein, H32 ist am 31.12. von 11:00 bis 12:00 Uhr belegt: Economics."), ("R14 is in use now: Geometry until 14:40.", "R14 ist jetzt belegt: Geometry, bis 14:40 Uhr."),
                            ("Yes, H31 is free now until 16:00, then Law.", "Ja, H31 ist jetzt frei, bis 16:00 Uhr."),
                            ("5 rooms are free Thu 31 Dec, 09:00 to 10:00: R20 (24 seats), H32 (90 seats, free until Thu 31 Dec, 10:00) and 2 more. Any size, because you did not say for how many people.", "Diese Räume sind am 31.12. von 09:00 bis 10:00 Uhr frei: R20 (24 Plätze), H32 (90 Plätze) und 2 weitere.")):
            self.assertEqual(room_in_words(said, ASKS["de"]), right)
        for said in ("H32 is closed now, for repairs or by the staff.", "H32 is free now. The yoga class is on Monday.", "I have not changed anything."):
            self.assertEqual(room_in_words(said, ASKS["de"]), "")
        self.assertEqual(room_in_words("R14 is in use now: Geometry until 14:40.", "Is R14 free?"), "")
        self.assertEqual({frozenset(w) for w in _SAID.values()}, {frozenset(_SAID["de"])})

    def test_nobody_waits_for_a_model(self) -> None:
        self.answers = ["Is S102 free tomorrow from 11:00 to 12:00?"]  # only the translation of the question
        said = self.ask("Ist S102 morgen von 11 bis 12 Uhr frei?", self.teacher)
        self.assertRegex(said["response"], r"^Ja, S102 ist am \d+\.\d+\. von 11:00 bis 12:00 Uhr frei\.$")
        self.assertRegex(said["suggestion"], r"^Book S102 on \d+ \w+ from 11:00 to 12:00$")
