"""Days without classes: the weekly timetable makes a pause, and nothing that somebody planned for that very day is lost."""

from datetime import timedelta

from backend import deps
from backend.core import parse_iso
from tests.campus_case import COLLEGE
from tests.test_calendar_import import CalendarCase
from tests.test_csv_timetable import IST, CsvCase

HEAD = "course_code,room_code,day,start_time,end_time"
DAYS = "/api/v1/scheduler/days-off"


class DaysOffCase(CsvCase):
    def setUp(self) -> None:
        super().setUp()
        self.wednesday = self.monday + timedelta(days=2)

    def off(self, first, last=None, name: str = "Uttarayan", who: dict | None = None, status: int = 200) -> dict:
        res = self.post(DAYS, who or self.manager, first_day=str(first), last_day=str(last or first), name=name)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def back(self, day_id: str, who: dict | None = None, status: int = 200) -> dict:
        res = self.call("DELETE", f"{DAYS}/{day_id}", who or self.manager, tenant_id=COLLEGE)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def held(self) -> list:
        """Course and day (from the first Monday) of everything that takes place."""
        return [(ev["course_or_dept_code"], (parse_iso(ev["start_time"]).astimezone(IST).date() - self.monday).days) for ev in self.rows()]

    def list_of(self, *lines: str) -> dict:
        return self.add(*lines, head=HEAD)


