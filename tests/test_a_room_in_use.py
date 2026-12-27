"""
Somebody uses a room without a booking, and somebody else wants to book it (Jeel, 26 December 2026): another teacher is
refused and the one in the room is told, the admin and the facility manager are asked first, a student holds no room.
And two classes that have to leave for an exam can go to the same room when they are not there at the same time.
"""

from __future__ import annotations

import json

from backend import deps
from tests.campus_case import COLLEGE
from tests.test_booking import BookingCase

ASK = "/api/v1/scheduler/ask-for-room"


class InUseCase(BookingCase):
    def setUp(self) -> None:
        super().setUp()
        self.colleague = self.login("INSTRUCTOR", COLLEGE, "colleague@example.com")

    def use(self, who: dict | None = None, room: str = "A101") -> None:
        res = self.qr(who or self.teacher, room, "CLAIM_ADHOC")
        self.assertEqual(res.status_code, 200, res.text)

    def ask(self, who: dict, room: str = "A101", start: float = 1, end: float = 30):
        return self.post(ASK, who, space_id=room, start_time=self.at(start).isoformat(), end_time=self.at(end).isoformat())

    def wishes(self, who: dict) -> list:
        return [(w["kind"], w["room"]) for w in self.state(who)["room_wishes"]]


class TestSomebodyIsInTheRoom(InUseCase):
    def test_another_teacher_is_refused_and_the_one_inside_is_told(self) -> None:
        self.use()
        res = self.book(self.colleague, start=1, end=30)
        self.refused(res, 409, "Somebody else is using A101 now", "Free then: A103")
        self.assertEqual((res.headers["X-Access-Reason"], self.classes()), ("room-held", []))
        # Saying "all the same" does not help a teacher.
        self.refused(self.book(self.colleague, start=1, end=30, although_in_use=True), 409)
        asked = self.ask(self.colleague)
        self.assertEqual((asked.status_code, asked.json()), (200, {"room": "A101", "told": True}), asked.text)
        self.assertEqual((self.wishes(self.teacher), self.wishes(self.colleague), self.wishes(self.admin)), ([("WANTED", "A101")], [], []))
        self.ask(self.colleague)  # asking twice is one wish
        self.assertEqual(len(self.wishes(self.teacher)), 1)

    def test_the_admin_and_the_manager_are_asked_and_the_one_inside_is_told(self) -> None:
        for who, room in ((self.admin, "A101"), (self.manager, "S101")):
            self.use(room=room)
            res = self.book(who, room, start=1, end=30)
            self.refused(res, 409, f"Somebody is in {room} now")
            self.assertEqual(res.headers["X-Access-Reason"], "room-in-use")
            self.booked(who, room, start=1, end=30, although_in_use=True)
        self.assertEqual(self.wishes(self.teacher), [("BOOKED", "A101"), ("BOOKED", "S101")])

    def test_nobody_learns_who_it_is_and_it_is_forgotten_afterwards(self) -> None:
        self.use()
        self.ask(self.colleague)
        for who in (self.admin, self.colleague, self.student):
            self.assertNotIn("instructor.north-college@example.com", json.dumps({k: v for k, v in self.state(who).items() if k != "organizations"}))
        self.assertNotIn("colleague@example.com", json.dumps(self.state(self.teacher)))
        self.assertEqual(self.store.space_live_state["A101"]["used_by"], "instructor.north-college@example.com")
        self.assertEqual(self.qr(self.teacher, "A101", "EARLY_RELEASE").status_code, 200)
        self.assertEqual({"used_by", "wishes"} & set(self.store.space_live_state["A101"]), set())
        # Also when they just walk away: the job that looks for empty rooms forgets it.
        self.use()
        with deps.persistence.change(self.store, COLLEGE):
            self.store.space_live_state["A101"]["occupied_until"] = self.at(-1).isoformat()
        deps._run_ghost_job()
        self.assertEqual({"used_by", "wishes"} & set(self.store.space_live_state["A101"]), set())
        self.assertEqual(self.wishes(self.teacher), [])

    def test_the_one_inside_can_book_it(self) -> None:
        self.use()
        self.assertEqual(self.booked(self.teacher, start=1, end=30)["assigned_room"], "A101")

    def test_later_today_it_is_free_for_everybody(self) -> None:
        self.use()  # without a class it counts for an hour
        self.assertEqual(self.booked(self.colleague, start=70, end=100)["assigned_room"], "A101")

    def test_a_colleague_cannot_free_or_take_it_from_a_distance(self) -> None:
        self.use()
        self.refused(self.qr(self.colleague, "A101", "EARLY_RELEASE"), 409, "Somebody else is using A101")
        self.refused(self.qr(self.colleague, "A101", "CLAIM_ADHOC"), 409, "Somebody else is using A101")
        self.assertEqual(self.qr(self.manager, "A101", "EARLY_RELEASE").status_code, 200)
        self.assertEqual(self.booked(self.colleague, start=1, end=30)["assigned_room"], "A101")

    def test_typing_the_code_of_a_room_is_not_being_at_its_door(self) -> None:
        self.use()
        scan = lambda who, code, action: self.post("/api/v1/connectors/qr-scan", who, qr_payload=code, action=action)  # noqa: E731
        door = deps.qr_plaque_renderer.build_checkin_url(COLLEGE, "A101", "http://x")[0]
        for typed in ("A101", "a101", "PLQ-A999-A101", "http://x/?room=A101"):
            for action in ("EARLY_RELEASE", "CLAIM_ADHOC"):
                self.refused(scan(self.colleague, typed, action), 409, "Somebody else is using A101")
        self.assertEqual(scan(self.teacher, "A101", "EARLY_RELEASE").status_code, 200)  # their own room
        self.use()
        self.assertEqual(scan(self.colleague, door, "EARLY_RELEASE").status_code, 200)  # they have met

    def test_two_people_want_the_same_room_at_the_same_moment(self) -> None:
        """Whoever is first has it. A scan at the door does not take it over silently; seeing that it is empty, one frees it first."""
        scan = lambda who, action: self.post("/api/v1/connectors/qr-scan", who, qr_payload=door, action=action)  # noqa: E731
        door = deps.qr_plaque_renderer.build_checkin_url(COLLEGE, "A101", "http://x")[0]
        self.assertEqual(scan(self.teacher, "CLAIM_ADHOC").status_code, 200)
        for action in ("CLAIM_ADHOC", "CHECK_IN"):
            self.refused(scan(self.colleague, action), 409, "Somebody else is using A101")
        self.assertEqual(self.store.space_live_state["A101"]["used_by"], "instructor.north-college@example.com")
        self.assertEqual(scan(self.colleague, "EARLY_RELEASE").status_code, 200)
        self.assertEqual(scan(self.colleague, "CLAIM_ADHOC").status_code, 200)
        self.add_class("A101", 10, 60, "Physics")
        self.assertEqual(scan(self.teacher, "CHECK_IN").status_code, 200)  # their class is about to begin
        self.assertNotIn("used_by", self.store.space_live_state["A101"])

    def test_a_room_that_is_closed_for_repair_cannot_be_occupied(self) -> None:
        self.post("/api/v1/work-orders", self.manager, space_id="A101", description="The ceiling comes down", priority="HIGH")
        door = deps.qr_plaque_renderer.build_checkin_url(COLLEGE, "A101", "http://x")[0]
        self.assertEqual(self.room("A101")["live_state"], "MAINTENANCE_ACTIVE")
        for who in (self.student, self.teacher, self.manager):
            self.refused(self.post("/api/v1/connectors/qr-scan", who, qr_payload=door, action="CHECK_IN"), 409, "A101 is closed for repair")
        self.refused(self.qr(self.teacher, "A101", "CLAIM_ADHOC"), 409, "A101 is closed for repair")

    def test_people_nobody_knows_do_not_hold_a_room(self) -> None:
        """A sensor, or a student who scanned the door. Everybody who may book is asked first."""
        with deps.persistence.change(self.store, COLLEGE):
            deps.telemetry_engine.qr_action(COLLEGE, "STANDARD_USER", "A101", "CLAIM_ADHOC", at_door=True, who="student@example.com")
        self.assertNotIn("used_by", self.store.space_live_state["A101"])
        res = self.book(self.colleague, start=1, end=30)
        self.refused(res, 409, "Somebody is in A101 now")
        self.assertEqual((res.headers["X-Access-Reason"], self.ask(self.colleague).json()["told"]), ("room-in-use", False))
        self.booked(self.colleague, start=1, end=30, although_in_use=True)

    def test_a_student_can_neither_book_nor_ask(self) -> None:
        self.use()
        self.assertEqual((self.book(self.student, start=1, end=30).status_code, self.ask(self.student).status_code), (403, 403))
        self.assertEqual(self.wishes(self.teacher), [])

    def test_asking_for_a_room_that_is_empty(self) -> None:
        self.refused(self.ask(self.colleague), 400, "Nobody is in A101 any more")

    def test_a_class_that_is_on_is_nobodys_secret(self) -> None:
        """With a class it is a normal booking: the check-in is not kept with a name."""
        self.add_class("A101", -10, 50)
        self.assertEqual(self.qr(self.teacher, "A101", "CHECK_IN").status_code, 200)
        self.assertNotIn("used_by", self.store.space_live_state["A101"])
        self.refused(self.book(self.colleague, start=1, end=30), 400, "A101 is taken by")

    def test_the_door_tablet_can_always_free_the_room(self) -> None:
        self.use()
        with deps.persistence.change(self.store, COLLEGE):
            deps.telemetry_engine.qr_action(COLLEGE, "INSTRUCTOR", "A101", "EARLY_RELEASE", at_door=True)
        self.assertEqual(self.room("A101")["live_state"], "AVAILABLE")

    def test_the_assistant(self) -> None:
        self.use()
        text = "Book A101 for a meeting now for 30 minutes with 20 people"
        said = self.post("/api/v1/copilot/chat", self.colleague, prompt=text).json()["response"]
        self.assertIn("Somebody else is using A101 now", said)
        self.assertIn("told them", said)
        self.assertEqual(self.wishes(self.teacher), [("WANTED", "A101")])
        said = self.post("/api/v1/copilot/chat", self.manager, prompt=text).json()["response"]
        self.assertIn("Nothing was booked", said)
        self.assertEqual(self.classes(), [])


class TestTwoClassesLeaveForOneExam(BookingCase):
    def only_a103_is_left(self) -> None:
        for code in ("S101", "S102", "A102"):
            self.store.spaces[code]["status"] = "MAINTENANCE_CLOSED"

    def exam(self):
        return self.book(self.admin, start=60, end=120, course_code="EXAM", priority_weight=100)

    def test_one_after_the_other_they_share_a_room(self) -> None:
        self.add_class("A101", 40, 90, "Physics")
        self.add_class("A101", 90, 140, "Math")
        self.only_a103_is_left()
        res = self.exam()
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual([m["moved_to"] for m in res.json()["preempted_and_relocated"]], ["A103", "A103"])

    def test_at_the_same_time_they_do_not(self) -> None:
        self.add_class("A101", 40, 100, "Physics")
        self.add_class("A101", 90, 140, "Math")
        self.only_a103_is_left()
        self.refused(self.exam(), 400, "cannot be moved")
        self.assertEqual({ev["space_id"] for ev in self.classes()}, {"A101"})
