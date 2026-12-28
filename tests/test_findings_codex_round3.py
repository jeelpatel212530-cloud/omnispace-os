"""What Codex found on 27 December 2026 (codex_findings_round3.md), and what lies next to it."""

from __future__ import annotations

from datetime import datetime, time, timedelta

from backend import deps
from backend.core import campus_timezone, parse_iso, utc_now
from backend.live_release import never_freed
from tests.campus_case import COLLEGE
from tests.test_attendance import AttendanceCase
from tests.test_findings_codex_round2 import RoundTwoCase, a_file
from tests.test_live_release import TEACHER, ReleaseCase
from tests.test_same_room_numbers import RoomsCase

COLLEAGUE = "colleague@example.com"


class RoomCase(ReleaseCase):
    def wifi(self, *readings: dict, at: float | None = None, status: int = 200) -> dict:
        self.store.organizations[COLLEGE]["wifi_polling_enabled"] = True
        key = self.call("POST", f"/api/v1/connectors/{COLLEGE}/keys", self.admin, {"label": "Wi-Fi"}).json()["key"]
        body = {"readings": list(readings), **({} if at is None else {"timestamp": self.at(at).isoformat()})}
        res = self.call("POST", "/api/v1/connectors/wifi-snmp/ingest", {"X-Connector-Key": key}, body, tenant_id=COLLEGE)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def seen_long_ago(self, room: str = "A101") -> None:
        """The Wi-Fi in this room has seen people, but not today."""
        self.wifi({"space_id": room, "client_count": 12})
        with deps.persistence.change(self.store, COLLEGE):
            live = self.store.space_live_state[room]
            for name in ("last_telemetry_at", "occupied_until", "people_seen_at"):
                live[name] = self.at(-600).isoformat()
            live["seen_by"] = {who: self.at(-600).isoformat() for who in live.get("seen_by", {})}


class TestTheTablet(RoomCase):
    """1: a press belongs to the class that was on when somebody pressed."""

    def press(self, action: str, minutes: float, sent: float | None = None) -> dict:
        sent_at = None if sent is None else self.at(sent).isoformat()
        return deps.kiosk_engine.execute_kiosk_action(
            COLLEGE, "A101", action, f"tap-{action}-{minutes}", client_timestamp=self.at(minutes).isoformat(), sent_at=sent_at)["result"]["outcome"]

    def test_a_tablet_with_a_wrong_clock(self) -> None:
        for clock, late, counts in ((-20, 0, True), (30, 0, True), (30, 8, False)):
            with self.subTest(clock=clock, late=late):
                maths = self.add_class("A101", -5, 58, "Maths")
                self.assertEqual(not self.press("EARLY_RELEASE", clock - late, sent=clock).get("skipped"), counts)
                self.store.schedules.pop(maths)

    def test_a_late_press_does_not_end_the_next_class(self) -> None:
        for late in (-1.5, -8):
            with self.subTest(late=late):
                self.add_class("A101", -60, -1, "History")
                maths = self.add_class("A101", -1, 58, "Maths")
                self.assertTrue(self.press("EARLY_RELEASE", late).get("skipped"))
                self.assertEqual(self.status(maths), "ACTIVE")
                self.store.schedules.pop(maths)

    def test_neither_does_it_check_in_a_class_that_began_later(self) -> None:
        self.add_class("A101", -90, -30, "History")
        maths = self.add_class("A101", -30, 30, "Maths")
        self.assertTrue(self.press("QR_CHECK_IN", -50).get("skipped"))
        self.assertTrue(self.press("CLASS_IS_HERE", -31).get("skipped"))
        self.assertIsNone(self.store.schedules[maths].get("checked_in_at"))

    def test_a_late_check_in_is_for_the_class_of_that_time_not_for_a_coming_one(self) -> None:
        coming = self.add_class("A101", 7, 60, "Maths")
        self.press("QR_CHECK_IN", -40)
        self.assertIsNone(self.store.schedules[coming].get("checked_in_at"))
        self.assertLessEqual(parse_iso(self.store.space_live_state["A101"]["occupied_until"]), self.at(7))
        self.store.schedules.pop(coming)
        self.store.space_live_state["A101"].update(last_telemetry_at=None, is_occupied=False)
        on, coming = self.add_class("A101", -28, 12, "Physics"), self.add_class("A101", 12, 60, "Maths")
        self.press("QR_CHECK_IN", -27)
        self.assertEqual([bool(self.store.schedules[e].get("checked_in_at")) for e in (on, coming)], [True, False])

    def test_who_comes_a_little_early_and_a_press_in_time_count(self) -> None:
        self.add_class("A101", -60, -1, "History")
        maths = self.add_class("A101", -1, 58, "Maths")
        self.assertFalse(self.press("QR_CHECK_IN", -1.5).get("skipped"))  # pressed at the door while History was still on
        self.assertTrue(self.store.schedules[maths].get("checked_in_at"))
        self.assertFalse(self.press("EARLY_RELEASE", -0.5).get("skipped"))
        self.assertEqual(self.status(maths), "RELEASED_EARLY")


