"""What Codex found on 26 December 2026 about imports and bookings (codex_findings_round2.md), and what lies next to it."""

from __future__ import annotations

import base64
import os
from datetime import timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from backend import deps
from backend.aws_probe import HttpResponse
from backend.core import campus_timezone, parse_iso
from tests.campus_case import COLLEGE
from tests.test_own_cloud_backups import CloudCase
from tests.test_saving import loaded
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

    def test_a_new_time_that_runs_into_the_exam_is_told(self) -> None:
        self.connect()
        ev, _ = self.moved()
        self.rows[0][3:5] = ["9:30", "10:30"]
        now = self.read_by_itself()
        self.assertEqual(now["state"], "OK")
        self.assertIn("A101, EXAM and DBMS, first ", now["problem"])
        self.assertIn("DATA_SOURCE_NEEDS_YOU", [e["event_type"] for e in self.store.event_feed if e["tenant_id"] == COLLEGE])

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
        self.key = {"X-Connector-Key": self.call("POST", f"/api/v1/connectors/{COLLEGE}/keys", self.admin, {"label": "ERP", "purpose": "lists"}).json()["key"]}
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


class TestTheListOfRooms(RoundTwoCase):
    """4: a list of rooms is never saved by half. 9: building, floor and kind of room are taken over, and only what the list says."""

    COLUMNS = {"code": "Room", "building": "Block", "floor": "Floor", "capacity": "Seats", "type": "Type"}

    def rooms(self, *lines: str, columns: str = "code building floor capacity type", send: str = "connect") -> dict:
        names = {name: self.COLUMNS[name] for name in columns.split()}
        given = a_file("\n".join((",".join(names.values()), *lines)), "rooms")
        done = self.send(send, given=given, plan={"what": "ROOMS", "table": "rooms", "columns": names})
        return done["result"] if send == "connect" else done

    def room_now(self, code: str = "A101") -> tuple:
        sp = next(s for s in self.store.spaces.values() if s["code"] == code and s["tenant_id"] == COLLEGE)
        return self.store.buildings[sp["building_id"]]["name"], self.store.floors[sp["floor_id"]]["level"], sp["capacity"], sp["type"]

    def test_everything_the_list_says_is_taken_over(self) -> None:
        line = "A101,West Wing,2,60,Lecture Hall"
        before = self.rooms(line, send="preview")
        self.assertEqual((before["rooms_to_change"], before["buildings_to_add"], self.room_now()), (1, 1, ("Arts Block", 1, 60, "classroom")))
        self.assertEqual(self.rooms(line)["rooms_to_change"], 1)
        self.assertEqual(self.room_now(), ("West Wing", 2, 60, "lecture_hall"))
        again = self.rooms(line)
        self.assertEqual((again["rooms_to_change"], again["already_there"], again["buildings_to_add"]), (0, 1, 0))

    def test_each_column_alone(self) -> None:
        self.rooms("A101,2", columns="code floor")
        self.assertEqual(self.room_now(), ("Arts Block", 2, 60, "classroom"))
        self.rooms("A101,Science Block", columns="code building")  # it does not say which floor, so it is the same one there
        self.assertEqual(self.room_now(), ("Science Block", 2, 60, "classroom"))
        self.rooms("A101,Computer lab", columns="code type")
        self.assertEqual(self.room_now(), ("Science Block", 2, 60, "computer_lab"))
        self.rooms("A101,75", columns="code capacity")
        self.assertEqual(self.room_now(), ("Science Block", 2, 75, "computer_lab"))

    def test_an_empty_or_unclear_field_changes_nothing(self) -> None:
        self.rooms("A101,Arts Block,3,60,Seminar room")
        seen = self.rooms("A101,,,,")
        self.assertEqual((seen["rooms_to_change"], seen["anomalies_flagged"]), (0, []))
        seen = self.rooms("A101,Arts Block,upstairs,60,Smart Room")
        self.assertEqual((seen["rooms_to_change"], self.room_now()), (0, ("Arts Block", 3, 60, "seminar_room")))
        self.assertIn("upstairs", seen["anomalies_flagged"][0]["detail"])

    def test_a_lab_that_is_just_called_lab_stays_the_lab_it_is(self) -> None:
        self.rooms("A101,Computer lab", columns="code type")
        self.rooms("A101,Lab", columns="code type")
        self.assertEqual(self.room_now()[3], "computer_lab")
        self.rooms("A101,Chemistry lab", columns="code type")
        self.assertEqual((self.room_now()[3], self.store.spaces["A101"]["bms_exclusion_zone"]), ("wet_lab", True))
        self.rooms("A102,Lab", columns="code type")
        self.rooms("NEW,Arts Block,1,20,Lab")
        self.assertEqual((self.room_now("A102")[3], self.room_now("NEW")[3]), ("wet_lab", "wet_lab"))  # not known which: the careful choice

    def test_a_protected_room_does_not_lose_its_protection_by_an_import(self) -> None:
        self.rooms("A101,Chemistry lab", columns="code type")
        seen = self.rooms("A101,Class room", columns="code type")
        self.assertEqual((seen["rooms_to_change"], self.room_now()[3]), (0, "wet_lab"))
        self.assertIn("change it by hand", seen["anomalies_flagged"][0]["detail"])
        self.rooms("A101,Operation Theatre 2", columns="code type")
        self.assertEqual(self.room_now()[3], "operating_theatre")  # and not a lecture hall

    def test_a_class_stays_in_its_room_when_the_room_changes(self) -> None:
        self.connect()
        self.rooms("A101,West Wing,2,60,Lecture Hall")
        self.assertEqual({e["space_id"] for e in self.active("DBMS")}, {"A101"})

    def test_impossible_numbers_are_left_out_and_named_before_and_after(self) -> None:
        lines = ("A101,Arts Block,1,80,", "NEW1,Arts Block,1,0,", "NEW2,Arts Block,900,40,", "A102,Arts Block,1,9999999,", "NEW3,Nowhere,1,0,", "NEW4,Arts Block,1,40,")
        for send in ("preview", "connect"):
            seen = self.rooms(*lines, send=send)
            self.assertEqual((seen["rooms_to_add"], seen["rooms_to_change"], seen["buildings_to_add"]), (1, 1, 0), send)
            self.assertEqual([a["detail"].split(":")[0] for a in seen["anomalies_flagged"] if a["left_out"]], ["NEW1", "NEW2", "A102", "NEW3"])
        self.assertEqual((self.room_now()[2], self.room_now("A102")[2], self.room_now("NEW4")[2]), (80, 60, 40))
        self.assertNotIn("Nowhere", [b["name"] for b in self.store.buildings.values()])

    def connect_rooms(self) -> None:
        self.rows = [["A101", "Arts Block", 60, "", "", ""]]
        plan = {"what": "ROOMS", "table": "t", "columns": {"code": "Subject", "building": "Room", "capacity": "Day"}}
        self.send("connect", name="Campus rooms", given=WEB, plan=plan)
        self.db.save_store(self.store)

    def test_when_it_breaks_in_the_middle_nothing_is_saved(self) -> None:
        self.connect_rooms()
        self.rows = [["A101", "Arts Block", 80, "", "", ""], ["NEW", "New Block", 40, "", "", ""]]
        with patch.object(deps.spatial_ai_engine, "add_architectural_unit", side_effect=ValueError("Something is wrong with NEW.")):
            now = self.read_by_itself()
        self.assertEqual((now["state"], now["problem"], now["failures"]), ("FAILED", "Something is wrong with NEW.", 1))
        saved = loaded(self.db)
        self.assertEqual((saved.spaces["A101"]["capacity"], "New Block" in [b["name"] for b in saved.buildings.values()]), (60, False))
        now = self.read_by_itself()  # and the next time it works
        self.assertEqual((now["state"], self.room_now()[2], self.room_now("NEW")[0]), ("OK", 80, "New Block"))

    def test_one_wrong_line_does_not_stop_the_others(self) -> None:
        self.connect_rooms()
        self.rows = [["A101", "Arts Block", 80, "", "", ""], ["NEW", "Arts Block", 0, "", "", ""]]
        now = self.read_by_itself()
        self.assertEqual((now["state"], now["last_result"]["left_out"], loaded(self.db).spaces["A101"]["capacity"]), ("OK", 1, 80))

    def test_the_campus_program_says_the_same(self) -> None:
        from backend import source_reader

        table = source_reader.Table("rooms", list(self.COLUMNS.values()), [["A101", "Science Block", "upstairs", 60, "Lab"], ["A102", "", "", "", ""]])
        made = self.send("connect", name="ERP", given={"kind": "CAMPUS_PROGRAM"}, plan={"what": "ROOMS"})["source"]
        key = {"X-Connector-Key": self.call("POST", f"/api/v1/connectors/{COLLEGE}/keys", self.admin, {"label": "ERP", "purpose": "lists"}).json()["key"]}
        res = self.call("POST", f"/api/v1/connectors/{COLLEGE}/source-lines", key, {
            "source_id": made["source_id"], "lines": source_reader.room_lines(table, self.COLUMNS)})
        self.assertEqual((res.status_code, res.json()["left_out"]), (200, []), res.text)
        self.assertEqual((self.room_now(), self.room_now("A102")), (("Science Block", 1, 60, "wet_lab"), ("Arts Block", 1, 60, "classroom")))


