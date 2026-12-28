"""
Rooms that stay empty are freed from the first day on: only when there is a reason to believe that nobody came, never during an
exam, with a reminder before and a way back after. See docs/freeing_rooms.md.
"""

import json
from datetime import timedelta
from unittest.mock import patch

from backend import deps
from backend.attendance import pack
from backend.core import parse_iso
from tests.campus_case import COLLEGE, CampusCase
from tests.test_messages import RunNow

TEACHER = "instructor.north-college@example.com"


class ReleaseCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        for building in ("arts", "sci"):
            self.store.buildings[building]["operational_mode"] = "ACTIVE_RELEASE"
        self.addCleanup(self.store.notification_dispatch_log.clear)

    def job(self) -> dict:
        """What the regular round does, for this college alone."""
        return {g["room"]: g["action_taken"].split("_")[0] for g in deps.free_empty_rooms(COLLEGE)}

    def later(self, minutes: float) -> None:
        """The same, some minutes later: everything that has happened moves back."""
        by = timedelta(minutes=minutes)
        for ev in self.store.schedules.values():
            if ev["tenant_id"] == COLLEGE:
                for name in ("start_time", "end_time", "checked_in_at", "released_at"):
                    if ev.get(name):
                        ev[name] = (parse_iso(ev[name]) - by).isoformat()
        for live in self.store.space_live_state.values():
            if live["tenant_id"] == COLLEGE:
                for part, names in ((live, ("last_telemetry_at", "occupied_until", "people_seen_at")), (live.get("asked") or {}, ("at", "frees_at"))):
                    for name in names:
                        if part.get(name):
                            part[name] = (parse_iso(part[name]) - by).isoformat()
                if live.get("seen_by"):
                    live["seen_by"] = {kind: (parse_iso(at) - by).isoformat() for kind, at in live["seen_by"].items()}

    def sensor(self, room: str, devices: int = 0, new: bool = False) -> None:
        if not new and not devices:  # it has seen people in this room before
            self.sensor(room, 20)
            self.store.space_live_state[room]["people_seen_at"] = self.at(-600).isoformat()
        deps.telemetry_engine.ingest_iot_webhook(COLLEGE, {"space_id": room, "anon_device_count": devices, "active_session_mins": 5})

    def used_to_come(self, room: str = "A101", name: str = "Physics", times: int = 2, **extra) -> None:
        """This class was checked in the last times it took place."""
        for week in range(1, times + 1):
            begin = -60 * 24 * 7 * week
            self.add_class(room, begin, begin + 60, name, checked_in_at=self.at(begin + 3).isoformat(), **extra)

    def status(self, event: str) -> str:
        return self.store.schedules[event]["status"]

    def notices(self, who: dict | None = None) -> list:
        return [(n["kind"], n["room"], n["title"]) for n in self.state(who or self.teacher)["class_notices"]]