class TestSensors(RoomCase):
    """2, 3, 4: an empty room has to be seen, by a sensor that sees people, and about this class."""

    def outcome(self, event: str) -> str:
        self.job()
        return self.status(event)

    def test_an_empty_reading_that_arrives_late(self) -> None:
        self.seen_long_ago()
        event = self.add_class("A101", -18, 40)
        self.wifi({"space_id": "A101", "client_count": 0}, at=-25)
        self.assertEqual(self.outcome(event), "ACTIVE")
        self.wifi({"space_id": "A101", "client_count": 0}, at=-1)
        self.assertEqual(self.outcome(event), "RELEASED_GHOST")

    def test_an_older_reading_does_not_replace_a_newer_one(self) -> None:
        self.wifi({"space_id": "A101", "client_count": 20}, at=-1)
        self.wifi({"space_id": "A101", "client_count": 0}, at=-10)
        self.assertEqual(self.room("A101")["live_state"], "OCCUPIED")

    def test_the_time_of_a_reading(self) -> None:
        self.wifi({"space_id": "A101", "client_count": 20}, at=60, status=400)
        self.store.organizations[COLLEGE]["wifi_polling_enabled"] = True
        local = utc_now().astimezone(campus_timezone(self.store.organizations[COLLEGE])).replace(tzinfo=None)
        deps.wifi_snmp_collector.ingest_ap_readings(COLLEGE, {"readings": [{"space_id": "A101", "client_count": 9}], "timestamp": local.isoformat()}, pre_authorized=True)
        self.assertEqual(self.room("A101")["anon_device_count"], 9)

    def test_no_count_is_not_zero(self) -> None:
        self.seen_long_ago()
        event = self.add_class("A101", -18, 40)
        done = self.wifi({"space_id": "A101", "ap_id": "ap-1"})
        self.assertEqual((done["rooms_updated"], self.outcome(event)), (0, "ACTIVE"))

    def test_a_hall_is_empty_only_if_all_its_access_points_say_so(self) -> None:
        for ap in ("ap-1", "ap-2"):
            self.assertEqual(self.post("/api/v1/connectors/wifi-snmp/mappings", self.manager, ap_id=ap, space_id="A101").status_code, 200)
        self.seen_long_ago()
        event = self.add_class("A101", -18, 40)
        self.wifi({"ap_id": "ap-1", "client_count": 0})
        self.wifi({"ap_id": "ap-1", "client_count": 0}, {"ap_id": "ap-2"})
        self.assertEqual(self.outcome(event), "ACTIVE")
        self.wifi({"ap_id": "ap-1", "client_count": 0}, {"ap_id": "ap-2", "client_count": 0})
        self.assertEqual(self.outcome(event), "RELEASED_GHOST")

    def test_another_sensor_does_not_vouch_for_this_one(self) -> None:
        self.seen_long_ago()  # by Wi-Fi
        event = self.add_class("A101", -18, 40)
        self.sensor("A101", new=True)
        self.assertEqual(self.outcome(event), "ACTIVE")

    def test_a_sensor_that_missed_a_class_does_not_free_the_next_one(self) -> None:
        self.seen_long_ago()
        self.add_class("A101", -58, 2, "Chemistry")
        self.qr(self.teacher, "A101", "CHECK_IN")
        self.wifi({"space_id": "A101", "client_count": 0})  # it says nobody, and the class is there
        self.later(20)
        event = self.add_class("A101", -18, 40)
        self.wifi({"space_id": "A101", "client_count": 0})
        self.assertEqual(self.outcome(event), "ACTIVE")

    def test_a_break_does_not_make_a_sensor_unreliable(self) -> None:
        self.add_class("A101", -58, 2, "Chemistry")
        self.qr(self.teacher, "A101", "CHECK_IN")
        self.sensor("A101", 30, new=True)
        self.sensor("A101", new=True)
        self.later(20)
        event = self.add_class("A101", -18, 40)
        self.sensor("A101", new=True)
        self.assertEqual(self.outcome(event), "RELEASED_GHOST")

    def test_a_sensor_that_is_silent_since_then_says_nothing(self) -> None:
        self.seen_long_ago()
        event = self.add_class("A101", -40, 40)
        self.wifi({"space_id": "A101", "client_count": 0}, at=-34)
        self.assertEqual(self.outcome(event), "ACTIVE")


