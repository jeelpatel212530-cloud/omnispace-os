"""Booking a room: the times you ask for, the room you ask for, and never two classes in one room."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from backend.core import campus_timezone, parse_iso
from tests.campus_case import COLLEGE, CampusCase

BOOK = "/api/v1/scheduler/book"


class BookingCase(CampusCase):
    def book(self, who: dict | None = None, room: str | None = "A101", start: float | None = 60, end: float | None = 120, **extra):
        body = {"course_code": "PHY-1", "min_capacity": 20, "preferred_space_id": room, **extra}
        if start is not None:
            body.setdefault("start_time", self.at(start).isoformat())
        if end is not None:
            body.setdefault("end_time", self.at(end).isoformat())
        return self.post(BOOK, who or self.teacher, **body)

    def booked(self, *args, **extra) -> dict:
        res = self.book(*args, **extra)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def cancel(self, who: dict, event_id: str):
        return self.call("DELETE", f"/api/v1/scheduler/events/{event_id}", who, tenant_id=COLLEGE)

    def classes(self) -> list:
        return [ev for ev in self.store.schedules.values() if ev["tenant_id"] == COLLEGE and ev["status"] == "ACTIVE"]


class TestTimes(BookingCase):
    def test_the_chosen_time_and_title_are_booked(self) -> None:
        res = self.booked(title="Guest lecture")
        event = res["booked_event"]
        self.assertEqual(set(res), {"booked_event", "assigned_room", "preempted_and_relocated"})
        self.assertAlmostEqual(parse_iso(event["start_time"]).timestamp(), self.at(60).timestamp(), delta=5)
        self.assertAlmostEqual(parse_iso(event["end_time"]).timestamp(), self.at(120).timestamp(), delta=5)
        self.assertEqual((res["assigned_room"], event["title"], event["course_or_dept_code"]), ("A101", "Guest lecture", "PHY-1"))
        self.assertEqual(self.room("A101", self.teacher)["next"]["title"], "Guest lecture")
        self.assertEqual(self.room("A101", self.student)["next"]["title"], "Booked")
        self.assertEqual(self.room("A101")["live_state"], "AVAILABLE")

    def test_without_times_it_is_the_next_hour(self) -> None:
        event = self.booked(start=None, end=None)["booked_event"]
        length = parse_iso(event["end_time"]) - parse_iso(event["start_time"])
        self.assertEqual(length, timedelta(hours=1))
        self.assertEqual(self.room("A101")["live_state"], "BOOKED")

    def test_a_time_without_a_zone_is_campus_time(self) -> None:
        day = (self.at(60 * 24).astimezone(campus_timezone())).strftime("%Y-%m-%d")
        event = self.booked(start_time=f"{day}T09:00", end_time=f"{day}T10:30")["booked_event"]
        self.assertEqual(parse_iso(event["start_time"]), datetime.fromisoformat(f"{day}T03:30:00+00:00"))

    def test_impossible_times_are_refused(self) -> None:
        self.refused(self.book(start=-120, end=-60), 400, "passed")
        self.refused(self.book(start=120, end=60), 400, "end")
        self.refused(self.book(start=60, end=60 * 26), 400, "24 hours")
        self.refused(self.book(start_time="next Tuesday"), 400, "next Tuesday")
        self.assertEqual(self.classes(), [])

    def test_a_name_and_a_real_number_of_people_are_needed(self) -> None:
        self.refused(self.book(course_code="  "), 400, "name")
        self.refused(self.book(min_capacity=-5), 400, "people")
        self.refused(self.book(priority_weight=500), 400, "priority")


class TestClashes(BookingCase):
    def test_a_taken_room_is_refused_and_free_ones_are_named(self) -> None:
        self.add_class("A101", 90, 150, "Organic Chemistry")
        self.add_class("A102", 0, 70, "Economics")
        res = self.book()
        self.refused(res, 400, "A101", "Organic Chemistry", "S101", "S102", "A103")
        self.assertNotIn("A102", res.json()["detail"])
        self.assertEqual(len(self.classes()), 2)

    def test_back_to_back_is_not_a_clash(self) -> None:
        first = self.booked()["booked_event"]
        self.booked(start_time=first["end_time"], end_time=self.at(180).isoformat())

    def test_a_room_that_does_not_fit_is_refused_not_swapped(self) -> None:
        self.refused(self.book(min_capacity=80), 400, "A101 has 60 seats", "S102")
        self.refused(self.book(room="NOPE"), 400, "room")
        self.store.spaces["A101"]["status"] = "MAINTENANCE_CLOSED"
        self.refused(self.book(), 400, "A101", "closed")
        self.assertEqual(self.classes(), [])

    def test_without_a_choice_the_smallest_free_room_that_fits_is_taken(self) -> None:
        self.add_class("A103", 100, 160)
        self.add_room("SRV", "sci", 25, kind="server_room")
        self.assertIn(self.booked(room=None)["assigned_room"], ("A101", "A102", "S101"))
        self.refused(self.book(room=None, min_capacity=500), 400, "500")

    def test_two_people_at_once_one_wins(self) -> None:
        with ThreadPoolExecutor(8) as pool:
            codes = sorted(r.status_code for r in pool.map(lambda _: self.book(), range(8)))
        self.assertEqual(codes, [200] + [400] * 7)
        self.assertEqual(len(self.classes()), 1)


class TestExamPriority(BookingCase):
    def exam(self, **extra):
        return self.book(self.admin, course_code="EXAM", priority_weight=100, **extra)

    def test_a_class_moves_only_to_a_room_free_for_its_whole_time(self) -> None:
        moved = self.add_class("A101", 30, 180, "Organic Chemistry")
        self.add_class("A102", 170, 230, "Economics")  # overlaps the end of the class, not the exam
        self.store.spaces["S101"]["status"] = "MAINTENANCE_CLOSED"
        res = self.exam()
        self.assertEqual(res.status_code, 200, res.text)
        note = res.json()["preempted_and_relocated"][0]
        self.assertEqual((note["event_id"], note["moved_from"], note["moved_to"]), (moved, "A101", "A103"))
        self.assertEqual(self.store.schedules[moved]["space_id"], "A103")
        self.assertIn("nobody has been told", note["notification"].lower())
        self.assertIsNone(note["walk_time_mins"])

    def test_a_class_already_on_moves_to_a_room_that_is_free_from_now(self) -> None:
        moved = self.add_class("A101", -30, 60)
        self.add_class("A103", -60, -10)
        res = self.exam(start=0, end=60).json()["preempted_and_relocated"]
        self.assertEqual([(m["event_id"], m["moved_to"]) for m in res], [(moved, "A103")])

    def test_when_one_class_cannot_move_nothing_moves(self) -> None:
        first = self.add_class("A101", 50, 90, "Physics", attendee_count=10)
        self.add_class("A101", 90, 150, "Chemistry", attendee_count=2000)
        self.refused(self.exam(), 400, "Chemistry")
        self.assertEqual(self.store.schedules[first]["space_id"], "A101")
        self.assertEqual(len(self.classes()), 2)

    def test_a_free_room_is_used_before_anyone_is_moved(self) -> None:
        self.add_class("A101", 50, 150)
        self.assertEqual(self.exam(room=None, min_capacity=50).json()["preempted_and_relocated"], [])

    def test_a_teacher_cannot_push_a_class_out(self) -> None:
        event = self.add_class("A101", 50, 150, "Organic Chemistry")
        self.refused(self.book(priority_weight=100), 400, "Organic Chemistry")
        self.assertEqual(self.store.schedules[event]["space_id"], "A101")


class TestCancelling(BookingCase):
    def test_only_its_maker_or_a_manager_can_cancel(self) -> None:
        event = self.booked()["booked_event"]["event_id"]
        colleague = self.login("INSTRUCTOR", COLLEGE, "colleague@example.com")
        for who in (colleague, self.student):
            self.assertEqual(self.cancel(who, event).status_code, 403)
        self.assertEqual(self.cancel(self.teacher, event).status_code, 200)
        self.assertEqual(self.store.schedules[event]["status"], "CANCELLED")
        self.refused(self.cancel(self.teacher, event), 400, "already")
        self.assertEqual(self.cancel(self.manager, self.booked()["booked_event"]["event_id"]).status_code, 200)
        self.assertEqual(self.cancel(self.manager, "nope").status_code, 404)

    def test_a_finished_class_cannot_be_cancelled(self) -> None:
        self.refused(self.cancel(self.manager, self.add_class("A101", -90, -30)), 400, "over")

    def test_an_older_class_without_a_maker_is_the_managers(self) -> None:
        event = self.add_class("A101", 30, 60)
        self.assertEqual(self.cancel(self.teacher, event).status_code, 403)

    def test_cancelling_a_running_class_frees_the_room(self) -> None:
        event = self.booked(start=0, end=60)["booked_event"]["event_id"]
        self.qr(self.teacher, "A101", "CHECK_IN")
        self.cancel(self.teacher, event)
        self.assertEqual(self.room("A101")["live_state"], "AVAILABLE")

    def test_a_facility_manager_books_but_moves_nobodys_class(self) -> None:
        self.booked(self.manager, course_code="Paint the walls")
        self.assertEqual(self.classes()[0]["course_or_dept_code"], "Paint the walls")
        self.refused(self.book(self.manager, start=70, end=100, move_others=True, priority_weight=99), 400, "Paint the walls")
        self.refused(self.book(self.student, room="A102"), 403)

    def test_students_do_not_see_who_made_a_booking(self) -> None:
        self.booked()
        maker = "instructor.north-college@example.com"
        seen = {who: self.state(headers)["schedules"][0]["created_by"] for who, headers in
                (("student", self.student), ("teacher", self.teacher), ("manager", self.manager))}
        self.assertEqual(seen, {"student": None, "teacher": maker, "manager": maker})
        self.assertNotIn(maker, self.call("GET", f"/api/v1/kiosk/{COLLEGE}/A101/status", self.student).text)


class TestFreeRooms(BookingCase):
    def free(self, who: dict | None = None, **params) -> list:
        res = self.call("GET", "/api/v1/scheduler/free-rooms", who or self.student, tenant_id=COLLEGE, **params)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["rooms"]

    def test_only_rooms_free_for_the_whole_time_are_listed(self) -> None:
        self.add_class("A101", 100, 160)
        later = self.add_class("A102", 150, 200)
        self.add_room("SRV", "sci", 25, kind="server_room")
        rooms = {r["code"]: r for r in self.free(start_time=self.at(60).isoformat(), end_time=self.at(120).isoformat())}
        self.assertEqual(sorted(rooms), ["A102", "A103", "S101", "S102"])
        self.assertEqual(rooms["A102"], {
            "space_id": "A102", "code": "A102", "name": "Room A102", "building_name": "Arts Block", "floor_name": "Floor 1",
            "capacity": 60, "type": "classroom", "free_until": self.store.schedules[later]["start_time"]})
        self.assertIsNone(rooms["A103"]["free_until"])

    def test_filters(self) -> None:
        self.assertEqual([r["code"] for r in self.free(min_capacity=100)], ["S102"])
        self.assertEqual([r["code"] for r in self.free(building_id="arts", min_capacity=50)], ["A101", "A102"])

    def test_a_room_with_people_in_it_is_not_free_now_but_is_later(self) -> None:
        self.qr(self.teacher, "A101", "CLAIM_ADHOC")
        self.assertNotIn("A101", [r["code"] for r in self.free()])
        self.assertIn("A101", [r["code"] for r in self.free(start_time=self.at(90).isoformat(), end_time=self.at(120).isoformat())])

    def test_other_institutions_and_bad_times_are_refused(self) -> None:
        outsider = self.login("CENTRAL_ADMIN", "apex-coaching")
        self.assertEqual(self.call("GET", "/api/v1/scheduler/free-rooms", outsider, tenant_id=COLLEGE).status_code, 403)
        self.refused(self.call("GET", "/api/v1/scheduler/free-rooms", self.student, tenant_id=COLLEGE, start_time="soon"), 400, "soon")


class TestTimetableByDate(CampusCase):
    def classes(self, who=None, start: float = -60, end: float = 60, **params) -> list:
        res = self.call("GET", "/api/v1/scheduler/classes", who or self.student, tenant_id=COLLEGE,
                        start_time=self.at(start).isoformat(), end_time=self.at(end).isoformat(), **params)
        self.assertEqual(res.status_code, 200, res.text)
        return [c["course_or_dept_code"] for c in res.json()["classes"]]

    def test_the_overview_holds_two_weeks_and_any_other_day_can_be_asked_for(self) -> None:
        day = 24 * 60
        for name, start in (("far", 40 * day), ("soon", 3 * day), ("now", -10), ("long ago", -9 * day)):
            self.add_class("A101", start, start + 60, name)
        self.assertEqual([c["course_or_dept_code"] for c in self.state(self.student)["schedules"]], ["now", "soon"])
        self.assertEqual(self.classes(), ["now"])
        self.assertEqual(self.classes(start=39 * day, end=41 * day), ["far"])
        self.assertEqual(self.classes(start=-10 * day, end=41 * day), ["long ago", "now", "soon", "far"])

    def test_our_own_pages_get_no_timetable_with_every_opening(self) -> None:
        """In a large college it was 4 of 4.3 MB, loaded again after every change, and no page looked at it."""
        self.add_class("A101", -10, 50, "now")
        whole = self.call("GET", "/api/v1/state", self.student, tenant_id=COLLEGE).json()
        small = self.call("GET", "/api/v1/state", self.student, tenant_id=COLLEGE, classes="false").json()
        self.assertEqual((len(whole["schedules"]), small["schedules"]), (1, []))
        self.assertEqual(set(whole), set(small))
        self.assertEqual([s.get("now") for s in whole["spaces"]], [s.get("now") for s in small["spaces"]])  # what is on in a room is still there

    def test_what_is_long_is_sent_compressed(self) -> None:
        res = self.call("GET", "/api/v1/state", {**self.student, "Accept-Encoding": "gzip"}, tenant_id=COLLEGE)
        self.assertEqual((res.status_code, res.headers.get("content-encoding")), (200, "gzip"))
        self.assertIn("Accept-Encoding", res.headers["vary"])
        plain = self.call("GET", "/api/v1/state", {**self.student, "Accept-Encoding": "identity"}, tenant_id=COLLEGE)
        self.assertNotIn("content-encoding", plain.headers)
        self.assertEqual(set(plain.json()), set(res.json()))

    def test_one_room_or_only_my_own(self) -> None:
        self.add_class("A101", 5, 50, "Mine", created_by="instructor.north-college@example.com")
        self.add_class("A102", 5, 50, "Somebody else's")
        self.assertEqual(self.classes(space_id="A102"), ["Somebody else's"])
        self.assertEqual(self.classes(self.teacher, mine=True), ["Mine"])
        self.assertEqual(self.classes(self.student, mine=True), [])

    def test_wrong_times_and_strangers_are_refused(self) -> None:
        def status(who, start: str, end: str) -> int:
            return self.call("GET", "/api/v1/scheduler/classes", who, tenant_id=COLLEGE, start_time=start, end_time=end).status_code
        self.assertEqual([status(self.student, *t) for t in (
            ("2026-01-02", "2026-01-01"), ("2026-01-01", "2027-01-01"), ("today", "tomorrow"), ("2026-01-01", "2026-01-31"))], [400, 400, 400, 200])
        self.assertEqual(status(self.login("CENTRAL_ADMIN", "horizon-univ"), "2026-01-01", "2026-01-02"), 403)