class TestOnlyWithAReason(ReleaseCase):
    def test_a_teacher_who_never_checks_in_does_not_lose_the_room(self) -> None:
        event = self.add_class("A101", -20, 40)
        self.qr(self.teacher, "A102", "CHECK_IN")  # somebody checked in elsewhere in this building
        self.assertEqual((self.job(), self.status(event)), ({"A101": "KEPT"}, "ACTIVE"))
        self.later(30)
        self.assertEqual((self.job(), self.status(event)), ({"A101": "KEPT"}, "ACTIVE"))
        self.assertEqual(self.room("A101")["live_state"], "GHOST_CANDIDATE")  # but the office sees it

    def test_a_sensor_in_the_room_that_saw_nobody_is_a_reason(self) -> None:
        event = self.add_class("A101", -9, 50)
        self.sensor("A101")
        self.assertEqual((self.job(), self.status(event)), ({}, "ACTIVE"))
        self.later(7)
        self.sensor("A101")
        self.assertEqual((self.job(), self.status(event)), ({"A101": "AUTO"}, "RELEASED_GHOST"))
        self.assertEqual(self.room("A101")["live_state"], "AVAILABLE")

    def test_a_reading_from_before_the_class_or_of_another_room_is_none(self) -> None:
        event = self.add_class("A101", -2, 58)
        self.sensor("A101")
        self.later(16)
        self.sensor("A102")
        self.assertEqual((self.job(), self.status(event)), ({"A101": "KEPT"}, "ACTIVE"))

    def test_a_sensor_that_has_never_seen_anybody_may_be_broken(self) -> None:
        event = self.add_class("A101", -16, 50)
        self.sensor("A101", new=True)
        self.assertEqual((self.job(), self.status(event)), ({"A101": "KEPT"}, "ACTIVE"))

    def test_a_class_that_checked_in_stays_whatever_a_sensor_says(self) -> None:
        event = self.add_class("A101", -20, 40)
        self.qr(self.teacher, "A101", "CHECK_IN")
        self.sensor("A101")
        self.job()
        self.later(6)
        self.assertEqual((self.job(), self.status(event), self.notices()), ({}, "ACTIVE", []))

    def test_a_check_in_late_in_a_class_is_not_only_for_the_next_one(self) -> None:
        self.sensor("A101", 20)
        self.later(600)
        late, following = self.add_class("A101", -31, 14, "Physics"), self.add_class("A101", 14, 60, "Maths")
        self.assertEqual(self.qr(self.teacher, "A101", "CHECK_IN").status_code, 200)  # nobody knows for which of the two
        self.later(1)
        self.sensor("A101", new=True)
        self.assertEqual((self.job(), self.status(late), self.status(following)), ({}, "ACTIVE", "ACTIVE"))

    def test_a_class_that_always_checked_in_and_today_did_not(self) -> None:
        self.used_to_come()
        event = self.add_class("A101", -20, 40)
        self.assertEqual((self.job(), self.status(event)), ({"A101": "AUTO"}, "RELEASED_GHOST"))

    def test_once_is_no_habit_and_a_forgotten_check_in_ends_it(self) -> None:
        self.store.space_live_state["A103"]["signal_seen"] = True  # so that somebody looks at this building at all
        self.used_to_come(times=1)
        first = self.add_class("A101", -20, 40)
        self.used_to_come("A102", "Chemistry")
        self.add_class("A102", -60 * 24 * 2, -60 * 24 * 2 + 60, "Chemistry")  # took place, nobody checked in
        second = self.add_class("A102", -20, 40, "Chemistry")
        self.assertEqual((set(self.job().values()), self.status(first), self.status(second)), ({"KEPT"}, "ACTIVE", "ACTIVE"))

    def test_a_day_on_which_nobody_came_does_not_end_the_habit(self) -> None:
        self.used_to_come()
        missed = self.add_class("A101", -60 * 24 * 2, -60 * 24 * 2 + 60)
        self.store.schedules[missed]["status"] = "RELEASED_GHOST"
        event = self.add_class("A101", -20, 40)
        self.job()
        self.assertEqual(self.status(event), "RELEASED_GHOST")

    def test_an_exam_is_never_freed(self) -> None:
        exams = [self.add_class(room, -30, 60, name, priority_weight=weight) for room, name, weight in (
            ("A101", "Physics Mid-Sem", 50), ("A102", "Board meeting", 100), ("A103", "End Semester Examination DBMS", 50))]
        for room in ("A101", "A102", "A103"):
            self.sensor(room)
        self.assertEqual(self.job(), {"A101": "KEPT", "A102": "KEPT", "A103": "KEPT"})
        self.assertEqual({self.status(e) for e in exams}, {"ACTIVE"})
        self.assertIn("exam", self.store.notification_dispatch_log[0]["message"].lower())

    def test_a_protected_room_is_never_freed(self) -> None:
        """A lab with chemicals or a server room is not for whoever looks for a free room."""
        for room, kind, zone in (("A101", "wet_lab", True), ("A102", "classroom", True), ("A103", "server_room", False)):
            self.store.spaces[room].update(type=kind, bms_exclusion_zone=zone)
            self.add_class(room, -20, 40, f"Class in {room}")
            self.sensor(room)
        self.assertEqual(self.job(), {"A101": "KEPT", "A102": "KEPT", "A103": "KEPT"})
        self.assertTrue(all(ev["status"] == "ACTIVE" for ev in self.store.schedules.values() if ev["tenant_id"] == COLLEGE))
        self.assertIsNone(self.room("A101")["frees_at"])

    def test_only_where_the_building_is_set_to_it(self) -> None:
        self.store.buildings["arts"]["operational_mode"] = "SHADOW_RECOMMEND"
        self.store.space_live_state["A103"]["signal_seen"] = True
        self.used_to_come()
        event = self.add_class("A101", -20, 40)
        self.assertEqual((self.job(), self.status(event), self.notices()), ({"A101": "SHADOW"}, "ACTIVE", []))


