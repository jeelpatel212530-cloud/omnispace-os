"""Exam timetables: whatever the solver finds has to keep every rule, and nothing is in the timetable before it is published."""

import base64
from collections import defaultdict
from datetime import datetime, timedelta
from unittest import mock

from backend import deps
from backend.core import parse_iso
from tests.campus_case import COLLEGE
from tests.test_csv_timetable import IST, CsvCase

BASE = f"/api/v1/exams/{COLLEGE}"


def exam(code: str, groups, students: int = 30, minutes: int = 120, **more) -> dict:
    return {"code": code, "title": more.pop("title", f"Paper {code}"), "groups": groups if isinstance(groups, list) else [groups], "students": students, "minutes": minutes, **more}


class ExamCase(CsvCase):
    def setUp(self) -> None:
        super().setUp()
        self.sunday = self.monday + timedelta(days=6)

    def ask(self, method: str, path: str = "", who: dict | None = None, body: dict | None = None, status: int = 200):
        res = self.call(method, BASE + path, who or self.manager, body)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def plan(self, *exams: dict, days: int = 6, who: dict | None = None, status: int = 200, plan_id: str = "", **settings) -> dict:
        settings = {"sessions": ["10:00", "14:30"], "room_fill": 50, **settings}
        body = {"name": "Mid-semester exams", "first_day": str(self.monday), "last_day": str(self.monday + timedelta(days=days - 1)), "settings": settings, "exams": list(exams)}
        return self.ask("PUT" if plan_id else "POST", f"/plans/{plan_id}" if plan_id else "/plans", who, body, status)

    def solve(self, plan: dict, status: int = 200) -> dict:
        return self.ask("POST", f"/plans/{plan['plan_id']}/solve", status=status)

    def solved(self, *exams: dict, **how) -> dict:
        return self.solve(self.plan(*exams, **how))

    def publish(self, plan: dict, status: int = 200) -> dict:
        return self.ask("POST", f"/plans/{plan['plan_id']}/publish", status=status)

    def check(self, plan: dict, fill: int = 50, per_day: int = 1) -> list:
        """Every rule that a timetable of exams has to keep, looked at from outside."""
        sittings = plan["result"]["sittings"]
        self.assertEqual(sorted(s["exam_id"] for s in sittings), sorted(e["exam_id"] for e in plan["exams"]))
        rooms, groups, people = defaultdict(list), defaultdict(list), defaultdict(list)
        for s in sittings:
            when = parse_iso(s["start_time"]), parse_iso(s["end_time"])
            self.assertEqual(sum(r["students"] for r in s["rooms"]), s["students"])
            for r in s["rooms"]:
                self.assertGreater(r["students"], 0)
                self.assertLessEqual(r["students"], self.store.spaces[r["space_id"]]["capacity"] * fill // 100)
                rooms[r["space_id"]].append(when)
                for who in r["invigilators"]:
                    people[who].append(when)
            for g in s["groups"]:
                groups[g.lower()].append(when)
        for kind in (rooms, groups, people):
            for name, times in kind.items():
                times.sort()
                for (_, ends), (begins, _) in zip(times, times[1:], strict=False):
                    self.assertLessEqual(ends, begins, name)
        for name, times in groups.items():
            days = [t.astimezone(IST).date() for t, _ in times]
            self.assertLessEqual(max(map(days.count, days)), per_day, name)
        return sittings


class TestPlanning(ExamCase):
    def test_a_whole_department_keeps_every_rule(self) -> None:
        exams = [exam(f"{g}-{n}", g, 25 + n) for g in ("4A", "4B", "4C") for n in range(5)] + [exam("MATHS", ["4A", "4B", "4C"], 100)]
        plan = self.solved(*exams, days=6)
        sittings = self.check(plan)
        self.assertGreater(len(next(s for s in sittings if s["code"] == "MATHS")["rooms"]), 1)
        self.assertTrue(plan["result"]["best_possible"] is not None)

    def test_a_free_day_in_between_when_there_is_one(self) -> None:
        plan = self.solved(exam("A", "4A"), exam("B", "4A"), exam("C", "4A"), days=6)
        days = sorted(parse_iso(s["start_time"]).astimezone(IST).date() for s in self.check(plan))
        self.assertTrue(all(b - a >= timedelta(days=2) for a, b in zip(days, days[1:], strict=False)), days)
        self.assertFalse(any("in a row" in n for n in plan["result"]["notes"]))

    def test_a_group_is_the_same_however_it_is_written(self) -> None:
        plan = self.solved(exam("A", "CSE 4A"), exam("B", "cse-4a"), days=2)
        self.assertEqual(len({parse_iso(s["start_time"]).astimezone(IST).date() for s in plan["result"]["sittings"]}), 2)

    def test_no_exam_on_a_sunday_a_holiday_or_in_a_room_that_is_taken_or_closed(self) -> None:
        self.post("/api/v1/scheduler/days-off", self.manager, first_day=str(self.monday), last_day=str(self.monday), name="Uttarayan")
        self.add(f"Physics,S102,{self.monday + timedelta(days=1)},10:00,11:00", head="course_code,room_code,date,start_time,end_time,day")
        with deps.persistence.change(self.store, COLLEGE):
            self.store.spaces["A101"]["status"] = "MAINTENANCE"
        plan = self.solved(exam("BIG", "4A", 60, day=str(self.monday + timedelta(days=1))), exam("B", "4B"), days=7)
        for s in self.check(plan):
            start = parse_iso(s["start_time"]).astimezone(IST)
            self.assertNotIn(start.date(), (self.monday, self.sunday))
            self.assertNotIn("A101", [r["code"] for r in s["rooms"]])
            if start.date() == self.monday + timedelta(days=1) and start.hour == 10:
                self.assertNotIn("S102", [r["code"] for r in s["rooms"]])

    def test_a_chosen_day_is_kept(self) -> None:
        day = self.monday + timedelta(days=3)
        plan = self.solved(exam("A", "4A", day=str(day)), exam("B", "4A"))
        self.assertEqual(parse_iso(next(s for s in plan["result"]["sittings"] if s["code"] == "A")["start_time"]).astimezone(IST).date(), day)

    def test_it_says_what_is_in_the_way(self) -> None:
        for words, exams, how in (
            ("2 days", [exam(c, "4A") for c in "ABC"], {"days": 2}),
            ("places are free", [exam("A", "4A", 5000)], {}),
            ("not enough free rooms", [exam(f"X{n}", f"G{n}", 60) for n in range(7)], {"days": 1}),
        ):
            with self.subTest(words):
                plan = self.plan(*exams, **how)
                self.assertIn(words, self.solve(plan, 400)["detail"])
                self.assertEqual(self.ask("GET")["plans"][0]["status"], "DRAFT")

    def test_what_cannot_be_right_is_refused_when_it_is_saved(self) -> None:
        for words, bad, how in (
            ("which group", exam("A", []), {}), ("how many students", exam("A", "4A", 0), {}), ("15 minutes", exam("A", "4A", minutes=5), {}),
            ("starting times", exam("A", "4A", minutes=300), {}), ("starting times", exam("A", "4A"), {"sessions": ["25:00"]}),
            ("is not a teacher", exam("A", "4A"), {"invigilators": ["nobody@example.com"]}),
        ):
            with self.subTest(words):
                self.assertIn(words, self.plan(bad, status=400, **how)["detail"].lower())
        self.assertIn("twice", self.plan(exam("A", "4A"), exam("a", "4a"), status=400)["detail"])

    def test_invigilators_are_shared_fairly_and_never_while_they_teach(self) -> None:
        people = [{"email": f"t{n}@north.edu", "display_name": f"T{n}", "role": "INSTRUCTOR"} for n in range(4)]
        tuesday = self.monday + timedelta(days=1)
        with mock.patch.object(deps.exam_planner, "members", lambda _t: people), mock.patch.object(
            deps.exam_planner, "teachers_of", lambda _t: lambda ev: ["t0@north.edu"] if ev["course_or_dept_code"] == "Physics" else []
        ):
            self.add(f"Physics,S102,{tuesday},10:00,11:00", head="course_code,room_code,date,start_time,end_time,day")
            plan = self.solved(*(exam(f"X{n}", f"G{n}", 25, day=str(tuesday)) for n in range(4)), days=3, sessions=["10:00"], room_fill=100)
            self.check(plan, fill=100)
            on_duty = [w for s in plan["result"]["sittings"] for r in s["rooms"] for w in r["invigilators"]]
            self.assertEqual(sorted(on_duty), ["t1@north.edu", "t2@north.edu", "t3@north.edu"])
            self.assertEqual(plan["result"]["invigilators_missing"], 1)
            self.assertIn("1 invigilator is missing", " ".join(plan["result"]["notes"]))


class TestPublishing(ExamCase):
    def test_nothing_is_in_the_timetable_before_it_is_published_and_it_can_be_taken_back(self) -> None:
        plan = self.solved(exam("A", "4A"), exam("B", "4B", 90))
        self.assertEqual(self.rows(), [])
        done = self.publish(plan)
        self.assertEqual(done["exams"], 2)
        rows = [ev for ev in self.rows() if ev["status"] == "ACTIVE"]
        self.assertEqual(len(rows), done["bookings"])
        self.assertTrue(all("exam" in ev["title"].lower() and ev["priority_weight"] == 100 for ev in rows))
        self.plan(exam("C", "4C"), plan_id=plan["plan_id"], status=409)
        self.ask("DELETE", f"/plans/{plan['plan_id']}", status=409)
        self.assertEqual(self.ask("POST", f"/plans/{plan['plan_id']}/withdraw")["bookings"], done["bookings"])
        self.assertEqual([ev for ev in self.rows() if ev["status"] == "ACTIVE"], [])
        self.publish(self.solve(plan))
        self.assertEqual(len([ev for ev in self.rows() if ev["status"] == "ACTIVE"]), done["bookings"])

    def test_a_room_that_was_booked_meanwhile_stops_it_completely(self) -> None:
        plan = self.solved(exam("A", "4A"), exam("B", "4B"))
        first = plan["result"]["sittings"][0]
        start = parse_iso(first["start_time"]).astimezone(IST)
        self.add(f"Physics,{first['rooms'][0]['code']},{start.date()},{start:%H:%M},{start + timedelta(hours=1):%H:%M}", head="course_code,room_code,date,start_time,end_time,day")
        self.assertIn("taken by Physics", self.publish(plan, 409)["detail"])
        self.assertEqual(len(self.rows()), 1)
        self.publish(self.solve(plan))

    def test_everybody_sees_published_exams_and_only_planners_the_rest(self) -> None:
        plan = self.solved(exam("A", "4A"))
        self.assertEqual(self.ask("GET", who=self.student)["plans"], [])
        self.publish(plan)
        seen = self.ask("GET", who=self.student)
        self.assertEqual([s["code"] for s in seen["plans"][0]["result"]["sittings"]], ["A"])
        self.assertNotIn("invigilators", str(seen))
        self.assertNotIn("exams", seen["plans"][0])
        for who in (self.student, self.teacher):
            for method, path in (("POST", f"/plans/{plan['plan_id']}/solve"), ("POST", f"/plans/{plan['plan_id']}/withdraw"), ("DELETE", f"/plans/{plan['plan_id']}"), ("GET", f"/plans/{plan['plan_id']}/plan.csv")):
                self.ask(method, path, who, status=403)
            self.plan(exam("A", "4A"), who=who, status=403)

    def test_another_institution_cannot_reach_a_plan(self) -> None:
        plan = self.solved(exam("A", "4A"))
        stranger = self.login("CENTRAL_ADMIN", "apex-coaching")
        self.ask("GET", who=stranger, status=403)
        res = self.call("POST", f"/api/v1/exams/apex-coaching/plans/{plan['plan_id']}/solve", stranger)
        self.assertEqual(res.status_code, 404)

    def test_the_list_as_a_file(self) -> None:
        plan = self.solved(exam("=1+1", "4A", title="Maths"))
        res = self.call("GET", f"{BASE}/plans/{plan['plan_id']}/plan.csv", self.manager)
        self.assertEqual(res.status_code, 200)
        self.assertIn("'=1+1,Maths,4A", res.text)


class TestReadingAFile(ExamCase):
    def test_a_usual_list(self) -> None:
        text = "Subject Code,Subject Name,Class,No. of Students,Duration\nCS401,Compilers,\"4A, 4B\",112,3 hours\nCS402,Networks,4A,56,90 min\n,,4C,1,\n"
        found = self.ask("POST", "/read-file", body={"file_name": "exams.csv", "file_base64": base64.b64encode(text.encode()).decode()})
        self.assertEqual([(e["code"], e["title"], e["groups"], e["students"], e["minutes"]) for e in found["exams"]],
                         [("CS401", "Compilers", ["4A", "4B"], 112, 180), ("CS402", "Networks", ["4A"], 56, 90)])
        self.assertEqual(len(found["left_out"]), 1)

    def test_something_else(self) -> None:
        self.ask("POST", "/read-file", body={"file_name": "x.csv", "file_base64": base64.b64encode(b"a,b\n1,2\n").decode()}, status=400)
        self.ask("POST", "/read-file", body={"file_name": "x.csv", "file_base64": "%%%"}, status=400)


class TestTimeOfDay(ExamCase):
    def test_nothing_is_planned_into_the_past(self) -> None:
        plan = self.plan(exam("A", "4A"))
        with mock.patch("backend.exams.utc_now", lambda: datetime.combine(self.monday, datetime.min.time(), IST) + timedelta(days=30)):
            self.assertIn("every day is over", self.solve(plan, 400)["detail"])
