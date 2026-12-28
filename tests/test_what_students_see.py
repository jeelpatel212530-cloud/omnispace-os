"""Free text that staff write, in a repair or in the title of a booking, can name a person. Students and the tablets at the doors do not get it."""

import json
import unittest

from tests.campus_case import COLLEGE, CampusCase


class TestFreeText(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(self.store.work_orders.clear)
        res = self.post("/api/v1/work-orders/report", self.teacher, space_id="A103", description="Farida Q was sick here, call 9876543210")
        self.assertEqual(res.status_code, 200, res.text)
        self.add_class("A101", -10, 50, "Counselling Farida", created_by="teacher@north.example", title="Counselling Farida")
        self.add_class("A102", -10, 50, "Physics", created_by="admin@north.example", sync_source="timetable")

    def state(self, who: dict) -> str:
        res = self.call("GET", "/api/v1/state", who, tenant_id=COLLEGE)
        self.assertEqual(res.status_code, 200, res.text)
        return res.text

    def test_students_get_neither(self) -> None:
        text = self.state(self.student)
        for word in ("Farida", "9876543210", "Counselling"):
            self.assertNotIn(word, text)
        state = json.loads(text)
        [repair] = state["work_orders"]
        self.assertEqual((repair["space_code"], repair["status"], repair["description"]), ("A103", "OPEN", "Reported for repair"))
        self.assertEqual({ev["title"] for ev in state["schedules"]}, {"Booked", "Physics"})

    def test_staff_still_get_both(self) -> None:
        for who in (self.teacher, self.manager):
            text = self.state(who)
            self.assertIn("Farida Q was sick", text)
            self.assertIn("Counselling Farida", text)

    def test_the_timetable_page_and_the_assistant(self) -> None:
        res = self.call("GET", "/api/v1/scheduler/classes", self.student, tenant_id=COLLEGE, start_time=self.at(-60).isoformat(), end_time=self.at(60).isoformat())
        self.assertEqual(res.status_code, 200, res.text)
        self.assertNotIn("Farida", res.text)
        self.assertIn("Physics", res.text)
        for question in ("what is on in A101 today", "is A101 free now", "when is A101 free", "which classes are on now"):
            with self.subTest(question):
                self.assertNotIn("Farida", self.post("/api/v1/copilot/chat", self.student, prompt=question).text)
        self.assertIn("Farida", self.post("/api/v1/copilot/chat", self.teacher, prompt="what is on in A101 today").text)

    def test_the_news(self) -> None:
        start, end = self.at(60 * 24 * 3), self.at(60 * 24 * 3 + 60)
        res = self.post("/api/v1/scheduler/book", self.teacher, title="Counselling Farida", course_code="Counselling Farida", min_capacity=2, preferred_space_id="A103",
                        start_time=start.isoformat(), end_time=end.isoformat())
        self.assertEqual(res.status_code, 200, res.text)
        self.assertNotIn("Farida", self.state(self.student))
        self.assertIn("SCHEDULE_BOOKED", self.state(self.student))
        for who, there in ((self.student, False), (self.teacher, True)):
            res = self.call("GET", f"/api/v1/stream/{COLLEGE}", who, max_events=3)
            self.assertIn("SCHEDULE_BOOKED", res.text)
            self.assertEqual("Farida" in res.text, there)

    def test_the_tablet_at_the_door(self) -> None:
        for room in ("A101", "A103"):
            res = self.call("GET", f"/api/v1/kiosk/{COLLEGE}/{room}/status", self.student)
            self.assertEqual(res.status_code, 200, res.text)
            self.assertNotIn("Farida", res.text)
        self.assertEqual(len(res.json()["open_work_orders"]), 1)


if __name__ == "__main__":
    unittest.main()