class TestWhoseHabit(RoomCase):
    """5, 6, 7: what belongs together, and what is an exam."""

    def test_other_bookings_of_the_same_person_are_no_habit(self) -> None:
        self.used_to_come("A102", "Doubt session", created_by=TEACHER)
        event = self.add_class("A101", -20, 40, "Staff meeting", created_by=TEACHER)
        self.job()
        self.later(6)
        self.job()
        self.assertEqual(self.status(event), "ACTIVE")

    def test_groups_that_share_a_lecture_also_share_the_next_hour(self) -> None:
        both = [self.add_class("A101", start, end, cohort_id=group) for start, end in ((-20, 5), (12, 65)) for group in ("a", "b")]
        self.qr(self.teacher, "A101", "CHECK_IN")
        self.assertEqual([bool(self.store.schedules[e].get("checked_in_at")) for e in both], [True] * 4)

    def test_the_same_groups_in_another_order_are_the_same_class(self) -> None:
        self.add_class("A101", -20, 10, cohort_id="CSE 4A, CSE 4B", sync_source="CSV_ETL")
        second = self.add_class("A101", 15, 75, cohort_id="cse 4b, CSE 4A", sync_source="CSV_ETL")
        other = self.add_class("A101", 85, 120, cohort_id="CSE 4A", sync_source="CSV_ETL")
        self.qr(self.teacher, "A101", "CLASS_IS_HERE")
        self.assertEqual([bool(self.store.schedules[e].get("checked_in_at")) for e in (second, other)], [True, False])

    def test_exams_by_any_name(self) -> None:
        for name in ("Quizzes", "Vivas", "Unit tests", "Midterms", "Mid-sems", "Class test 2", "Finals", "Board meetings", "Mid-1", "MID II Physics", "Assessment 2", "End semester theory", "Re-examination"):
            self.assertTrue(never_freed({"title": name}), name)
        for name in ("Testing of materials", "Software testing", "Midwifery", "Final year project", "Digital quality", "Latest trends", "Vivarium"):
            self.assertFalse(never_freed({"title": name}), name)