class TestReminder(ReleaseCase):
    def test_the_teacher_is_asked_first_and_has_five_minutes(self) -> None:
        self.used_to_come(created_by=TEACHER)
        event = self.add_class("A101", -9, 50, created_by=TEACHER)
        self.job()
        self.assertEqual(self.notices(), [])
        self.later(2)
        self.job()
        self.assertEqual(self.notices(), [("ASKED", "A101", "Physics")])
        self.assertEqual(self.notices(self.student), [])
        notice = self.state(self.teacher)["class_notices"][0]
        self.assertAlmostEqual((parse_iso(notice["frees_at"]) - self.at(0)).total_seconds(), 5 * 60, delta=30)
        self.later(3)
        self.job()
        self.assertEqual(self.status(event), "ACTIVE")
        self.later(3)
        self.job()
        self.assertEqual((self.status(event), self.notices()), ("RELEASED_GHOST", [("FREED", "A101", "Physics")]))

    def test_a_job_that_comes_late_still_asks_first(self) -> None:
        self.used_to_come(created_by=TEACHER)
        event = self.add_class("A101", -25, 50, created_by=TEACHER)
        self.job()
        self.assertEqual((self.status(event), self.notices()), ("ACTIVE", [("ASKED", "A101", "Physics")]))
        self.later(6)
        self.job()
        self.assertEqual(self.status(event), "RELEASED_GHOST")

    def test_we_are_here_ends_it(self) -> None:
        self.used_to_come(created_by=TEACHER)
        event = self.add_class("A101", -11, 50, created_by=TEACHER)
        self.job()
        self.assertEqual(self.qr(self.teacher, "A101", "CLASS_IS_HERE").status_code, 200)
        self.later(10)
        self.job()
        self.assertEqual((self.status(event), self.notices(), self.room("A101")["live_state"]), ("ACTIVE", [], "OCCUPIED"))

    def test_the_teacher_of_an_imported_class_is_known_from_the_groups(self) -> None:
        self.store.attendance_settings[COLLEGE] = {"tenant_id": COLLEGE, "students": True}
        self.addCleanup(self.store.attendance_settings.pop, COLLEGE, None)
        self.addCleanup(self.store.student_groups.clear)
        deps.attendance.save_group(COLLEGE, "CENTRAL_ADMIN", "CSE 4A", [{"course": "Physics", "teacher": TEACHER}])
        self.add_class("A101", -11, 50, sync_source="CSV_ETL", created_by="central_admin.north-college@example.com")
        self.job()
        self.assertEqual((self.notices(), self.notices(self.admin)), ([("ASKED", "A101", "Physics")], []))

    def test_an_email_only_to_the_teacher_and_only_if_the_institution_has_a_mail_server(self) -> None:
        self.store.notification_configs[COLLEGE] = {
            **deps.notification_dispatcher._default_config(COLLEGE),
            "email": {"enabled": True, "smtp_host": "mail.example.com", "smtp_port": 587, "smtp_user": "", "smtp_password": "", "from_email": "o@example.com", "to_emails": ["office@example.com"], "use_tls": True}}
        self.addCleanup(self.store.notification_configs.pop, COLLEGE, None)
        self.add_class("A101", -11, 50, created_by=TEACHER)
        sent = []
        later = patch.object(deps.persistence, "later", RunNow())  # so that the test does not wait for another thread
        later.start()
        self.addCleanup(later.stop)
        with patch.object(deps.notification_dispatcher, "_send_email", side_effect=lambda em, msg: sent.append((em["to_emails"], msg["title"])) or {"channel": "email", "status": "DELIVERED"}):
            self.job()
            self.job()
        self.assertEqual(sent, [([TEACHER], "Is your class in A101?")])
        self.assertNotIn(TEACHER, json.dumps(self.store.notification_dispatch_log))


