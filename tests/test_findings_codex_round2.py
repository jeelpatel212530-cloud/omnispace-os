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


class TestTheQuestionBeforeMuchIsCancelled(RoundTwoCase):
    """2: "yes" applies exactly what was shown. 5: also for the campus program. 7: also for an empty timetable."""

    def setUp(self) -> None:
        super().setUp()
        self.connect()  # DBMS twice, OS four times
        self.path = f"{self.source()['source_id']}/read"

    def look(self, **body) -> dict:
        return self.send(self.path, **body)

    def test_what_was_shown_is_applied_also_when_the_source_has_changed_since(self) -> None:
        self.rows = self.rows[:1]
        shown = self.look()
        self.assertEqual((shown["source"]["state"], shown["result"]["classes_to_cancel"], len(self.active())), ("WAITING_FOR_YOU", 4, 6))
        self.assertIn("OS in A102 (4 times)", shown["source"]["problem"])
        self.rows = [["AI", "A103", "Mon", "11:00", "12:00", ""]]
        done = self.look(anyway=True, change=shown["source"]["waiting"]["id"])
        self.assertEqual((done["source"]["state"], done["result"]["classes_to_cancel"], self.coming()), ("OK", 4, [("DBMS", "A101")]))
        self.assertIsNone(done["source"]["waiting"])
        # The newer timetable gets its own question.
        self.assertEqual((self.read_by_itself()["state"], self.coming()), ("WAITING_FOR_YOU", [("DBMS", "A101")]))

    def test_yes_to_something_older_than_what_waits_now_is_asked_again(self) -> None:
        self.rows = self.rows[:1]
        first = self.look()["source"]["waiting"]["id"]
        self.rows = [["AI", "A103", "Mon", "11:00", "12:00", ""]]
        self.look()  # a second admin looks at it
        again = self.look(anyway=True, change=first)
        self.assertEqual((again["source"]["state"], again["result"]["classes_to_cancel"], len(self.active())), ("WAITING_FOR_YOU", 6, 6))
        self.assertNotEqual(again["source"]["waiting"]["id"], first)

    def test_yes_when_nothing_waits_any_more_does_not_skip_the_question(self) -> None:
        self.rows = self.rows[:1]
        self.assertEqual((self.look(anyway=True)["source"]["state"], len(self.active())), ("WAITING_FOR_YOU", 6))

    def test_what_waits_is_not_shown_in_the_list_and_holds_nothing_personal(self) -> None:
        self.rows = [["AI for asha@college.example", "A103", "Mon", "11:00", "12:00", ""]]
        waiting = self.look()["source"]["waiting"]
        self.assertEqual(set(waiting), {"id", "since"})
        self.assertEqual(set(self.source()["waiting"]), {"id", "since"})
        from backend.sources import unpacked

        saved = self.store.data_sources[self.source()["source_id"]]["waiting"]
        self.assertNotIn("asha", str(unpacked(saved["lines"])))

    def test_the_people_are_told_once_about_the_same_thing(self) -> None:
        self.rows = self.rows[:1]
        for _ in range(3):
            self.look()
        self.assertEqual([e["event_type"] for e in self.store.event_feed if e["tenant_id"] == COLLEGE].count("DATA_SOURCE_NEEDS_YOU"), 1)

    def test_small_timetables_ask_too(self) -> None:
        """3: more than one in three is much, whatever the size. Exactly one in three is not."""
        self.rows = self.rows[1:]  # DBMS is gone: two of six
        self.assertEqual((self.read_by_itself()["state"], len(self.active())), ("OK", 4))
        self.rows = [["OS", "A102", "Tue", "14:00", "15:00", ""]]  # two of four
        self.assertEqual((self.read_by_itself()["state"], len(self.active())), ("WAITING_FOR_YOU", 4))

    def test_a_source_that_is_right_again_no_longer_waits(self) -> None:
        rows, self.rows = self.rows, self.rows[:1]
        self.look()
        self.rows = rows
        now = self.look()["source"]
        self.assertEqual((now["state"], now["waiting"], len(self.active())), ("OK", None, 6))

    def test_an_empty_timetable(self) -> None:
        self.rows = []
        shown = self.look()
        self.assertEqual((shown["source"]["state"], shown["result"]["classes_to_cancel"], len(self.active())), ("WAITING_FOR_YOU", 6, 6))
        self.assertIn("is empty now", shown["source"]["problem"])
        done = self.look(anyway=True, change=shown["source"]["waiting"]["id"])
        self.assertEqual((done["source"]["state"], done["result"]["applied"], done["result"]["classes_to_cancel"], self.active()), ("OK", True, 6, []))

    def test_an_empty_timetable_never_touches_what_people_booked(self) -> None:
        booked = self.post("/api/v1/scheduler/book", self.admin, title="Meeting", course_code="", min_capacity=5, priority_weight=50, preferred_space_id="A103",
                           start_time=self.at(3000).isoformat(), end_time=self.at(3060).isoformat()).json()["booked_event"]["event_id"]
        self.rows = []
        self.look(anyway=True, change=self.look()["source"]["waiting"]["id"])
        self.assertEqual([ev["event_id"] for ev in self.active()], [booked])


class TestTheQuestionForTheCampusProgram(RoundTwoCase):
    def setUp(self) -> None:
        super().setUp()
        self.made = self.send("connect", name="ERP", given={"kind": "CAMPUS_PROGRAM"}, plan=self.plan(table="", columns={}))["source"]
        self.key = {"X-Connector-Key": self.call("POST", f"/api/v1/connectors/{COLLEGE}/keys", self.admin, {"label": "ERP"}).json()["key"]}
        self.assertEqual(self.deliver("Mon/Tue/Wed")["state"], "OK")

    def deliver(self, days: str = "") -> dict:
        row = {"line": 1, "course_code": "DBMS", "room_code": "A101", "day": days, "start_time": "09:00", "end_time": "10:00"}
        res = self.call("POST", f"/api/v1/connectors/{COLLEGE}/source-lines", self.key, {"source_id": self.made["source_id"], "lines": [row] if days else []})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_look_and_say_yes(self) -> None:
        self.assertEqual((self.deliver("Mon")["state"], len(self.active())), ("WAITING_FOR_YOU", 6))
        shown = self.send(f"{self.made['source_id']}/read")
        self.assertEqual((shown["source"]["state"], shown["result"]["classes_to_cancel"], shown["result"]["applied"]), ("WAITING_FOR_YOU", 4, False))
        self.deliver("Mon")  # the program goes on sending the same thing; that is no reason to ask again
        done = self.send(f"{self.made['source_id']}/read", anyway=True, change=shown["source"]["waiting"]["id"])
        self.assertEqual((done["source"]["state"], len(self.active())), ("OK", 2))
        self.assertEqual((self.deliver("Mon")["state"], len(self.active())), ("OK", 2))

    def test_an_empty_delivery(self) -> None:
        self.assertEqual((self.deliver()["state"], len(self.active())), ("WAITING_FOR_YOU", 6))
        self.send(f"{self.made['source_id']}/read", anyway=True)
        self.assertEqual((self.source()["state"], self.active()), ("OK", []))

    def test_nothing_to_look_at(self) -> None:
        self.assertIn("sends this data itself", self.send(f"{self.made['source_id']}/read", status=400)["detail"])