class TestTheWayBack(RoomCase):
    """8, 9: closed for repair, or somebody is in it."""

    def freed(self) -> str:
        self.used_to_come(created_by=TEACHER)
        event = self.add_class("A101", -11, 50, created_by=TEACHER)
        self.job()
        self.later(6)
        self.job()
        self.assertEqual(self.status(event), "RELEASED_GHOST")
        return event

    def test_a_room_that_is_closed_for_repair_is_not_given_back(self) -> None:
        event = self.freed()
        self.post("/api/v1/work-orders", self.manager, space_id="A101", description="Water on the floor", priority="HIGH")
        self.refused(self.qr(self.teacher, "A101", "CLASS_IS_HERE"), 409, "A101", "closed for repair", "Free now")
        door = deps.qr_plaque_renderer.build_checkin_url(COLLEGE, "A101", "http://x")[0]
        self.refused(self.post("/api/v1/connectors/qr-scan", self.teacher, qr_payload=door, action="CLASS_IS_HERE"), 409, "closed for repair")
        self.assertEqual(self.status(event), "RELEASED_GHOST")

    def test_nobody_is_thrown_out_also_at_the_door(self) -> None:
        event = self.freed()
        colleague = self.login("INSTRUCTOR", COLLEGE, COLLEAGUE)
        self.assertEqual(self.qr(colleague, "A101", "CLAIM_ADHOC").status_code, 200)
        door = deps.qr_plaque_renderer.build_checkin_url(COLLEGE, "A101", "http://x")[0]
        self.refused(self.post("/api/v1/connectors/qr-scan", self.teacher, qr_payload=door, action="CLASS_IS_HERE"), 409, "somebody else is using it", "Free now")
        with self.assertRaisesRegex(Exception, "somebody else is using it"):
            deps.kiosk_engine.execute_kiosk_action(COLLEGE, "A101", "CLASS_IS_HERE", "tap-1")
        self.assertEqual((self.status(event), self.store.space_live_state["A101"]["used_by"]), ("RELEASED_GHOST", COLLEAGUE))

    def test_a_class_that_moved_gets_its_time_in_the_new_room(self) -> None:
        self.sensor("A103")
        event = self.add_class("A101", -20, 40)
        exam = self.post("/api/v1/scheduler/book", self.admin, course_code="EXAM", priority_weight=100, min_capacity=20, preferred_space_id="A101",
                         start_time=self.at(0).isoformat(), end_time=self.at(40).isoformat())
        self.assertEqual(exam.status_code, 200, exam.text)
        room = self.store.schedules[event]["space_id"]
        self.assertNotEqual(room, "A101")
        self.sensor(room)
        self.job()
        self.assertEqual(self.status(event), "ACTIVE")
        self.later(16)
        with deps.persistence.change(self.store, COLLEGE):
            ev = self.store.schedules[event]
            if ev.get("moved_at"):
                ev["moved_at"] = (parse_iso(ev["moved_at"]) - timedelta(minutes=16)).isoformat()
        self.sensor(room)
        self.job()
        self.assertEqual(self.status(event), "RELEASED_GHOST")


