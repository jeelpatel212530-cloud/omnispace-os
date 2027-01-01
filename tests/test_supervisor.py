"""Tasks of several steps: what is understood, that nothing changes before a yes, and that limits, cancelling and interruptions work."""

import json
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from backend import deps
from backend import supervisor as sv
from backend.core import iso_now, utc_now
from backend.local_llm import LocalModelError
from tests.campus_case import COLLEGE, CampusCase

BASE = f"/api/v1/tasks/{COLLEGE}"
NOW = datetime(2026, 12, 27, 10, tzinfo=timezone.utc)


class TestUnderstanding(unittest.TestCase):
    def test_the_commands_of_the_brief(self) -> None:
        for text, task in (
            ("Create a new academic building with five floors.", "BUILDING"), ("Allocate classrooms for 2,000 students.", "SEATS"),
            ("Generate next month's examination timetable.", "EXAMS"), ("Optimize classroom utilization.", "ROOMS"),
            ("Generate an institutional performance report.", "REPORT"), ("Plan the exams for March", "EXAMS"), ("please fix the double bookings", "ROOMS"),
            ("Design a hostel with 40 rooms", "BUILDING"), ("the dean wants numbers about our rooms on paper", "REPORT"), ("can u design a canteen building w/ 2 floors", "BUILDING"), ("We need a new clinic with three floors and a lift", "BUILDING"), ("we want a small workshop house with one floor and five studios", "BUILDING"),
        ):
            self.assertEqual(sv.recognised(text), task, text)

    def test_what_the_assistant_does_itself_stays_with_it(self) -> None:
        for text in ("Find available classrooms for tomorrow.", "Show students whose attendance is below 75%.", "Compare department-wise attendance.", "Book a room for 40 people tomorrow at 10",
                     "Report a broken projector in A101", "We need the numbers of the rooms in the building", "I want numbers for the doors of our rooms", "When is the exam timetable published?", "Do not create a new building with two floors", "Which building has five floors?",
                     "Assign a room for 30 students", "The exam plan is wrong", "Release A101", "Plan a party in the guest house with 20 rooms", "I need a seminar hall with rooms nearby", "How do I draw a house with two floors?"):
            self.assertEqual(sv.recognised(text), "", text)

    def test_a_building_in_another_language(self) -> None:
        for text in ("Zeichne ein Gebäude mit vier Stockwerken und 20 Räumen", "Dessine une résidence de deux étages", "Diseña una biblioteca con tres plantas", "दो मंज़िल का एक हॉस्टल डिज़ाइन करो", "ek hostel design karo jisme 30 rooms ho", "બે માળનું એક મકાન બનાવો"):
            self.assertTrue(sv._BUILDING_ABROAD.search(text), text)
        for text in ("Wie viele Etagen hat das Gebäude?", "¿Dónde está la biblioteca?", "Plane die Klausuren im März", "Raum H12 reservieren", "हॉस्टल में कितने कमरे हैं", "Réserve la salle 12 au premier étage"):
            self.assertFalse(sv._BUILDING_ABROAD.search(text), text)

    def test_a_report_in_another_language(self) -> None:
        for text in ("हमें कमरों के उपयोग की रिपोर्ट चाहिए", "Ich brauche einen Bericht über die Nutzung der Räume", "mujhe campus ki report chahiye", "Je voudrais un rapport sur les salles"):
            self.assertTrue(sv._REPORT_ABROAD.search(text) and not sv._TROUBLE.search(text), text)
        for text in ("A101 में पंखे की रिपोर्ट दो", "कमरों का बेहतर उपयोग करो", "Wir brauchen bessere Räume"):
            self.assertFalse(sv._REPORT_ABROAD.search(text), text)

    def test_periods(self) -> None:
        today = date(2026, 12, 27)
        for text, first, last in (
            ("next month", "2027-01-01", "2027-01-31"), ("in march", "2027-03-01", "2027-03-31"), ("next week", "2026-12-28", "2027-01-03"), ("this month", "2026-12-28", "2026-12-31"),
            ("from 2027-02-01 to 2027-02-12", "2027-02-01", "2027-02-12"), ("for february 2028", "2028-02-01", "2028-02-29"),
        ):
            self.assertEqual(sv.read_period(text, today), {"first_day": first, "last_day": last}, text)
        for text in ("soon", "in march 2020", "2027-02-31 to 2027-03-01"):
            self.assertEqual(sv.read_period(text, today), {}, text)

    def test_a_time_without_its_zero(self) -> None:
        for said, meant in (("9:00", "09:00"), ("9", "09:00"), ("14:30", "14:30"), ("09:15:00", "09:15")):
            self.assertEqual(sv.SeatArgs.model_validate({"students": 20, "day": "2027-04-12", "start": said, "end": "23:00"}).start.strftime("%H:%M"), meant)
        for said in ("25:00", "morning", ""):
            with self.assertRaises(ValueError):
                sv.SeatArgs.model_validate({"students": 20, "day": "2027-04-12", "start": said, "end": "23:00"})

    def test_the_length_of_exams_in_words(self) -> None:
        self.assertEqual(sv.read_args("EXAMS", "Make the exam plan from 2027-12-01 to 2027-12-10, two hours each", NOW)["minutes"], 120)

    def test_only_the_classes_with_a_problem_is_a_word_of_the_person(self) -> None:
        for text, trouble in (("Les cours sont dans des salles trop petites, corrigez cela", True), ("Many classes sit in rooms that are too big, please change that", False), ("Las clases están en aulas demasiado grandes, mejóralo", False),
                              ("Die Vorlesungen sollen in passendere Räume", False), ("कक्षाओं के लिए बेहतर कमरे चुनो", False), ("Please fix the double bookings", True), ("वर्ग छोटे कमरों में हैं", True)):
            self.assertEqual(bool(sv._TROUBLE.search(text) and not sv._TOO_BIG.search(text)), trouble, text)

    def test_times_in_other_languages(self) -> None:
        for text, times in (("Il faut des salles pour 95 étudiants le 2027-09-20 de 8h00 à 9h30", ["08:00", "09:30"]), ("am 2027-09-20 von 10:00 bis 11 Uhr", ["10:00", "11:00"]), ("95 students on 2027-09-20", [])):
            self.assertEqual(sv.times_in(text), times)

    def test_seats(self) -> None:
        self.assertEqual(sv.read_args("SEATS", "Allocate rooms for 2,000 students tomorrow from 10 am to 12 pm", NOW),
                         {"students": 2000, "day": "2026-12-28", "start": "10:00", "end": "12:00"})
        self.assertEqual(sv.read_args("SEATS", "Allocate classrooms for 2,000 students.", NOW), {"students": 2000})


class TaskCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        self.day = (utc_now() + timedelta(days=9)).date()

    def ok(self, method: str, rest: str, who: dict, body: dict | None = None) -> dict:
        res = self.call(method, BASE + rest, who, body)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def new(self, text: str = "", who: dict | None = None, **more) -> dict:
        return self.ok("POST", "", who or self.admin, {"text": text, "key": uuid.uuid4().hex, **more})

    def work(self, task: dict, who: dict | None = None) -> dict:
        """As the page does it."""
        for _ in range(30):
            if task["status"] not in ("QUEUED", "RUNNING"):
                return task
            taken = self.ok("POST", f"/{task['task_id']}/step", who or self.admin, {})
            task = self.ok("POST", f"/{task['task_id']}/step", who or self.admin, {"token": taken["token"]}) if "token" in taken else taken
        self.fail("It does not end")

    def seats(self, students: int = 150, who: dict | None = None) -> dict:
        return self.new(f"Allocate rooms for {students} students", who, args={"day": self.day.isoformat(), "start": "10:00", "end": "11:00"})

    def bookings(self) -> int:
        return sum(ev["tenant_id"] == COLLEGE and ev["status"] == "ACTIVE" for ev in self.store.schedules.values())


class TestTasks(TaskCase):
    def test_rooms_for_many_students_nothing_is_booked_before_the_yes(self) -> None:
        task = self.work(self.seats(), self.admin)
        self.assertEqual(task["status"], "NEEDS_YES", task)
        self.assertEqual(self.store.tasks[task["task_id"]]["state"]["chosen"], [
            {"space_id": "S102", "code": "S102", "seats": 120, "students": 120}, {"space_id": "A103", "code": "A103", "seats": 30, "students": 30}])
        self.assertEqual(self.bookings(), 0)
        done = self.ok("POST", f"/{task['task_id']}/yes", self.admin, {})
        self.assertEqual((done["status"], self.bookings()), ("DONE", 2))
        self.refused(self.call("POST", f"{BASE}/{task['task_id']}/yes", self.admin, {}), 409, "not waiting")  # pressed twice
        self.assertEqual(self.bookings(), 2)

    def test_a_no_keeps_everything_as_it_was(self) -> None:
        task = self.work(self.seats())
        self.assertEqual(self.ok("POST", f"/{task['task_id']}/no", self.admin, {})["status"], "DONE")
        self.assertEqual(self.bookings(), 0)

    def test_too_few_seats_is_said_and_not_made_up(self) -> None:
        task = self.work(self.seats(2000))
        self.assertEqual(task["status"], "FAILED")
        self.assertIn("330 seats", task["why"])
        self.assertIn("1,670 too few", task["why"])

    def test_a_room_that_was_taken_meanwhile_stops_the_booking_of_all(self) -> None:
        task = self.work(self.seats())
        res = self.post("/api/v1/scheduler/book", self.teacher, course_code="Chess", title="Chess", min_capacity=5, priority_weight=50, preferred_space_id="A103",
                        start_time=f"{self.day}T10:00", end_time=f"{self.day}T11:00")
        self.assertEqual(res.status_code, 200, res.text)
        self.refused(self.call("POST", f"{BASE}/{task['task_id']}/yes", self.admin, {}), 409, "A103 is taken")
        self.assertEqual(self.bookings(), 1)
        self.assertEqual(self.store.tasks[task["task_id"]]["status"], "NEEDS_YES")

    def test_a_room_that_is_closed_or_gone_stops_the_booking_in_plain_words(self) -> None:
        task = self.work(self.seats())
        room = self.store.tasks[task["task_id"]]["state"]["chosen"][0]
        with deps.persistence.change(self.store, COLLEGE):
            self.store.spaces[room["space_id"]]["status"] = "MAINTENANCE"
        self.refused(self.call("POST", f"{BASE}/{task['task_id']}/yes", self.admin, {}), 409, f"{room['code']} is closed")
        with deps.persistence.change(self.store, COLLEGE):
            del self.store.spaces[room["space_id"]]
        self.refused(self.call("POST", f"{BASE}/{task['task_id']}/yes", self.admin, {}), 409, f"{room['code']} is gone")
        self.assertEqual(self.bookings(), 0)

    def test_only_who_may_say_yes_or_began_it_can_say_no(self) -> None:
        task = self.work(self.new("Create a two-floor building called Maple House with 4 classrooms for 40 students on each floor"))
        self.assertNotIn(task["task_id"], [t["task_id"] for t in self.ok("GET", "", self.manager)["tasks"]])
        for word in ("yes", "no"):
            self.refused(self.call("POST", f"{BASE}/{task['task_id']}/{word}", self.manager, {}), 403)
        self.assertEqual(self.store.tasks[task["task_id"]]["status"], "NEEDS_YES")
        seats = self.work(self.seats())  # a manager may book rooms, so this one is theirs to answer too
        self.assertEqual(self.ok("POST", f"/{seats['task_id']}/no", self.manager, {})["status"], "DONE")

    def test_every_kind_of_admin_of_the_institution_may_use_tasks(self) -> None:
        for role in ("PLATFORM_ADMIN", "ON_PREM_ADMIN"):
            self.assertIn("tasks", deps.supervisor.overview(COLLEGE, role, "admin@example.com"))

    def test_what_is_missing_is_asked_for(self) -> None:
        task = self.new("Allocate classrooms for 60 students")
        self.assertEqual((task["status"], [a["name"] for a in task["asks"]], task["steps"]), ("ASKING", ["day", "start", "end"], []))
        again = self.ok("POST", f"/{task['task_id']}/answer", self.admin, {"args": {"day": "soon", "start": "10:00", "end": "11:00", "students": 5}})
        self.assertEqual([a["name"] for a in again["asks"]], ["day"])
        good = self.ok("POST", f"/{task['task_id']}/answer", self.admin, {"args": {"day": self.day.isoformat()}})
        self.assertEqual((good["status"], good["args"]["students"]), ("QUEUED", 60))  # what was not asked for cannot be slipped in

    def test_a_building(self) -> None:
        before = len(self.store.buildings)
        task = self.work(self.new("Create a two-floor building called Maple House with 4 classrooms for 40 students on each floor"))
        self.assertEqual((task["status"], len(self.store.buildings)), ("NEEDS_YES", before), task)
        done = self.ok("POST", f"/{task['task_id']}/yes", self.admin, {})
        self.assertEqual((done["status"], len(self.store.buildings)), ("DONE", before + 1), done)

    def test_a_plan_that_was_changed_after_the_check_is_not_put_into_effect(self) -> None:
        task = self.work(self.new("Create a two-floor building called Maple House with 4 classrooms for 40 students on each floor"))
        plan = self.store.building_plans[self.store.tasks[task["task_id"]]["state"]["plan_id"]]
        res = self.call("POST", f"/api/v1/building-plans/{COLLEGE}/{plan['plan_id']}/again", self.admin, {"version": plan["version"], "spec": {**plan["spec"], "floors": 1}})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(self.call("POST", f"{BASE}/{task['task_id']}/yes", self.admin, {}).status_code, 409)

    def test_exams_from_the_courses_of_the_groups(self) -> None:
        with patch.object(deps.exam_planner, "members", lambda _t: [{"email": "t@north.edu", "role": "INSTRUCTOR", "display_name": "T"}]):
            self.store.student_groups.update({
                g: {"group_id": g, "tenant_id": COLLEGE, "name": name, "count": n, "courses": [{"course": c, "teacher": ""} for c in courses]}
                for g, name, n, courses in (("g1", "4A", 40, ("Physics", "Algebra")), ("g2", "4B", 30, ("Physics",)), ("g3", "4C", 0, ("Botany",)))})
            self.addCleanup(self.store.student_groups.clear)
            task = self.work(self.new("Generate next month's examination timetable", self.manager), self.manager)
            self.assertEqual(task["status"], "NEEDS_YES", task)
            self.assertIn("2 exams for 2 groups", task["steps"][1]["text"])
            self.assertIn("4C", " ".join(task["steps"][1]["notes"]))
            self.assertEqual(self.bookings(), 0)
            self.refused(self.call("POST", f"{BASE}/{task['task_id']}/yes", self.manager, {}), 403)  # a manager plans, the admin publishes
            self.assertEqual(self.bookings(), 0)
            self.assertIn(task["task_id"], [t["task_id"] for t in self.ok("GET", "", self.admin)["tasks"]])
            self.assertEqual(self.ok("POST", f"/{task['task_id']}/yes", self.admin, {})["status"], "DONE")
        self.assertGreater(self.bookings(), 0)

    def test_exams_without_groups_say_what_is_missing(self) -> None:
        task = self.work(self.new("Generate next month's exam timetable"))
        self.assertEqual(task["status"], "FAILED")
        self.assertIn("does not know who writes which exam", task["why"])

    def test_rooms_for_the_timetable(self) -> None:
        then = self.days_from_now(2)
        moved = self.add_class("A103", then, then + 60, attendee_count=50)  # 30 seats
        first, last = ((utc_now() + timedelta(days=n)).date().isoformat() for n in (1, 5))
        task = self.work(self.new("Fix the room problems", args={"first_day": first, "last_day": last}))
        self.assertEqual(task["status"], "NEEDS_YES", task)
        self.assertEqual(self.store.schedules[moved]["space_id"], "A103")
        self.ok("POST", f"/{task['task_id']}/yes", self.admin, {})
        self.assertGreaterEqual(self.store.spaces[self.store.schedules[moved]["space_id"]]["capacity"], 50)

    def test_a_report_with_numbers_that_were_counted_twice(self) -> None:
        task = self.work(self.new("Generate an institutional performance report"))
        self.assertEqual(task["status"], "DONE", task)
        rows = dict(row for s in task["report"]["sections"] for row in s["rows"])
        self.assertEqual((rows["Rooms"], rows["Seats in rooms for teaching"]), ("5", "330"))
        self.assertNotIn("Attendance", [s["title"] for s in task["report"]["sections"]])  # switched off here