class TestFollowingTheSource(RoundTwoCase):
    """6: the last date can disappear. 8: preview and import agree. 10: a corrected number of people is taken over."""

    def dates(self, *days: int) -> list:
        today = self.at(0).astimezone(campus_timezone()).date()  # after midnight in India it is still yesterday in UTC
        return [[f"Class{n}", "A101", (today + timedelta(days=n)).isoformat(), "09:00", "10:00", ""] for n in days]

    def connect_dates(self, *days: int) -> None:
        self.rows = self.dates(*days)
        columns = {k: v for k, v in self.plan()["columns"].items() if k != "day"} | {"date": "Day"}
        self.send("connect", name="Calendar", given=WEB, plan=self.plan(columns=columns, first_day=None, last_day=None))
        self.assertEqual(self.titles(), sorted(f"Class{n}" for n in days))

    def titles(self) -> list:
        return sorted(ev["title"] for ev in self.active())

    def test_the_last_date_is_gone(self) -> None:
        self.connect_dates(1, 2, 3, 4, 5, 6)
        self.rows.pop()
        self.assertEqual((self.read_by_itself()["state"], self.titles()), ("OK", ["Class1", "Class2", "Class3", "Class4", "Class5"]))

    def test_the_first_date_is_gone(self) -> None:
        self.connect_dates(2, 3, 4, 5)
        self.rows = self.rows[1:]
        self.assertEqual((self.read_by_itself()["state"], self.titles()), ("OK", ["Class3", "Class4", "Class5"]))

    def test_a_list_that_begins_tomorrow_says_nothing_about_today(self) -> None:
        now = self.at(0).astimezone(campus_timezone())
        if now.hour >= 23:  # no class can come today any more, so this campus lies elsewhere, where the day still has hours left
            elsewhere = next(z for z in ("Asia/Tokyo", "America/New_York", "Europe/London") if self.at(0).astimezone(ZoneInfo(z)).hour < 22)
            moved = patch.dict(os.environ, {"CAMPUS_TIMEZONE": elsewhere})
            moved.start()
            self.addCleanup(moved.stop)
            now = self.at(0).astimezone(campus_timezone())
        self.connect_dates(1, 2, 3)
        columns = {k: v for k, v in self.plan()["columns"].items() if k != "day"} | {"date": "Day"}
        today = ["Today", "A102", now.date().isoformat(), "23:00", "23:30", ""]
        self.store.data_sources.clear()
        self.rows = [today, *self.dates(1, 2, 3)]
        self.send("connect", name="Calendar", given=WEB, plan=self.plan(columns=columns, first_day=None, last_day=None))
        self.rows = self.rows[1:]
        self.assertEqual((self.read_by_itself()["state"], self.titles()), ("OK", ["Class1", "Class2", "Class3", "Today"]))

    def test_a_list_with_dates_that_is_empty(self) -> None:
        self.connect_dates(1, 2, 3)
        self.rows = []
        self.assertEqual((self.read_by_itself()["state"], len(self.titles())), ("WAITING_FOR_YOU", 3))
        self.send(f"{self.source()['source_id']}/read", anyway=True)
        self.assertEqual((self.source()["state"], self.titles()), ("OK", []))

    def test_what_came_from_a_file_is_left_alone_and_the_preview_says_so(self) -> None:
        self.send("connect", given=a_file("Subject,Room,Day,From,To\nDBMS,A103,Mon,09:00,10:00\n"), plan=self.plan())
        before = self.send("preview", given=WEB, plan=self.plan())
        done = self.connect()["result"]
        said = [(r["classes_to_add"], r["already_there"], r["classes_to_cancel"]) for r in (before, done)]
        self.assertEqual((said, len(self.active())), ([(6, 0, 0)] * 2, 8))
        # The same file with a correction still replaces what the file said before.
        again = a_file("Subject,Room,Day,From,To\nDBMS,S101,Mon,09:00,10:00\n")
        before = self.send("preview", given=again, plan=self.plan())
        done = self.send("connect", given=again, plan=self.plan())["result"]
        self.assertEqual([(r["classes_to_add"], r["classes_to_cancel"]) for r in (before, done)], [(2, 2)] * 2)

    def count(self, people: str) -> dict:
        text = f"Subject,Room,Day,From,To,Count,Group\nMath,A101,Mon,09:00,10:00,{people},4A\nOS,A102,Mon,09:00,10:00,30,4B\n"
        columns = {**self.plan()["columns"], "expected_headcount": "Count", "group": "Group"}
        return self.send("connect", given=a_file(text), plan=self.plan(columns=columns))["result"]

    def test_a_corrected_number_of_people(self) -> None:
        self.assertEqual(self.count("20")["classes_to_change"], 0)
        res = self.call("DELETE", f"/api/v1/scheduler/events/{self.active('Math')[0]['event_id']}", self.admin, tenant_id=COLLEGE)
        self.assertEqual(res.status_code, 200)
        done = self.count("50")
        self.assertEqual((done["classes_to_add"], done["already_there"], done["classes_to_change"]), (0, 4, 1))
        self.assertEqual([ev["attendee_count"] for ev in self.active("Math")], [50])  # the cancelled one stays cancelled
        self.count("")  # it does not say how many: what is known stays
        self.assertEqual([ev["attendee_count"] for ev in self.active("Math")], [50])
        self.assertEqual(self.count("50")["classes_to_change"], 0)


