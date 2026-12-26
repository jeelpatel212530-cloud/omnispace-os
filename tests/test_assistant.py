"""The assistant, by text and by voice: every test in TestAsked runs once for each."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from typing import Any, Dict
from zoneinfo import ZoneInfo

from backend.core import utc_now
from tests.campus_case import COLLEGE, CampusCase

IST = ZoneInfo("Asia/Kolkata")


class AssistantCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        self.add_room("LAB-1", "sci", 20, "wet_lab")
        self.add_room("LAB-12", "sci", 20)

    def ask(self, text: str, who: Dict[str, Any] | None = None, **more: Any) -> Dict[str, Any]:
        res = self.post("/api/v1/copilot/chat", who or self.teacher, prompt=text, **more)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def snapshot(self) -> tuple:
        return (
            {k: (v["space_id"], v["status"], v["start_time"], v["end_time"]) for k, v in self.store.schedules.items()},
            {k: (v["is_occupied"], v["state_source"]) for k, v in self.store.space_live_state.items()},
            sorted(self.store.work_orders),
        )

    def changes_nothing(self, text: str, who: Dict[str, Any] | None = None) -> str:
        before = self.snapshot()
        answer = self.ask(text, who)["response"]
        self.assertEqual(before, self.snapshot(), f"{text!r} changed something: {answer}")
        self.assertTrue(answer)
        return answer

    def says(self, text: str, *words: str, who: Dict[str, Any] | None = None) -> str:
        """The answer holds these words, and nothing was changed by asking."""
        answer = self.changes_nothing(text, who)
        for word in words:
            self.assertIn(word.lower(), answer.lower(), text)
        return answer

    def occupy(self, room: str) -> None:
        self.store.space_live_state[room].update(is_occupied=True, state_source="QR_PLAQUE", occupied_until=self.at(50).isoformat())

    def tomorrow(self, hour: int, minute: int = 0) -> datetime:
        day = utc_now().astimezone(IST) + timedelta(days=1)
        return day.replace(hour=hour, minute=minute, second=0, microsecond=0)

    def add_tomorrow(self, room: str, first: int, last: int, name: str = "Physics", **extra: Any) -> str:
        minutes = [(self.tomorrow(h) - utc_now()).total_seconds() / 60 for h in (first, last)]
        return self.add_class(room, *minutes, name, **extra)


class TestAsked(AssistantCase):
    # ---- 1. Only the room that is named, and only when it is an instruction ----
    def test_a_room_is_matched_as_a_whole(self) -> None:
        for text in ("report broken projector in A1011", "release A1011", "report broken projector in LAB-123"):
            with self.subTest(text):
                self.assertIn(text.split()[-1], self.changes_nothing(text))
        self.occupy("LAB-1")
        self.occupy("LAB-12")
        self.ask("release LAB-12")
        self.assertTrue(self.store.space_live_state["LAB-1"]["is_occupied"])
        self.assertFalse(self.store.space_live_state["LAB-12"]["is_occupied"])

    def test_a_room_can_be_written_or_said_in_different_ways(self) -> None:
        for text in ("release a 101", "release A-101", "please release room a101.", "release lab 12", "Release Room A101"):
            with self.subTest(text):
                code = "LAB-12" if "lab" in text else "A101"
                self.occupy(code)
                self.ask(text)
                self.assertFalse(self.store.space_live_state[code]["is_occupied"])

    def test_two_rooms_or_none_are_asked_about(self) -> None:
        for room in ("A103", "S102"):
            self.occupy(room)
        answer = self.changes_nothing("release A103 and S102")
        self.assertIn("A103", answer)
        self.assertIn("S102", answer)
        self.assertIn("which room", self.changes_nothing("release").lower())
        self.assertIn("which room", self.changes_nothing("report a broken projector").lower())
        self.changes_nothing("release A103 or North Hall")

    def test_questions_negations_remarks_and_conditions_change_nothing(self) -> None:
        self.occupy("S101")
        self.add_class("S101", -10, 50)
        for text in (
            "S101 projector is great", "the projector in S101 is great", "The projector in S101 works fine now",
            "the broken projector in S101 has been fixed", "S101 was released yesterday", "they released S101 already",
            "the projector in S101 was broken last week", "We release S101 every Friday",
            "is the projector in S101 broken?", "can you release S101?", "who released S101", "why is S101 booked", "release S101?",
            "do not release S101", "don't report the projector in S101", "never release S101", "please don't book S101 tomorrow 3 to 4 pm",
            "if nobody comes release S101", "release S101 if it is empty", "release S101 when the class ends", "unless Meera comes, release S101",
            "book S101 tomorrow 3 to 4 pm if it is free", "turn off the AC in S101 when everybody has left",
            "the exam results release is tomorrow", "I love S101", "S101",
        ):
            with self.subTest(text):
                self.changes_nothing(text, self.admin)

    def test_a_fault_report_opens_a_ticket_and_leaves_the_room_alone(self) -> None:
        self.occupy("S101")
        self.add_class("S101", -10, 50)
        for text in (
            "report broken projector in S101", "The projector in S101 is not working", "S101 AC is broken, please send someone",
            "report power failure in S101", "there is no light in S101", "the fan in S101 doesn't work and students are waiting",
            "S101: water is leaking from the ceiling", "please repair the door in S101", "can't switch on the projector in S101",
        ):
            with self.subTest(text):
                tickets = set(self.store.work_orders)
                answer = self.ask(text, self.student)["response"]
                new = set(self.store.work_orders) - tickets
                self.assertEqual(len(new), 1, answer)
                ticket = self.store.work_orders[new.pop()]
                self.assertEqual((ticket["space_id"], ticket["closes_room"], ticket["description"]), ("S101", False, text))
                self.assertIn(ticket["ticket_id"], answer)
                self.assertTrue(self.store.space_live_state["S101"]["is_occupied"])
                self.assertEqual(self.room("S101")["live_state"], "OCCUPIED")

    def test_a_dangerous_fault_is_urgent(self) -> None:
        answer = self.ask("there is smoke coming from the socket in A102", self.student)["response"]
        self.assertIn("emergency", answer.lower())
        self.assertEqual([w["priority"] for w in self.store.work_orders.values()], ["HIGH"])

    def test_switching_the_ac_off_is_about_energy(self) -> None:
        self.occupy("S101")
        for text in ("turn off the AC in S101", "switch the lights off in S101", "please turn the AC off in S101"):
            with self.subTest(text):
                before = self.snapshot()
                answer = self.ask(text, self.manager)["response"]
                self.assertEqual(before, self.snapshot(), answer)
                self.assertIn("nothing was switched", answer.lower())

    def test_release_and_check_in_are_for_now(self) -> None:
        self.occupy("A101")
        for text in ("release A101 tomorrow", "release A101 at 11 pm tomorrow", "check in to A102 tomorrow at 9 am"):
            with self.subTest(text):
                self.assertIn("now", self.changes_nothing(text).lower())

    # ---- The missing part can follow in the next message ----
    def test_the_next_message_completes_the_question(self) -> None:
        self.occupy("A101")
        self.changes_nothing("release")
        self.ask("A101")
        self.assertFalse(self.store.space_live_state["A101"]["is_occupied"])
        self.changes_nothing("report a broken projector")
        self.assertIn("WO-", self.ask("in A102")["response"])

    def test_somebody_else_does_not_complete_it(self) -> None:
        self.occupy("A101")
        self.changes_nothing("release", self.teacher)
        self.changes_nothing("A101", self.admin)

    def test_never_mind_and_a_new_question_end_it(self) -> None:
        self.occupy("A101")
        for between in ("never mind", "where is A102", "which rooms are free now"):
            with self.subTest(between):
                self.changes_nothing("release")
                self.changes_nothing(between)
                self.changes_nothing("A101")


class TestSpoken(TestAsked):
    def ask(self, text: str, who: Dict[str, Any] | None = None, **more: Any) -> Dict[str, Any]:
        res = self.post(f"/api/v1/voice/{COLLEGE}/command", who or self.teacher, transcript=text, **more)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()


if __name__ == "__main__":
    unittest.main()
