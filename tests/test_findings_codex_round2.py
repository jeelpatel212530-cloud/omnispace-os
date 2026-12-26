"""What Codex found on 26 December 2026 about imports and bookings (codex_findings_round2.md), and what lies next to it."""

from __future__ import annotations

import base64

from backend import deps
from backend.core import campus_timezone, parse_iso
from tests.campus_case import COLLEGE
from tests.test_sources import SourcesCase

WEB = {"kind": "WEB", "url": "https://data.example.org/t.csv"}


def a_file(text: str, name: str = "t") -> dict:
    return {"kind": "FILE", "file_name": f"{name}.csv", "file_base64": base64.b64encode(text.encode()).decode()}


class RoundTwoCase(SourcesCase):
    def active(self, course: str = "") -> list:
        found = [ev for ev in self.store.schedules.values() if ev["tenant_id"] == COLLEGE and ev["status"] == "ACTIVE"]
        return sorted((ev for ev in found if course in ("", ev["course_or_dept_code"])), key=lambda ev: ev["start_time"])

    def read_by_itself(self) -> dict:
        """The scheduled job, as if the time of this source had come."""
        self.store.data_sources[self.source()["source_id"]]["next_read_at"] = self.at(-1).isoformat()
        deps._run_sources_job()
        return self.source()

    def book_exam(self, over: dict) -> dict:
        """An exam at the time and in the room of this class, which has to leave."""
        res = self.post("/api/v1/scheduler/book", self.admin, course_code="EXAM", priority_weight=100, min_capacity=20,
                        preferred_space_id=over["space_id"], start_time=over["start_time"], end_time=over["end_time"])
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["preempted_and_relocated"][0]

    def in_room(self, room: str, start: str) -> list:
        return sorted(ev["title"] for ev in self.active() if ev["space_id"] == room and parse_iso(ev["start_time"]) == parse_iso(start))


class TestAClassThatHadToLeaveForAnExam(RoundTwoCase):
    """1: reading the same timetable again never brings it back into the exam's room."""

    def moved(self) -> tuple[dict, str]:
        """The first DBMS class (by its id) after an exam took its room, and the room it is in now."""
        ev = self.active("DBMS")[0]
        self.assertEqual(self.book_exam(ev)["moved_from"], "A101")
        now = self.store.schedules[ev["event_id"]]
        self.assertNotEqual(now["space_id"], "A101")
        return now, now["space_id"]

    def check_it_stayed(self, ev: dict, room: str) -> None:
        self.assertEqual(self.in_room("A101", ev["start_time"]), ["EXAM"])
        now = self.store.schedules[ev["event_id"]]
        self.assertEqual((now["status"], now["space_id"], len(self.active("DBMS"))), ("ACTIVE", room, 2))

    def test_a_connected_source(self) -> None:
        self.connect()
        ev, room = self.moved()
        self.assertEqual((self.read_by_itself()["last_result"]["classes_to_add"], self.source()["last_result"]["classes_to_cancel"]), (0, 0))
        self.check_it_stayed(ev, room)

    def test_a_file_that_is_imported_again(self) -> None:
        text = "Subject,Room,Day,From,To\nDBMS,A101,Mon,9:00,10:00\n"
        self.send("connect", given=a_file(text), plan=self.plan())
        ev, room = self.moved()
        self.send("connect", given=a_file(text), plan=self.plan())
        self.check_it_stayed(ev, room)

    def test_a_class_moved_before_this_was_remembered(self) -> None:
        self.connect()
        ev, room = self.moved()
        self.store.schedules[ev["event_id"]].pop("planned_space_id", None)
        self.read_by_itself()
        self.check_it_stayed(ev, room)

    def test_moved_twice(self) -> None:
        self.connect()
        ev, _ = self.moved()
        self.book_exam(self.store.schedules[ev["event_id"]])
        room = self.store.schedules[ev["event_id"]]["space_id"]
        self.read_by_itself()
        self.check_it_stayed(ev, room)

    def test_the_timetable_takes_the_new_room_over(self) -> None:
        self.connect()
        ev, room = self.moved()
        self.rows[0][1] = room
        self.read_by_itself()
        self.assertEqual({e["space_id"] for e in self.active("DBMS")}, {room})
        self.assertEqual(len(self.active("DBMS")), 2)
        self.assertEqual(self.store.schedules[ev["event_id"]]["status"], "ACTIVE")  # the same class, not a new one
        self.rows[0][1] = "A101"  # and from now on that is its room
        self.assertEqual(self.read_by_itself()["last_result"]["classes_to_cancel"], 2)

    def test_the_timetable_gives_it_another_room(self) -> None:
        self.connect()
        ev, room = self.moved()
        self.rows[0][1] = "S102"
        self.assertNotEqual(room, "S102")
        self.read_by_itself()
        self.assertEqual([e["space_id"] for e in self.active("DBMS")], ["S102", "S102"])
        self.assertEqual(self.in_room("A101", ev["start_time"]), ["EXAM"])

    def test_moved_and_then_cancelled_by_a_person(self) -> None:
        self.connect()
        ev, _ = self.moved()
        res = self.call("DELETE", f"/api/v1/scheduler/events/{ev['event_id']}", self.admin, tenant_id=COLLEGE)
        self.assertEqual(res.status_code, 200, res.text)
        self.read_by_itself()
        self.assertEqual(len(self.active("DBMS")), 1)
        self.assertEqual(self.in_room("A101", ev["start_time"]), ["EXAM"])

    def test_a_calendar_file(self) -> None:
        when = self.at(3 * 1440).astimezone(campus_timezone()).replace(hour=9, minute=0, second=0, microsecond=0)

        def calendar(room: str, hour: int = 9) -> str:
            return "\r\n".join((
                "BEGIN:VCALENDAR", "VERSION:2.0", "BEGIN:VEVENT", "UID:dbms-1@college", f"DTSTART;TZID=Asia/Kolkata:{when:%Y%m%d}T{hour:02}0000",
                f"DTEND;TZID=Asia/Kolkata:{when:%Y%m%d}T{hour + 1:02}0000", "SUMMARY:DBMS", f"LOCATION:{room}", "END:VEVENT", "END:VCALENDAR", ""))

        def read(text: str) -> None:
            res = self.post("/api/v1/connectors/calendar/ics-import", self.admin, ics_text=text)
            self.assertEqual(res.status_code, 200, res.text)

        read(calendar("A101"))
        ev, room = self.moved()
        read(calendar("A101"))
        self.assertEqual(self.in_room("A101", ev["start_time"]), ["EXAM"])
        self.assertEqual([e["space_id"] for e in self.active("DBMS")], [room])
        read(calendar("A101", 14))  # another time: the exam is not there then, so it is back in its own room
        self.assertEqual([(e["space_id"], "relocated_from" in e) for e in self.active("DBMS")], [("A101", False)])