class TestAttendance(AttendanceCase):
    """16, 17, 18: a cancelled class never counts, the same reading twice is one, and a room holds everybody in it."""

    def percent(self, group: str, who: dict | None = None) -> dict:
        report = self.ok("GET", f"/groups/{group}/report")
        return {**{s["roll"][-1]: s["percent"] for s in report["students"]}, "classes": sum(c["classes"] for c in report["courses"])}

    def off(self, event: str) -> None:
        res = self.call("DELETE", f"/api/v1/scheduler/events/{event}", self.admin, tenant_id=COLLEGE)
        self.assertEqual(res.status_code, 200, res.text)

    def test_a_class_that_is_cancelled_after_attendance_was_taken(self) -> None:
        group = self.ready()
        self.take(self.lesson(-200, -140), _1="P", _2="P", _3="P", _4="A")
        event = self.lesson()
        self.take(event, _1="A", _2="P", _3="P", _4="P")
        self.assertEqual(self.percent(group), {"1": 50, "2": 100, "3": 100, "4": 50, "classes": 2})
        self.off(event)
        self.assertEqual(self.percent(group), {"1": 100, "2": 100, "3": 100, "4": 0, "classes": 1})
        mine = self.ok("GET", "/mine", self.student)
        self.assertEqual(([c["percent"] for c in mine["courses"]], len(mine["classes"])), ([100], 1))
        day = {"first": self.at(-60 * 24).date().isoformat(), "last": self.at(60 * 24).date().isoformat()}
        register = self.call("GET", f"/api/v1/attendance/{COLLEGE}/groups/{group}/register.csv", self.admin, **day).text
        self.assertEqual(register.splitlines()[1].count(","), 2, register)
        # The regular round writes it down, once
        for _ in range(2):
            deps._run_attendance_job()
            self.assertEqual(self.percent(group), {"1": 100, "2": 100, "3": 100, "4": 0, "classes": 1})
            self.assertEqual([t["classes"] for t in self.store.attendance_totals.values()], [1])
        # and a class that takes place after all counts again
        with deps.persistence.change(self.store, COLLEGE):
            self.store.schedules[event].update(status="ACTIVE", cancelled_in_app=False)
        self.assertEqual(self.percent(group), {"1": 50, "2": 100, "3": 100, "4": 50, "classes": 2})
        self.take(event, _1="P", _2="P", _3="P", _4="P")
        self.assertEqual(self.percent(group), {"1": 100, "2": 100, "3": 100, "4": 50, "classes": 2})
        deps._run_attendance_job()
        self.assertEqual(self.percent(group), {"1": 100, "2": 100, "3": 100, "4": 50, "classes": 2})

    def test_the_machines_list_of_a_cancelled_class_does_not_count_either(self) -> None:
        group = self.ready(by_itself=True)
        event = self.lesson(-100, 5)
        self.came({"person": "21CS001", "at": self.at(-99).isoformat()})
        self.off(event)
        self.assertEqual(self.percent(group)["classes"], 0)

    def came(self, *events) -> dict:
        key = self.call("POST", f"/api/v1/connectors/{COLLEGE}/keys", self.admin, {"label": "Machine", "purpose": "attendance"}).json()["key"]
        res = self.call("POST", f"/api/v1/connectors/{COLLEGE}/attendance", {"X-Connector-Key": key}, {"events": list(events)})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_the_same_reading_again_is_not_the_next_class(self) -> None:
        self.ready()
        first, second = self.lesson(-50, 5), self.lesson(5, 60)
        once = {"person": "21CS001", "at": self.at(-12).isoformat()}
        for _ in range(3):
            self.came(once)
        self.came({"person": "21CS001", "at": self.at(-11.5).isoformat()})  # the card twice, to be sure
        self.assertEqual((self.marks(first)["1"], self.marks(second)["1"]), ("L", None))
        self.came({"person": "21CS001", "at": self.at(-1).isoformat()})  # now they come for the next one
        self.assertEqual(self.marks(second)["1"], "P")

    def test_two_groups_in_one_room_are_added_up(self) -> None:
        self.ready()
        self.ok("POST", "/groups", body={"name": "CSE 4B", "courses": [{"course": "DBMS", "teacher": ""}]})
        self.bring("Enrollment No,Student Name\n21CS101,Mira\n21CS102,Om\n21CS103,Tara\n", "CSE 4B")
        event = self.lesson(cohort_id="CSE 4A, CSE 4B")
        groups = {g["name"]: g["group_id"] for g in self.ok("GET", "/groups")["groups"]}

        def people() -> int:
            return self.store.space_live_state["A101"]["anon_device_count"]

        self.ok("PUT", f"/classes/{event}", self.teacher, {"group_id": groups["CSE 4A"], "marks": {}, "rest": "P"})
        self.assertEqual(people(), 4)
        self.ok("PUT", f"/classes/{event}", self.teacher, {"group_id": groups["CSE 4B"], "marks": {"21CS101": "A"}, "rest": "P"})
        self.assertEqual(people(), 6)
        self.came({"person": "21CS101", "at": self.at(0).isoformat()})  # the machine says one more, the teacher has the last word
        self.assertEqual(people(), 6)