class TestControl(TaskCase):
    def test_the_same_key_is_the_same_task(self) -> None:
        body = {"text": "Generate an institutional performance report", "key": "a-key-of-the-page"}
        self.assertEqual(self.ok("POST", "", self.admin, body)["task_id"], self.ok("POST", "", self.admin, body)["task_id"])

    def test_a_step_is_done_once(self) -> None:
        task = self.new("Create a two-floor building with 4 classrooms on each floor")
        taken = self.ok("POST", f"/{task['task_id']}/step", self.admin, {})
        self.assertNotIn("token", self.ok("POST", f"/{task['task_id']}/step", self.admin, {}))  # another window
        for token in ("something else", taken["token"], taken["token"]):
            self.ok("POST", f"/{task['task_id']}/step", self.admin, {"token": token})
        self.assertEqual(sum(p["tenant_id"] == COLLEGE for p in self.store.building_plans.values()), 1)

    def test_an_interrupted_step_is_taken_again_but_not_for_ever(self) -> None:
        task = self.seats()
        for n in range(sv.TRIES):
            taken = self.ok("POST", f"/{task['task_id']}/step", self.admin, {})
            self.assertEqual(taken["steps"][0]["tries"], n + 1)
            with deps.persistence.change(self.store, COLLEGE):
                self.store.tasks[task["task_id"]]["steps"][0]["taken_at"] = (utc_now() - timedelta(minutes=5)).isoformat()
        ended = self.ok("POST", f"/{task['task_id']}/step", self.admin, {})
        self.assertEqual(ended["status"], "FAILED")
        self.assertIn("interrupted 3 times", ended["why"])

    def test_cancelled_in_the_middle_of_a_step(self) -> None:
        task = self.seats()
        taken = self.ok("POST", f"/{task['task_id']}/step", self.admin, {})
        self.assertEqual(self.ok("POST", f"/{task['task_id']}/cancel", self.admin, {})["status"], "CANCELLED")
        after = self.ok("POST", f"/{task['task_id']}/step", self.admin, {"token": taken["token"]})
        self.assertEqual((after["status"], after["steps"][0]["text"]), ("CANCELLED", None))

    def test_the_line(self) -> None:
        tasks = [self.seats() for _ in range(3)]
        for t in tasks[:2]:
            self.ok("POST", f"/{t['task_id']}/step", self.admin, {})
        third = self.ok("POST", f"/{tasks[2]['task_id']}/step", self.admin, {})
        self.assertEqual((third["status"], third["in_line"], "token" in third), ("QUEUED", 1, False))
        self.ok("POST", f"/{tasks[0]['task_id']}/cancel", self.admin, {})
        self.assertIn("token", self.ok("POST", f"/{tasks[2]['task_id']}/step", self.admin, {}))

    def test_a_task_that_uses_too_much_ends(self) -> None:
        with patch.object(sv, "MOST_SECONDS", -1.0):
            task = self.work(self.seats())
        self.assertEqual((task["status"], self.bookings()), ("FAILED", 0))
        self.assertIn("used up", task["why"])

    def test_who_may_what(self) -> None:
        task = self.seats(who=self.manager)
        for who in (self.teacher, self.student):
            self.assertEqual(self.call("GET", BASE, who).status_code, 403)
            self.assertEqual(self.call("POST", BASE, who, {"text": "Generate a campus report", "key": "0123456789"}).status_code, 403)
        self.refused(self.call("POST", f"{BASE}/{task['task_id']}/step", self.admin, {}), 403, "only the person who started")
        stranger = self.login("CENTRAL_ADMIN", next(t for t in self.store.organizations if t != COLLEGE))
        self.assertIn(self.call("GET", BASE, stranger).status_code, (403, 404))
        self.assertIn(self.call("POST", f"{BASE}/{task['task_id']}/cancel", stranger, {}).status_code, (403, 404))

    def test_every_tool_has_a_role_and_a_right_and_only_the_last_step_changes_something(self) -> None:
        for recipe in sv.RECIPES.values():
            kinds = [deps.supervisor.tools[t].kind for t in recipe.tools]
            self.assertNotIn(sv.CHANGE, kinds[:-1])
            if kinds[-1] == sv.CHANGE:
                self.assertEqual(kinds[-2], sv.CHECK)  # nobody is asked for a yes to something unchecked
        for tool in deps.supervisor.tools.values():
            self.assertIn(tool.role, sv.ROLES)
            self.assertIn(tool.right, sv.extra_rights.BY_KEY)


