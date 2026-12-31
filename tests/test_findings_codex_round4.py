"""What Codex found in Chrome on 31 December 2026, each as a test."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from backend import deps
from backend.core import parse_campus_time
from tests.campus_case import COLLEGE
from tests.test_allocation import AllocationCase, cls
from tests.test_branches import BranchCase

LONDON, NEW_YORK = {"timezone": "Europe/London"}, {"timezone": "America/New_York"}


class TestTimesThatDoNotExist(BranchCase):
    def test_an_hour_the_clocks_leave_out_is_not_moved_in_silence(self) -> None:
        for text, org, instead in (("2027-03-28T01:45", LONDON, "02:00"), ("2027-03-28T01:00", LONDON, "02:00"), ("2027-03-14T02:10", NEW_YORK, "03:00")):
            with self.subTest(text), self.assertRaisesRegex(ValueError, f"clocks go forward.*{instead}"):
                parse_campus_time(text, org)

    def test_every_other_time_is_read_as_before(self) -> None:
        for text, org, utc in (
            ("2027-03-28T00:59", LONDON, (3, 28, 0, 59)), ("2027-03-28T02:00", LONDON, (3, 28, 1, 0)), ("2027-10-31T01:30", LONDON, (10, 31, 0, 30)),
            ("2027-03-28T01:45", {"timezone": "Asia/Kolkata"}, (3, 27, 20, 15)), ("2027-03-28T01:45+00:00", LONDON, (3, 28, 1, 45)), ("2027-11-07T01:30", NEW_YORK, (11, 7, 5, 30)),
        ):
            with self.subTest(text):
                self.assertEqual(parse_campus_time(text, org), datetime(2027, *utc, tzinfo=timezone.utc))

    def test_the_booking_form_says_so(self) -> None:
        body = {"tenant_id": self.london, "role": "", "space_id": self.room_there, "course_code": "NIGHT", "min_capacity": 10, "start_time": "2027-03-28T01:45", "end_time": "2027-03-28T01:55"}
        for method, path, given in (("POST", "/api/v1/scheduler/book", {"body": body}), ("GET", "/api/v1/scheduler/free-rooms", {k: body[k] for k in ("tenant_id", "start_time", "end_time")})):
            res = self.call(method, path, self.head_there, **given)
            self.assertEqual(res.status_code, 400, res.text)
            self.assertIn("clocks go forward", res.json()["detail"])


class TestPeopleInTwoClassesAtOnce(AllocationCase):
    """Codex: the plan put a teacher, and a student who is in two groups, into two rooms at the same time without a word."""

    def setUp(self) -> None:
        super().setUp()
        for name in ("attendance_settings", "student_groups"):
            self.addCleanup(getattr(self.store, name).clear)
        for who, name in (("meera@north.example", "Meera Iyer"), ("arjun@north.example", "Arjun Pillai")):
            deps.governance_engine.record_member(COLLEGE, who, name, "INSTRUCTOR")
        self.lists("PUT", "/settings", {"students": True, "staff": True})
        self.group("Red", "Red Lab", "meera@north.example", "1", "2", "22")
        self.group("Blue", "Blue Lab", "arjun@north.example", "22", "23")
        self.group("Mint", "Mint Lab", "meera@north.example", "43", "44")

    def lists(self, method: str, path: str, body: dict) -> dict:
        res = self.call(method, f"/api/v1/attendance/{COLLEGE}{path}", self.admin, body)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def group(self, name: str, course: str, teacher: str, *rolls: str) -> None:
        made = self.lists("POST", "/groups", {"name": name, "courses": [{"course": course, "teacher": teacher}]})
        for roll in rolls:
            self.lists("POST", f"/groups/{made['group_id']}/student", {"roll": f"U0{roll}", "name": f"Student {roll}"})

    def notes(self, *classes: dict) -> str:
        return " ".join(self.solved(*classes)["result"]["notes"])

    def test_a_teacher(self) -> None:
        said = self.notes(cls("Red Lab", groups=["Red"]), cls("Mint Lab", groups=["Mint"]))
        self.assertIn("Meera Iyer has Mint Lab and Red Lab", said)
        self.assertNotIn("student", said)

    def test_a_student_in_two_groups_without_a_name_or_a_number_of_theirs(self) -> None:
        said = self.notes(cls("Red Lab", groups=["Red"]), cls("Blue Lab", groups=["Blue"]))
        self.assertIn("1 student of both Blue Lab and Red Lab", said)
        self.assertNotRegex(said, "U022|Student 22|Meera|Arjun")

    def test_against_what_is_in_the_timetable_already(self) -> None:
        first = self.solved(cls("Red Lab", groups=["Red"]))
        waiting = self.do(first, "ask-approval")
        self.do(waiting, "approve", self.admin)
        said = self.notes(cls("Mint Lab", groups=["Mint"]), cls("Blue Lab", groups=["Blue"]))
        self.assertIn("Meera Iyer has Red Lab at the time of Mint Lab", said)
        self.assertIn("1 student of Blue Lab has Red Lab then", said)

    def test_nothing_is_said_without_a_reason(self) -> None:
        self.assertEqual(self.notes(cls("Red Lab", groups=["Red"]), cls("Mint Lab", groups=["Mint"], start="10:00", end="11:00"), cls("Blue Lab", groups=["Blue"], start="10:00", end="11:00")), "")
        self.lists("PUT", "/settings", {"students": False, "staff": False})  # the lists are not to be used then
        self.assertEqual(self.notes(cls("Red Lab", groups=["Red"]), cls("Mint Lab", groups=["Mint"])), "")


if __name__ == "__main__":
    unittest.main()