class TestRoomNumbers(RoomsCase):
    """10, 11: a code is never given twice, and no class guesses its room."""

    def test_a_code_that_the_list_itself_has(self) -> None:
        rows = ("101,Block C,1,60", "101,Block D,1,40", "C-101,Block E,1,30")
        for path in ("preview", "connect"):
            self.assertEqual(self.bring(*rows, path=path)["rooms_to_add"], 3)
        self.assertEqual(self.rooms(), {"BLOCK C-101": "Block C", "D-101": "Block D", "C-101": "Block E"})
        again = self.bring(*rows)
        self.assertEqual((again["rooms_to_add"], again["rooms_to_change"], again["already_there"]), (0, 0, 3))

    def test_another_meeting_does_not_take_the_room_of_the_first(self) -> None:
        self.bring("101,Block C,1,60", "101,Block D,1,40")
        known = {s["code"]: s["space_id"] for s in self.store.spaces.values()}
        self.rows = [["DBMS", "C-101", "Mon", "9:00", "10:00", ""]]
        self.connect()
        read = f"{self.source()['source_id']}/read"
        self.rows = [["DBMS", "101", "Mon", "9:00", "10:00", ""]]  # the same class, written shorter
        shown = self.send(read)["result"]
        self.assertEqual((shown["anomalies_flagged"][0]["type"], shown["classes_to_add"], shown["classes_to_cancel"]), ("ROOM_NAME", 0, 0))
        for row in (["DBMS", "101", "Wed", "9:00", "10:00", ""], ["DBMS", "101", "Mon", "11:00", "12:00", ""]):
            with self.subTest(row=row):
                self.rows = [["DBMS", "C-101", "Mon", "9:00", "10:00", ""], row]
                shown = self.send(read)["result"]
                self.assertEqual(shown["classes_to_add"], 0)
                self.assertIn("101 is in more than one building", shown["anomalies_flagged"][0]["detail"])
        self.assertEqual({ev["space_id"] for ev in self.store.schedules.values() if ev["tenant_id"] == COLLEGE}, {known["C-101"]})