class TestDaysOff(DaysOffCase):
    LINES = ("Maths,A101,Mon/Wed,09:00,10:00", "Physics,S101,Wed,11:00,12:00")

    def test_a_pause_and_back_again(self) -> None:
        self.list_of(*self.LINES)
        done = self.off(self.wednesday)
        self.assertEqual((done["classes"], done["day_off"]["name"]), (2, "Uttarayan"))
        self.assertEqual(self.held(), [("Maths", 0), ("Maths", 7), ("Maths", 9), ("Physics", 9)])
        self.assertEqual(self.state(self.student)["active_org"]["days_off"][0]["name"], "Uttarayan")
        free = self.call("GET", "/api/v1/scheduler/free-rooms", self.teacher, tenant_id=COLLEGE, start_time=f"{self.wednesday}T09:00", end_time=f"{self.wednesday}T10:00").json()["rooms"]
        self.assertIn("A101", [r["code"] for r in free])
        self.assertEqual(self.back(done["day_off"]["day_id"])["classes"], 2)
        self.assertEqual(len(self.held()), 6)
        self.assertEqual(self.state()["active_org"]["days_off"], [])

    def test_a_whole_vacation(self) -> None:
        self.list_of(*self.LINES)
        self.assertEqual(self.off(self.monday, self.monday + timedelta(days=6), "Holi break")["classes"], 3)
        self.assertEqual(self.held(), [("Maths", 7), ("Maths", 9), ("Physics", 9)])

    def test_a_timetable_that_comes_later_knows_the_day(self) -> None:
        self.off(self.wednesday)
        before = self.result(*self.LINES, head=HEAD)
        self.assertEqual((before["classes_to_add"], before["on_days_off"], before["overlaps"]), (4, 2, []))
        self.list_of(*self.LINES)
        self.assertEqual(self.held(), [("Maths", 0), ("Maths", 7), ("Maths", 9), ("Physics", 9)])
        again = self.list_of(*self.LINES)  # nothing is added a second time
        self.assertEqual((again["classes_to_add"], again["on_days_off"], again["classes_to_cancel"]), (0, 0, 0))
        self.assertEqual(self.held(), [("Maths", 0), ("Maths", 7), ("Maths", 9), ("Physics", 9)])

    def test_a_class_that_left_the_timetable_meanwhile_does_not_come_back(self) -> None:
        self.list_of(*self.LINES)
        day = self.off(self.wednesday)["day_off"]["day_id"]
        done = self.list_of("Maths,A101,Mon,09:00,10:00", "Physics,S101,Wed,11:00,12:00")
        self.assertEqual(done["classes_to_cancel"], 1)  # the one of the second week; the other one does not take place anyway
        self.assertEqual(self.back(day)["classes"], 1)
        self.assertEqual(self.held(), [("Maths", 0), ("Physics", 2), ("Maths", 7), ("Physics", 9)])

    def test_what_is_planned_for_that_very_day_stays(self) -> None:
        self.list_of(*self.LINES)
        self.add(f"Kite festival talk,S102,{self.wednesday},10:00,11:00", head="course_code,room_code,date,start_time,end_time,day")
        booked = self.post("/api/v1/scheduler/book", self.teacher, course_code="Club", title="Club", min_capacity=10, preferred_space_id="A102",
                           start_time=f"{self.wednesday}T09:00", end_time=f"{self.wednesday}T10:00", priority_weight=50)
        self.assertEqual(booked.status_code, 200, booked.text)
        done = self.off(self.wednesday)
        self.assertEqual((done["classes"], done["stay"]), (2, 2))
        self.assertEqual([c for c, day in self.held() if day == 2], ["Club", "Kite festival talk"])

    def test_a_room_that_was_booked_meanwhile_is_told(self) -> None:
        self.list_of(*self.LINES)
        day = self.off(self.wednesday)["day_off"]["day_id"]
        self.post("/api/v1/scheduler/book", self.teacher, course_code="Club", title="Club", min_capacity=10, preferred_space_id="A101",
                  start_time=f"{self.wednesday}T09:00", end_time=f"{self.wednesday}T10:00", priority_weight=50)
        done = self.back(day)
        self.assertEqual([(o["room_code"], sorted(o["classes"])) for o in done["overlaps"]], [("A101", ["Club", "Maths"])])

    def test_two_entries_for_one_day(self) -> None:
        self.list_of(*self.LINES)
        first = self.off(self.wednesday)["day_off"]["day_id"]
        self.assertEqual(self.off(self.wednesday, self.wednesday + timedelta(days=1), "Vacation")["classes"], 0)
        self.assertEqual(self.back(first)["classes"], 0)  # the other one still counts
        self.assertNotIn(("Maths", 2), self.held())

    def test_what_people_cancelled_stays_cancelled(self) -> None:
        self.list_of(*self.LINES)
        maths = next(ev["event_id"] for ev in self.rows() if ev["course_or_dept_code"] == "Maths" and parse_iso(ev["start_time"]).astimezone(IST).date() == self.wednesday)
        self.assertEqual(self.call("DELETE", f"/api/v1/scheduler/events/{maths}", self.manager, tenant_id=COLLEGE).status_code, 200)
        done = self.off(self.wednesday)
        self.assertEqual(done["classes"], 1)
        self.assertEqual(self.back(done["day_off"]["day_id"])["classes"], 1)
        self.assertNotIn(("Maths", 2), self.held())

    def test_who_may_and_what_is_refused(self) -> None:
        for who in (self.teacher, self.student):
            self.off(self.wednesday, who=who, status=403)
        yesterday = self.at(-60 * 24).astimezone(IST).date()
        self.assertIn("over", self.off(yesterday, status=400)["detail"])
        self.assertIn("before", self.off(self.wednesday, self.monday, status=400)["detail"])
        self.assertIn("150 days", self.off(self.wednesday, self.wednesday + timedelta(days=200), status=400)["detail"])
        self.assertIn("not a date", self.off("14 January", status=400)["detail"])
        self.assertIn("name", self.off(self.wednesday, name="  ", status=400)["detail"])
        day = self.off(self.wednesday)["day_off"]["day_id"]
        self.back(day, self.teacher, 403)
        self.back("off-unknown", status=404)
        other = self.login("CENTRAL_ADMIN", "apex-coaching")
        self.assertEqual(self.call("DELETE", f"{DAYS}/{day}", other, tenant_id="apex-coaching").status_code, 404)

    def test_the_assistant_knows_it(self) -> None:
        self.list_of(*self.LINES)
        self.off(self.wednesday)
        day = f"{self.wednesday.day} {self.wednesday:%B}"
        for text in (f"what is on on {day}?", f"is {day} a holiday?", f"what is on in A101 on {day}?", "when is the next holiday?"):
            answer = self.post("/api/v1/copilot/chat", self.student, prompt=text).json()["response"]
            self.assertIn("Uttarayan", answer, text)
        answer = self.post("/api/v1/copilot/chat", self.student, prompt=f"is {self.monday.day} {self.monday:%B} a holiday?").json()["response"]
        self.assertIn("ordinary day", answer)