class TestABackupThatCannotBeFound(CloudCase):
    """11: accepted is not the same as there."""

    def setUp(self) -> None:
        super().setUp()
        self.looked: list = []
        no_waiting = patch("backend.cloud_backup.time.sleep")
        no_waiting.start()
        self.addCleanup(no_waiting.stop)

    def answers(self, *answers) -> None:
        """Taking the file always works. Looking for it gives these answers, the last one again and again."""
        def cloud(method: str, url: str, headers: dict, body: bytes, timeout: float) -> HttpResponse:
            if method == "PUT":
                self.size = len(body)
                return HttpResponse(200, {}, b"")
            self.looked.append(url)
            answer = answers[min(len(self.looked), len(answers)) - 1]
            if isinstance(answer, Exception):
                raise answer
            return HttpResponse(answer, {"content-length": str(self.size)} if answer == 200 else {}, b"")

        change = patch.object(deps.cloud_backups, "transport", cloud)
        change.start()
        self.addCleanup(change.stop)

    def test_it_is_not_switched_on(self) -> None:
        for answer, words in ((404, "not there"), (500, "cannot be checked"), (OSError("gone"), "cannot be checked")):
            connection_id = self.connect()
            self.looked.clear()
            self.answers(answer)
            self.assertIn(words, self.switch(connection_id, status=400)["detail"])
            self.assertEqual((len(self.looked), "backups" in self.listed(connection_id)), (3, False))

    def test_a_storage_that_is_a_little_slow(self) -> None:
        connection_id = self.connect()
        self.answers(404, OSError("busy"), 200)
        self.assertTrue(self.switch(connection_id)["on"])

    def test_a_key_that_may_only_write_is_a_good_key(self) -> None:
        connection_id = self.connect()
        self.answers(403)
        self.assertTrue(self.switch(connection_id)["on"])
        self.assertEqual(len(self.looked), 1)

    def test_the_daily_one_says_so_too(self) -> None:
        connection_id = self.connect()
        self.switch(connection_id)
        last = self.listed(connection_id)["backups"]["last_name"]
        self.answers(404)
        self.store.storage_connections[COLLEGE][-1]["backups"]["next_at"] = self.at(-1).isoformat()
        deps._run_cloud_backups_job()
        shown = self.listed(connection_id)["backups"]
        self.assertIn("not there", shown["problem"])
        self.assertEqual(shown["last_name"], last)  # the last one that is really there