class TestTimetables(RoundTwoCase):
    """12, 13, 14, 15: groups on shared days, clashes that are none, the same file twice, and holidays."""

    GROUPS = {"course_code": "Subject", "room_code": "Room", "day": "Day", "start_time": "From", "end_time": "To", "group": "Group"}

    def file(self, *rows: str, path: str = "connect", head: str = "Subject,Room,Day,From,To,Group", **change) -> dict:
        columns = {k: v for k, v in {**self.GROUPS, "date": "Date"}.items() if v in head.split(",")}
        done = self.send(path, name="", given=a_file("\n".join((head, *rows))), plan=self.plan(columns=columns, **change))
        return done.get("result") or done

    def forget(self) -> None:
        with deps.persistence.change(self.store, COLLEGE):
            for event_id in [ev["event_id"] for ev in self.store.schedules.values() if ev["tenant_id"] == COLLEGE]:
                del self.store.schedules[event_id]

    def groups(self) -> dict:
        zone = campus_timezone(self.store.organizations[COLLEGE])
        return {f"{parse_iso(ev['start_time']).astimezone(zone):%a}": ev["cohort_id"] for ev in self.active()}

    def test_two_groups_share_only_one_of_the_days(self) -> None:
        for rows in (("DBMS,A101,Mon/Wed,9:00,10:00,4A", "DBMS,A101,Mon,9:00,10:00,4B"), ("DBMS,A101,Mon,9:00,10:00,4A", "DBMS,A101,Mon/Wed,9:00,10:00,4B")):
            with self.subTest(rows=rows):
                self.forget()
                done = self.file(*rows)
                self.assertEqual((done["classes_to_add"], done["anomalies_flagged"]), (4, []))
                self.assertEqual(self.groups(), {"Mon": "4A, 4B", "Wed": "4A" if "Wed" in rows[0] else "4B"})
                again = self.file(*rows)
                self.assertEqual((again["classes_to_add"], again["classes_to_change"], again["classes_to_cancel"]), (0, 0, 0))

    def test_a_line_that_says_nothing_new_is_named(self) -> None:
        done = self.file("DBMS,A101,Mon/Wed,9:00,10:00,4A", "DBMS,A101,Wed,9:00,10:00,4A", "DBMS,A101,Mon/Wed,9:00,10:00,4A")
        self.assertEqual(([a["type"] for a in done["anomalies_flagged"]], done["classes_to_add"]), (["REPEATED_LINE"] * 2, 4))

    def test_the_class_that_is_replaced_is_no_clash(self) -> None:
        self.rows = [["DBMS", "A101", "Mon", "9:00", "10:00", ""], ["OS", "A102", "Tue", "9:00", "10:00", ""]]
        self.connect()
        self.rows = [["AI", "A101", "Mon", "9:00", "10:00", ""], ["OS", "A102", "Tue", "9:00", "10:00", ""]]
        shown = self.send(f"{self.source()['source_id']}/read")
        self.assertEqual((shown["result"]["classes_to_cancel"], shown["result"]["overlaps"], shown["result"]["over_bookings"]), (2, [], []))
        self.forget()
        self.file("DBMS,A101,Mon,9:00,10:00,4A")
        before = self.file("DBMS,A102,Mon,9:00,10:00,4A", "OS,A101,Mon,9:00,10:00,4A", path="preview")
        self.assertEqual((before["classes_to_cancel"], before["overlaps"]), (2, []))
        done = self.file("DBMS,A101,Mon,9:30,10:30,4A", path="preview")
        self.assertEqual((done["classes_to_cancel"], done["overlaps"]), (2, []))

    def test_reading_one_section_again_changes_nothing(self) -> None:
        self.file("DBMS,A101,Mon,9:00,10:00,4A", "DBMS,A101,Mon,9:00,10:00,4B", "DBMS,A101,Mon,9:00,10:00,4C")
        for group in ("4A", "4B", "4C"):
            again = self.file(f"DBMS,A101,Mon,9:00,10:00,{group}")
            self.assertEqual((again["classes_to_change"], self.groups()), (0, {"Mon": "4A, 4B, 4C"}), group)

    def test_who_says_last_when_a_class_takes_place_decides_about_holidays(self) -> None:
        day = self.at(1440 * 3).astimezone(campus_timezone(self.store.organizations[COLLEGE])).date()
        res = self.post("/api/v1/scheduler/days-off", self.admin, first_day=day.isoformat(), last_day=day.isoformat(), name="Uttarayan")
        self.assertEqual(res.status_code, 200, res.text)
        weekly = lambda: self.file(f"DBMS,A101,{day:%a},9:00,10:00,4A")  # noqa: E731
        dated = lambda: self.file(f"DBMS,A101,{day.isoformat()},9:00,10:00,4A", head="Subject,Room,Date,From,To,Group", first_day=None, last_day=None)  # noqa: E731

        def that_day() -> str:
            return next(ev["status"] for ev in self.store.schedules.values() if parse_iso(ev["start_time"]).astimezone(campus_timezone()).date() == day)

        weekly()
        self.assertEqual(that_day(), "CANCELLED")
        dated()
        self.assertEqual(that_day(), "ACTIVE")
        weekly()
        self.assertEqual(that_day(), "CANCELLED")