class TestWithOtherParts(DaysOffCase):
    def test_attendance_is_not_asked_for(self) -> None:
        for name in ("attendance_settings", "student_groups", "attendance_records", "attendance_totals"):
            self.addCleanup(getattr(self.store, name).clear)
        base = f"/api/v1/attendance/{COLLEGE}"
        self.call("PUT", f"{base}/settings", self.admin, {"students": True})
        self.call("POST", f"{base}/groups", self.admin, {"name": "CSE 4A", "courses": [{"course": "Maths"}]})
        self.list_of("Maths,A101,Mon/Wed,09:00,10:00")
        self.assertEqual(len(self.call("GET", f"{base}/today", self.teacher, day=str(self.wednesday)).json()["classes"]), 1)
        self.off(self.wednesday)
        self.assertEqual(self.call("GET", f"{base}/today", self.teacher, day=str(self.wednesday)).json()["classes"], [])

    def test_a_connected_source_does_not_think_its_classes_are_gone(self) -> None:
        self.addCleanup(self.store.data_sources.clear)
        plan = {"what": "TIMETABLE", "first_day": str(self.monday), "last_day": str(self.monday + timedelta(days=13))}
        source = self.post(f"/api/v1/sources/{COLLEGE}/connect", self.admin, name="ERP", given={"kind": "CAMPUS_PROGRAM"}, plan=plan).json()["source"]["source_id"]
        lines = [{"line": 1, "course_code": "Maths", "room_code": "A101", "day": "Mon/Wed/Fri", "start_time": "09:00", "end_time": "10:00"}]

        def sent() -> str:
            with deps.persistence.change(self.store, COLLEGE):
                return deps.data_sources.received(COLLEGE, source, lines)["state"]

        self.assertEqual(sent(), "OK")
        self.off(self.monday, self.monday + timedelta(days=6), "Vacation")
        self.assertEqual(sent(), "OK")
        self.assertEqual(self.held(), [("Maths", 7), ("Maths", 9), ("Maths", 11)])


class TestCalendarFiles(CalendarCase):
    def test_a_series_makes_a_pause_and_a_single_event_does_not(self) -> None:
        series = self.event(f"DTSTART;TZID=Asia/Kolkata:{self.day(0)}T090000", "DURATION:PT1H", "RRULE:FREQ=WEEKLY;COUNT=3")
        single = self.event(f"DTSTART;TZID=Asia/Kolkata:{self.day(7)}T140000", "DURATION:PT1H", uid="u2", name="Open day")
        self.imported(series, single)
        off = self.post(DAYS, self.manager, first_day=str(self.monday + timedelta(days=7)), last_day=str(self.monday + timedelta(days=7)), name="Holi").json()
        self.assertEqual((off["classes"], self.times()), (1, ["0: 09:00-10:00", "7: 14:00-15:00", "14: 09:00-10:00"]))
        self.imported(series, single)  # the same calendar again
        self.assertEqual(self.times(), ["0: 09:00-10:00", "7: 14:00-15:00", "14: 09:00-10:00"])
        moved = self.event(f"DTSTART;TZID=Asia/Kolkata:{self.day(0)}T100000", "DURATION:PT1H", "RRULE:FREQ=WEEKLY;COUNT=3")
        self.imported(moved, single)
        self.assertEqual(self.times(), ["0: 10:00-11:00", "7: 14:00-15:00", "14: 10:00-11:00"])
        res = self.call("DELETE", f"{DAYS}/{off['day_off']['day_id']}", self.manager, tenant_id=COLLEGE).json()
        self.assertEqual((res["classes"], self.times()), (1, ["0: 10:00-11:00", "7: 10:00-11:00", "7: 14:00-15:00", "14: 10:00-11:00"]))