class TestNamesOfPeopleInAListOfRooms(RoundTwoCase):
    """Found while preparing live test part 3: "Caretaker name" was taken for the name of the room."""

    PEOPLE = ("Caretaker name", "Caretaker", "Room In-charge", "Name of incharge", "HOD", "HOD name", "Lab assistant", "Warden name", "Security guard", "Peon name",
              "Supervisor", "Coordinator name", "Principal", "Dean", "Invigilator name", "Technician", "Room owner", "Managed by", "Allotted to", "Booked by", "Head of department")
    THINGS = ("Room name", "Name", "Hall name", "Name of the room", "Building name", "Department name", "Course name", "Subject name", "Headcount", "Overhead projector", "Attendance", "Class", "Type", "Charge")

    def test_which_columns_are_about_people(self) -> None:
        from backend.source_reader import about_people

        self.assertEqual([c for c in self.PEOPLE if not about_people(c)], [])
        self.assertEqual([c for c in self.THINGS if about_people(c)], [])

    def test_only_a_name_of_the_room_is_guessed_as_its_name(self) -> None:
        from backend.source_reader import guess

        self.assertEqual(guess(["Room No", "Hall Name"], "ROOMS").get("name"), "Hall Name")
        self.assertEqual([guess(["Room No", c], "ROOMS").get("name") for c in ("Dept name", "Zone name", *self.PEOPLE)], [None] * (2 + len(self.PEOPLE)))

    def test_the_caretaker_stays_out(self) -> None:
        given = a_file("Room No,Block,Seats,Caretaker name\nZ101,Arts Block,50,Mr. Patil\n", "rooms")
        seen = self.send("look", what="ROOMS", given=given)["tables"][0]
        self.assertEqual([c["name"] for c in seen["columns"] if c["personal"]], ["Caretaker name"])
        plan = {"what": "ROOMS", "table": "rooms", "columns": seen["suggested"]}
        self.send("connect", given=given, plan=plan)
        self.assertNotIn("Patil", str(self.store.spaces))
        plan["columns"]["name"] = "Caretaker name"
        self.assertIn("personal", self.send("connect", status=400, given=given, plan=plan)["detail"])