class TestTheWayBack(ReleaseCase):
    def freed(self) -> str:
        self.used_to_come(created_by=TEACHER)
        event = self.add_class("A101", -11, 50, created_by=TEACHER)
        self.job()
        self.later(6)
        self.job()
        self.assertEqual(self.status(event), "RELEASED_GHOST")
        return event

    def test_the_class_gets_its_room_back(self) -> None:
        event = self.freed()
        freed = self.room("A101", self.teacher)["freed"]
        self.assertEqual((freed["title"], freed["look_first"]), ("Physics", True))
        self.assertEqual(self.qr(self.teacher, "A101", "CLASS_IS_HERE").status_code, 200)
        self.assertEqual((self.status(event), self.room("A101")["live_state"], self.room("A101")["freed"]), ("ACTIVE", "OCCUPIED", None))
        self.job()
        self.assertEqual(self.status(event), "ACTIVE")

    def test_a_sensor_that_was_wrong_does_not_count_until_it_sees_people_again(self) -> None:
        self.add_class("A101", -20, 5)
        self.sensor("A101")
        self.job()
        self.assertEqual(self.qr(self.teacher, "A101", "CLASS_IS_HERE").status_code, 200)
        self.later(25)
        following = self.add_class("A101", -16, 40, "Chemistry")
        self.sensor("A101", new=True)
        self.assertEqual((self.job(), self.status(following)), ({"A101": "KEPT"}, "ACTIVE"))
        self.sensor("A101")  # it saw people again, and now nobody
        self.assertEqual((self.job(), self.status(following)), ({"A101": "AUTO"}, "RELEASED_GHOST"))

    def test_at_the_door_a_student_can_say_it_too(self) -> None:
        event = self.freed()
        self.refused(self.qr(self.student, "A101", "CLASS_IS_HERE"), 403, "door")
        deps.telemetry_engine.qr_action(COLLEGE, "STANDARD_USER", "A101", "CLASS_IS_HERE", at_door=True)
        self.assertEqual(self.status(event), "ACTIVE")

    def test_using_the_freed_room_does_not_bring_the_class_back(self) -> None:
        event = self.freed()
        colleague = self.login("INSTRUCTOR", COLLEGE, "colleague@example.com")
        self.assertEqual(self.qr(colleague, "A101", "CLAIM_ADHOC").status_code, 200)
        self.assertEqual(self.status(event), "RELEASED_GHOST")
        self.refused(self.qr(self.teacher, "A101", "CLASS_IS_HERE"), 409, "somebody else", "free now")

    def test_not_when_the_room_was_booked_meanwhile(self) -> None:
        event = self.freed()
        self.add_class("A101", 0, 30, "Drama club")
        self.refused(self.qr(self.teacher, "A101", "CLASS_IS_HERE"), 409, "Drama club")
        self.assertEqual(self.status(event), "RELEASED_GHOST")

    def test_attendance_brings_it_back_by_itself(self) -> None:
        event = self.freed()
        self.store.attendance_settings[COLLEGE] = {"tenant_id": COLLEGE, "students": True}
        for name in ("attendance_settings", "student_groups", "attendance_records", "attendance_totals"):
            self.addCleanup(getattr(self.store, name).clear)
        group = deps.attendance.save_group(COLLEGE, "CENTRAL_ADMIN", "CSE 4A", [{"course": "Physics", "teacher": ""}])["group_id"]
        deps.attendance.change_student(COLLEGE, "CENTRAL_ADMIN", group, "21CS001", "Asha")
        res = self.call("PUT", f"/api/v1/attendance/{COLLEGE}/classes/{event}", self.teacher, {"marks": {"21CS001": "P"}})
        self.assertEqual((res.status_code, self.status(event), self.room("A101")["live_state"]), (200, "ACTIVE", "OCCUPIED"))

    def test_a_machine_does_not_fill_a_room_that_the_class_no_longer_has(self) -> None:
        event = self.freed()
        self.add_class("A101", 0, 30, "Drama club")
        self.store.attendance_records["r1"] = {"tenant_id": COLLEGE, "event_id": event, "state": "MACHINE", "marks": pack({"21CS001": "P"})}
        self.addCleanup(self.store.attendance_records.clear)
        deps.attendance._rooms_in_use(COLLEGE, {event: self.store.schedules[event]})
        self.assertEqual((self.status(event), self.room("A101")["is_occupied"]), ("RELEASED_GHOST", False))

    def test_asking_the_assistant_tells_the_office_too_and_says_what_was_done(self) -> None:
        self.add_class("A101", -20, 40)
        self.sensor("A101")
        self.add_class("A102", -20, 40, "Chemistry")
        self.qr(self.teacher, "A103", "CLAIM_ADHOC")  # somebody checks in to rooms here, so an empty one means something
        said = self.post("/api/v1/copilot/chat", self.admin, prompt="run a ghost scan").json()["response"]
        self.assertIn("Say 'yes' to do it", said)
        said = self.post("/api/v1/copilot/chat", self.admin, prompt="yes").json()["response"]
        self.assertEqual(said, "1 booked room was freed, because nobody came: A101. 1 booked room looks empty: A102.")
        self.assertEqual(self.room("A101")["freed"]["title"], "Physics")
        told = [e["message"] for e in self.store.notification_dispatch_log if e["tenant_id"] == COLLEGE and e["event_type"] == "GHOST_ROOM_RELEASED"]
        self.assertEqual(len(told), 1)
        self.assertIn("A101 (Physics)", told[0])

    def test_the_report_counts_what_was_freed_and_what_was_wrong(self) -> None:
        self.freed()
        self.qr(self.teacher, "A101", "CLASS_IS_HERE")
        self.used_to_come("A102", "Chemistry")
        self.add_class("A102", -20, 40, "Chemistry")
        self.job()
        report = self.call("GET", "/api/v1/pilot/audit-report", self.admin, tenant_id=COLLEGE).json()
        self.assertEqual((report["rooms_freed"], report["freed_by_mistake"]), (2, 1))

    def test_its_teacher_gets_it_back_by_checking_in_as_usual(self) -> None:
        event = self.freed()
        self.assertEqual(self.qr(self.teacher, "A101", "CHECK_IN").status_code, 200)
        self.assertEqual(self.status(event), "ACTIVE")

    def test_the_tablet_at_the_door(self) -> None:
        self.used_to_come()
        event = self.add_class("A101", -11, 50)
        self.job()
        tablet = deps.kiosk_engine
        self.assertIsNotNone(tablet.get_kiosk_status(COLLEGE, "A101")["space"]["frees_at"])
        self.later(6)
        self.job()
        self.assertEqual(tablet.get_kiosk_status(COLLEGE, "A101")["space"]["freed"]["title"], "Physics")
        tablet.execute_kiosk_action(COLLEGE, "A101", "CLASS_IS_HERE", "tap-1")
        self.assertEqual(self.status(event), "ACTIVE")

    def test_who_was_asked_is_told_to_nobody(self) -> None:
        self.freed()
        self.assertNotIn("asked", json.dumps(self.state(self.student)["spaces"]))
        self.assertNotIn(TEACHER, json.dumps(self.state(self.student)))