class TestModel(TaskCase):
    def ask(self, *answers) -> dict:
        said = iter(answers)
        self.seen: list = []

        def chat(messages, *_a, **_k):
            self.seen.append(messages)
            answer = next(said)
            if isinstance(answer, Exception):
                raise answer
            return {"content": answer if isinstance(answer, str) else json.dumps(answer)}

        models = SimpleNamespace(order=lambda _o: ["local"], one=lambda *_: [SimpleNamespace(name="test-model", chat=chat)] * 2, calls_left=lambda _o: 5)
        with patch.object(deps.supervisor, "models", models):
            return self.new("Bitte Räume für 90 Studierende am Montag")

    def test_another_language_and_numbers_that_were_made_up(self) -> None:
        good = self.ask({"task": "SEATS", "students": 90, "day": self.day.isoformat(), "start": "10:00", "end": "11:00"})
        self.assertEqual((good["status"], good["read_by"], good["used"]["model_calls"]), ("QUEUED", "test-model", 1))
        invented = self.ask({"task": "SEATS", "students": 900, "day": self.day.isoformat(), "start": "10:00", "end": "11:00"})
        self.assertEqual([a["name"] for a in invented["asks"]], ["students"])

    def test_a_model_can_only_fill_in_the_form(self) -> None:
        for answer in ({"task": "DELETE_EVERYTHING"}, {"task": "NONE"}, "I will book it now."):
            self.assertEqual(self.ask(answer, answer)["status"], "FAILED")
        odd = self.ask({"task": "REPORT", "tools": ["rooms.book"], "steps": [], "role": "MASTER_OWNER"})
        self.assertEqual(odd["args"], {})
        self.assertTrue(all(s["kind"] != "CHANGE" for s in odd["steps"]))

    def test_a_model_that_fails_or_talks_nonsense(self) -> None:
        self.assertEqual(self.ask(LocalModelError("down"), {"task": "REPORT"})["status"], "QUEUED")
        self.assertEqual(self.ask({"REPORT": "How well do we use our rooms?"})["status"], "QUEUED")  # the name around it, as larger models write it
        self.assertEqual(self.ask(LocalModelError("down"), LocalModelError("down"))["status"], "FAILED")
        self.assertIn("I can do these", self.ask("{not json", "[]")["why"])

    def test_personal_data_does_not_reach_it(self) -> None:
        with patch.object(sv, "recognised", lambda _t: ""):
            said = {"task": "NONE"}
            models = SimpleNamespace(order=lambda _o: ["local"], calls_left=lambda _o: 5, one=lambda *_: [SimpleNamespace(name="m", chat=lambda m, *_: self.seen.append(m) or {"content": json.dumps(said)})])
            self.seen = []
            with patch.object(deps.supervisor, "models", models):
                self.new("Call me at 9876543210 or write to somebody@example.com about a report")
        self.assertNotIn("9876543210", json.dumps(self.seen))
        self.assertNotIn("somebody@example.com", json.dumps(self.seen))


