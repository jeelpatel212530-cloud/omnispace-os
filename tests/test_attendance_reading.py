"""What a teacher says about attendance, understood without any AI service."""

import unittest

from backend.attendance_reading import Pupils, hear, more


class TestSentences(unittest.TestCase):
    def test_taking_attendance(self) -> None:
        for text, rest, named in (
            ("All present except 12, 15 and 31", "P", {"A": ["12", "15", "31"]}),
            ("everyone is present", "P", {}),
            ("Mark all present but roll no 7 is late and 9 is absent", "P", {"L": ["7"], "A": ["9"]}),
            ("12 and 15 are absent", "P", {"A": ["12", "15"]}),
            ("roll numbers 3 to 6 absent", "P", {"A": ["3", "4", "5", "6"]}),
            ("absent: 21CS045, 21CS046", "P", {"A": ["21cs045", "21cs046"]}),
            ("Only 1, 2 and 3 are present", "A", {"P": ["1", "2", "3"]}),
            ("nobody is present", "A", {}),
            ("Asha Rao and Kabir are absent today", "P", {"A": ["asha rao", "kabir"]}),
            ("mark asha late", None, {"L": ["asha"]}),
            ("everybody came except Asha and 12", "P", {"A": ["asha", "12"]}),
            ("take attendance for DBMS, all present except 4", "P", {"A": ["4"]}),
            ("12 has leave", "P", {"E": ["12"]}),
            ("change 12 to present", None, {"P": ["12"]}),
            ("3, 5 and 9 absent, 12 late, rest present", "P", {"A": ["3", "5", "9"], "L": ["12"]}),
            ("all present except twelve, fifteen and thirty one", "P", {"A": ["12", "15", "31"]}),
            ("no one is absent", "P", {}),
            ("In the 10 am class everyone is present except 12", "P", {"A": ["12"]}),
            ("CSE 4A: all present except 4 and one hundred and five", "P", {"A": ["4", "105"]}),
            ("sab present hai except 5", "P", {"A": ["5"]}),
            ("except 2 all present", "P", {"A": ["2"]}),
            ("Except for 2 and Asha, everyone is present", "P", {"A": ["2", "asha"]}),
            ("other than 7 everybody is absent", "A", {"P": ["7"]}),
            ("2 aur 3 chhodkar sab present", "P", {"A": ["2", "3"]}),
            ("5 ko chhod kar sab present hai", "P", {"A": ["5"]}),
            ("Asha ke alawa sab aaye hain", "P", {"A": ["asha"]}),
            ("12 aur 15 nahi aaye", "P", {"A": ["12", "15"]}),
            ("koi absent nahi hai", "P", {}),
        ):
            with self.subTest(text):
                heard = hear(text, ["CSE 4A", "DBMS"])
                self.assertIsNotNone(heard)
                self.assertEqual((heard.kind, heard.rest, heard.named), ("TAKE", rest, named))

    def test_questions_and_others(self) -> None:
        for text, kind in (
            ("who is absent in DBMS?", "WHO"), ("who was missing today", "WHO"), ("how many are present now", "HOW_MANY"), ("what is my attendance?", "MINE"),
            ("show my attendance", "MINE"), ("take attendance", "START"), ("open attendance for DBMS", "START"), ("I am here, mark me present", "STAFF_IN"), ("clock in", "STAFF_IN"),
            ("clock out", "STAFF_OUT"), ("I am leaving for today", "STAFF_OUT"), ("is Asha absent?", "WHO"), ("don't mark 12 absent", "NOTHING"),
        ):
            with self.subTest(text):
                self.assertEqual(hear(text).kind, kind)

    def test_what_is_not_about_attendance(self) -> None:
        for text in ("Book A101 tomorrow 3 to 4 pm", "check in to A101", "the projector is absent in A101", "release A101", "which rooms are free now?", "present the campus overview", "is there a presentation room", "report a broken lamp in A101", "where is A101"):
            with self.subTest(text):
                self.assertIsNone(hear(text))

    def test_only_a_correction_or_everybody(self) -> None:
        for text, everybody in (("all present except 12", True), ("only 12 came", True), ("12 absent, the rest present", True), ("12 is absent", False), ("mark 12 late", False)):
            with self.subTest(text):
                self.assertEqual(hear(text).all_said, everybody)

    def test_more_after_a_draft(self) -> None:
        for text, named in (("and 3 is late", {"L": ["3"]}), ("also 15", {"A": ["15"]}), ("12 too", {"A": ["12"]}), ("Asha is present", {"P": ["asha"]}), ("7 and 8 came late", {"L": ["7", "8"]})):
            with self.subTest(text):
                self.assertEqual(more(text, last="A").named, named)


class TestPupils(unittest.TestCase):
    PUPILS = Pupils([{"roll": "21CS012", "name": "Asha Rao"}, {"roll": "21CS015", "name": "Kabir Das"}, {"roll": "21CS112", "name": "Asha Patel"}, {"roll": "21CS031", "name": "Meera Iyer"}])

    def test_numbers_and_names(self) -> None:
        for said, roll in (("21cs012", "21CS012"), ("15", "21CS015"), ("31", "21CS031"), ("012", "21CS012"), ("112", "21CS112"), ("kabir", "21CS015"), ("asha patel", "21CS112"), ("mira iyer", "21CS031"), ("12", "21CS012")):
            with self.subTest(said):
                self.assertEqual(self.PUPILS.find(said), (roll, ""))

    def test_what_is_not_clear(self) -> None:
        self.assertIn("Asha Rao (21CS012) or Asha Patel (21CS112)", self.PUPILS.find("asha")[1])
        self.assertIn("nobody", self.PUPILS.find("99")[1])
        self.assertIn("nobody", self.PUPILS.find("john")[1])