class TestAClassThatWasThere(ReleaseCase):
    """Nobody came is one thing, a break another."""

    def test_a_break_does_not_cost_the_room(self) -> None:
        self.used_to_come()
        event = self.add_class("A101", -50, 60)
        self.sensor("A101", 30)
        self.assertEqual(self.job(), {})
        self.later(10)
        self.sensor("A101", new=True)  # ten minutes of break, and nobody had checked in
        self.assertEqual((self.job(), self.status(event)), ({}, "ACTIVE"))
        self.later(10)
        self.assertEqual((self.job(), self.status(event), self.notices()), ({}, "ACTIVE", []))

    def test_the_people_of_the_class_before_are_not_this_class(self) -> None:
        self.add_class("A101", -80, -18, "Chemistry")
        event = self.add_class("A101", -18, 40)
        self.sensor("A101", 30)
        live = self.store.space_live_state["A101"]
        live["people_seen_at"] = self.at(-16).isoformat()  # the last of them leave
        self.sensor("A101", new=True)
        self.assertEqual((self.job(), self.status(event)), ({"A101": "AUTO"}, "RELEASED_GHOST"))

    def test_who_checks_in_once_need_not_do_it_again_for_the_next_hour(self) -> None:
        self.used_to_come(created_by=TEACHER)
        first = self.add_class("A101", -55, 5, created_by=TEACHER)
        second = self.add_class("A101", 5, 65, created_by=TEACHER)
        other = self.add_class("A101", 65, 125, "Chemistry")
        self.assertEqual(self.qr(self.teacher, "A101", "CHECK_IN").status_code, 200)
        self.later(25)
        self.assertEqual((self.job(), self.notices(), self.room("A101")["live_state"]), ({}, [], "OCCUPIED"))
        self.assertEqual([bool(self.store.schedules[e].get("checked_in_at")) for e in (first, second, other)], [True, True, False])
        self.later(50)
        self.assertNotEqual(self.room("A101")["live_state"], "OCCUPIED")  # the next class has to come by itself

    def test_attendance_in_the_first_hour_too(self) -> None:
        self.store.attendance_settings[COLLEGE] = {"tenant_id": COLLEGE, "students": True}
        for name in ("attendance_settings", "student_groups", "attendance_records", "attendance_totals"):
            self.addCleanup(getattr(self.store, name).clear)
        first = self.add_class("A101", -20, 5)
        self.add_class("A101", 5, 65)
        group = deps.attendance.save_group(COLLEGE, "CENTRAL_ADMIN", "CSE 4A", [{"course": "Physics", "teacher": ""}])["group_id"]
        deps.attendance.change_student(COLLEGE, "CENTRAL_ADMIN", group, "21CS001", "Asha")
        self.assertEqual(self.call("PUT", f"/api/v1/attendance/{COLLEGE}/classes/{first}", self.teacher, {"marks": {"21CS001": "P"}}).status_code, 200)
        self.later(25)
        self.assertEqual((self.job(), self.room("A101")["live_state"]), ({}, "OCCUPIED"))

    def test_two_groups_in_one_lecture(self) -> None:
        first, second = self.add_class("A101", -20, 40, cohort_id="a"), self.add_class("A101", -20, 40, cohort_id="b")
        self.qr(self.teacher, "A101", "CHECK_IN")
        self.sensor("A101")
        self.assertEqual((self.job(), self.status(first), self.status(second)), ({}, "ACTIVE", "ACTIVE"))

    def test_finished_early_is_also_for_the_next_hour(self) -> None:
        self.add_class("A101", -20, 5)
        second = self.add_class("A101", 5, 65)
        self.qr(self.teacher, "A101", "CHECK_IN")
        self.assertEqual(self.qr(self.teacher, "A101", "EARLY_RELEASE").status_code, 200)
        self.assertIsNone(self.store.schedules[second].get("checked_in_at"))

    def test_a_class_that_was_moved_to_later_is_asked_again(self) -> None:
        event = self.add_class("A101", -11, 50, created_by=TEACHER)
        self.job()
        self.later(120)
        with deps.persistence.change(self.store, COLLEGE):
            ev = self.store.schedules[event]
            ev.update(start_time=self.at(-5).isoformat(), end_time=self.at(55).isoformat())
        self.assertEqual(self.notices(), [])
        self.later(11)
        self.sensor("A101")
        self.assertEqual((self.job(), self.status(event)), ({}, "ACTIVE"))
        self.assertEqual(self.notices(), [("ASKED", "A101", "Physics")])