class TestAssistantOffers(TaskCase):
    def chat(self, who: dict, text: str) -> dict:
        res = self.post("/api/v1/copilot/chat", who, prompt=text)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_it_offers_and_does_not_begin(self) -> None:
        said = self.chat(self.admin, "Create a new academic building with five floors.")
        self.assertEqual(said["ui_action"], {"type": "start_task", "text": "Create a new academic building with five floors."})
        self.assertIn("ask you before", said["response"])
        self.assertFalse(any(t["tenant_id"] == COLLEGE for t in self.store.tasks.values()))
        self.assertIsNone(self.chat(self.student, "Create a new academic building with five floors.")["ui_action"])


class TestReportAndAttendance(TaskCase):
    def test_attendance_is_not_kept_in_a_task(self) -> None:
        compared = {"classes": 9, "percent": 81.5, "rows": [{"name": "Life sciences", "percent": 81.5, "classes": 9}]}
        with patch.object(deps.attendance, "settings", lambda _t: {"students": True, "staff": False}), patch.object(deps.attendance_trends, "compare", lambda *_a: compared):
            task = self.work(self.new("Generate a performance report"))
            self.assertIn(["Life sciences", "81.5% in 9 classes"], next(s for s in task["report"]["sections"] if s["title"] == "Attendance")["rows"])
        kept = json.dumps(self.store.tasks[task["task_id"]])
        self.assertNotIn("81.5", kept)
        self.assertNotIn("Life sciences", kept)
        self.assertLess(task["made_at"], iso_now())


if __name__ == "__main__":
    unittest.main()