class TestAllBuildings(ReleaseCase):
    def test_one_choice_for_all_also_for_new_ones(self) -> None:
        path = "/api/v1/buildings/empty-rooms"
        for who in (self.teacher, self.student):
            self.assertEqual(self.call("PUT", path, who, {"tenant_id": COLLEGE, "operational_mode": "ACTIVE_RELEASE"}).status_code, 403)
        self.store.buildings["arts"]["operational_mode"] = "SHADOW_RECOMMEND"
        res = self.call("PUT", path, self.manager, {"tenant_id": COLLEGE, "operational_mode": "ACTIVE_RELEASE"})
        self.assertEqual((res.status_code, res.json()["buildings"]), (200, 2))
        self.assertEqual(self.store.buildings["arts"]["operational_mode"], "ACTIVE_RELEASE")
        made = self.call("POST", f"/api/v1/campus/{COLLEGE}/buildings", self.admin, {"tenant_id": COLLEGE, "role": "", "name": "New Block", "floors_count": 1}).json()
        self.assertEqual(made["building"]["operational_mode"], "ACTIVE_RELEASE")


class TestQuiet(ReleaseCase):
    def test_a_round_that_changes_nothing_tells_nobody(self) -> None:
        self.add_class("A101", -20, 40)
        self.sensor("A102")
        self.job()
        before = len(self.store.event_feed)
        self.job()
        self.assertEqual(len(self.store.event_feed), before)
