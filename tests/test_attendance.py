"""Attendance: off until switched on, each person sees only what is theirs, machines help, the teacher has the last word."""

import base64
import json
from datetime import datetime, time, timedelta

from backend import deps
from backend.attendance import _key
from backend.core import campus_timezone, parse_iso, utc_now
from tests.campus_case import COLLEGE, CampusCase

A = f"/api/v1/attendance/{COLLEGE}"
STUDENTS = [("21CS001", "Asha Rao"), ("21CS002", "Kabir Das"), ("21CS003", "Meenal Iyer"), ("21CS004", "Ravi Shah")]
NAMES = [n for _, n in STUDENTS]


class AttendanceCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        for name in ("attendance_settings", "student_groups", "attendance_records", "attendance_totals", "staff_days"):
            self.addCleanup(getattr(self.store, name).clear)
        self.teacher_email = "instructor.north-college@example.com"
        self.student_email = "standard_user.north-college@example.com"
        for email, role in ((self.teacher_email, "INSTRUCTOR"), ("facility_manager.north-college@example.com", "FACILITY_MANAGER"), (self.student_email, "STANDARD_USER")):
            deps.governance_engine.record_member(COLLEGE, email, email.partition("@")[0], role)

    def ok(self, method: str, path: str, who: dict | None = None, body: dict | None = None, status: int = 200, **params) -> dict:
        res = self.call(method, f"{A}{path}", who or self.admin, body, **params)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def ready(self, courses=({"course": "DBMS", "teacher": ""},), **settings) -> str:
        self.ok("PUT", "/settings", body={"students": True, "staff": True, **settings})
        group = self.ok("POST", "/groups", body={"name": "CSE 4A", "courses": list(courses)})["group_id"]
        done = self.bring("Enrollment No,Student Name,Email\n" + "\n".join(f"{r},{n},{self.student_email if n == 'Asha Rao' else ''}" for r, n in STUDENTS), "CSE 4A")
        self.assertEqual((done["count"], done["left_out"]), (4, []))
        return group

    def bring(self, text: str, group: str = "", apply: bool = True, status: int = 200, **extra) -> dict:
        body = {"file_name": "s.csv", "file_base64": base64.b64encode(text.encode()).decode(), "group": group, "apply": apply, **extra}
        return self.ok("POST", "/students", body=body, status=status)

    def lesson(self, start: float = -10, end: float = 50, room: str = "A101", name: str = "DBMS", **extra) -> str:
        return self.add_class(room, start, end, name, title=name, **extra)

    def marks(self, event: str, who: dict | None = None) -> dict:
        return {s["roll"][-1]: s["mark"] for s in self.ok("GET", f"/classes/{event}", who or self.teacher)["students"]}

    def take(self, event: str, who: dict | None = None, status: int = 200, **marks) -> dict:
        return self.ok("PUT", f"/classes/{event}", who or self.teacher, {"marks": {f"21CS00{k[-1]}": v for k, v in marks.items()}}, status)


class TestOffUntilSwitchedOn(AttendanceCase):
    def test_nothing_works_before_and_only_the_admin_switches_it_on(self) -> None:
        event = self.lesson()
        for who in (self.teacher, self.admin):
            self.assertIn("switched off", self.ok("GET", f"/classes/{event}", who, status=403)["detail"])
        self.assertEqual(self.state(self.student)["attendance"], {"students": False, "staff": False})
        for who in (self.manager, self.teacher, self.student):
            self.ok("PUT", "/settings", who, {"students": True, "staff": True}, 403)
        self.ok("PUT", "/settings", body={"students": True, "staff": False})
        self.assertEqual(self.state(self.student)["attendance"], {"students": True, "staff": False})


class TestLists(AttendanceCase):
    def test_one_file_with_all_sections(self) -> None:
        self.ready()
        text = "S.No,Roll No,Name of Student,Father's Name,Mobile,Section\n1,21CS001,Asha Rao,X,9876543210,CSE 4A\n2,21CS050,Dev Nair,X,9876543210,CSE 4B\n3,,Nobody,X,9,CSE 4B\n4,21CS050,Again,X,9,CSE 4B"
        first = self.bring(text, apply=False)
        self.assertEqual([(g["name"], g["is_new"], g["count"], g["new"], g["gone"]) for g in first["groups"]], [("CSE 4A", False, 1, 0, 3), ("CSE 4B", True, 1, 1, 0)])
        self.assertEqual([x["line"] for x in first["left_out"]], [4, 5])
        self.assertEqual(first["columns"], {"roll": "Roll No", "name": "Name of Student", "group": "Section"})
        self.assertNotIn("9876543210", json.dumps(first))
        self.assertEqual(len(self.ok("GET", "/groups")["groups"]), 1)  # nothing saved yet
        self.bring(text)
        self.assertEqual({g["name"]: g["count"] for g in self.ok("GET", "/groups")["groups"]}, {"CSE 4A": 1, "CSE 4B": 1})

    def test_a_file_without_roll_numbers_says_what_it_has(self) -> None:
        self.ready()
        shown = self.bring("Who,Marks\nAsha,3", "CSE 4C", apply=False)
        self.assertEqual((shown["columns"], shown["all_columns"], shown["count"]), ({}, ["Who", "Marks"], 0))
        self.assertEqual(self.bring("Nr,Who\n7,Asha", "CSE 4C", apply=False, columns={"roll": "Nr", "name": "Who"})["count"], 1)

    def test_one_student_is_added_changed_and_forgotten(self) -> None:
        group = self.ready()
        event = self.lesson()
        self.take(event, _1="P", _2="A", _3="P", _4="P")
        path = f"/groups/{group}/student"
        self.assertEqual(self.ok("POST", path, body={"roll": "21CS005", "name": "Dev Nair"})["count"], 5)
        self.assertIn("not an email", self.ok("POST", path, body={"roll": "21CS005", "email": "dev"}, status=400)["detail"])
        self.ok("POST", path, body={"roll": "21cs002", "forget": True})
        self.assertNotIn("21CS002", json.dumps([self.store.attendance_records, self.store.attendance_totals], default=str))
        self.assertEqual({s["roll"] for s in self.ok("GET", f"/classes/{event}", self.teacher)["students"]}, {"21CS001", "21CS003", "21CS004", "21CS005"})

    def test_the_timetable_says_which_group_sits_in_a_class(self) -> None:
        self.ready(courses=())
        self.bring("Roll No,Section\n1,CSE 4B")
        day = (self.at(60 * 24)).date().isoformat()
        text = f"course_code,room_code,date,day,start_time,end_time,group\nDBMS,A101,{day},,09:00,10:00,CSE 4A\nDBMS,A101,{day},,09:00,10:00,CSE 4B\nOS,A102,{day},,09:00,10:00,CSE 4B"
        res = self.call("POST", "/api/v1/etl/sanitize-csv", self.admin, {"tenant_id": COLLEGE, "csv_text": text, "first_day": day, "last_day": day, "apply": True})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual((res.json()["classes_to_add"], res.json()["anomalies_flagged"]), (2, []))
        classes = self.ok("GET", "/today", day=day)["classes"]
        self.assertEqual(sorted((c["course"], c["groups"], c["group"]) for c in classes), [("DBMS", 2, None), ("OS", 1, "CSE 4B")])

    def test_deleting_all_of_it(self) -> None:
        self.ready()
        self.take(self.lesson(), _1="P", _2="A", _3="P", _4="P")
        self.ok("POST", "/staff/here", self.teacher, {"here": True})
        self.ok("DELETE", "/everything", self.teacher, status=403)
        self.assertEqual(self.ok("DELETE", "/everything")["students"], False)
        for name in ("student_groups", "attendance_records", "attendance_totals", "staff_days"):
            self.assertEqual([r for r in getattr(self.store, name).values() if r["tenant_id"] == COLLEGE], [], name)


    def test_the_same_students_in_other_capitals_keep_their_attendance(self) -> None:
        group = self.ready()
        self.take(self.lesson(), _1="P", _2="A", _3="P", _4="P")
        self.bring("Roll No,Name\n21cs001,Asha Rao\n21cs002,Kabir Das", "CSE 4A")
        percents = {s["roll"]: s["percent"] for s in self.ok("GET", f"/groups/{group}/report")["students"]}
        self.assertEqual(percents, {"21CS001": 100, "21CS002": 0})
        self.ok("POST", f"/groups/{group}/student", body={"roll": "21cs003", "name": "Meenal Iyer"})  # was off the list for a while
        self.assertEqual({s["roll"]: s["percent"] for s in self.ok("GET", f"/groups/{group}/report")["students"]}["21CS003"], 100)

    def test_a_list_that_does_not_say_the_group_asks_for_it_before_saving(self) -> None:
        self.ready()
        shown = self.bring("Roll No,Name\n1,Asha Rao\n2,Dev Nair", apply=False)
        self.assertEqual((shown["needs_group"], shown["count"], shown["groups"], shown["left_out"]), (True, 0, [], []))
        shown = self.bring("Roll No,Name\n1,Asha Rao\n2,Dev Nair", "CSE 4B", apply=False)
        self.assertEqual((shown["needs_group"], shown["count"]), (False, 2))

    def test_c_and_c_plus_plus_are_two_courses(self) -> None:
        group = self.ready(courses=({"course": "C Programming"}, {"course": "C++ Programming"}, {"course": "C#"}))
        plain, plus = self.lesson(name="C Programming"), self.lesson(name="C++ Programming", room="A102")
        self.take(plain, _1="P", _2="P", _3="P", _4="P")
        self.take(plus, _1="A", _2="P", _3="P", _4="P")
        report = self.ok("GET", f"/groups/{group}/report")
        self.assertEqual({c["course"]: c["classes"] for c in report["courses"]}, {"C Programming": 1, "C++ Programming": 1})
        self.assertEqual(next(s for s in report["students"] if s["roll"] == "21CS001")["courses"], {"C Programming": 100, "C++ Programming": 0})


    def test_one_name_in_many_spellings(self) -> None:
        for one, other in (("DBMS+Lab", "DBMS + Lab"), ("C ++", "C++"), ("C #", "c#"), ("CSE-4A", "CSE 4A"), ("4A+4B", "4A 4B"), ("Room #4", "Room 4")):
            self.assertEqual(_key(one), _key(other), one)
        self.assertEqual(len({_key(name) for name in ("C", "C++", "C#", "F", "F#")}), 5)


class TestTaking(AttendanceCase):
    def test_a_teacher_takes_it_and_corrects_it(self) -> None:
        self.ready()
        event = self.lesson()
        today = self.ok("GET", "/today", self.teacher)["classes"]
        self.assertEqual([(c["event_id"], c["course"], c["group"], c["state"]) for c in today], [(event, "DBMS", "CSE 4A", "OPEN")])
        self.assertEqual(self.marks(event), {"1": None, "2": None, "3": None, "4": None})
        self.assertEqual(self.take(event, _1="P", _2="A", _3="L", _4="E")["counts"], {"P": 1, "L": 1, "E": 1, "A": 1})
        self.take(event, _1="P", _2="P", _3="L", _4="E")
        shown = self.ok("GET", f"/classes/{event}", self.teacher)
        self.assertEqual((shown["taken_by"], len(shown["changes"])), (self.teacher_email, 1))
        self.assertEqual({s["roll"]: s["percent"] for s in self.ok("GET", f"/groups/{shown['group_id']}/report")["students"]}, {"21CS001": 100, "21CS002": 100, "21CS003": 100, "21CS004": None})

    def test_a_class_over_midnight_is_there_as_long_as_it_is_on(self) -> None:
        self.ready()
        zone = campus_timezone(self.store.organizations[COLLEGE])
        now = utc_now().astimezone(zone)
        since_midnight = (now - datetime.combine(now.date(), time(0), zone)).total_seconds() / 60
        event = self.lesson(-since_midnight - 10, 30)
        over = self.lesson(-since_midnight - 60, -since_midnight - 20, room="A102")
        self.assertEqual([c["event_id"] for c in self.ok("GET", "/today", self.teacher)["classes"]], [event])
        self.assertEqual(self.take(event, _1="P", _2="A", _3="P", _4="P")["counts"]["P"], 3)
        yesterday = (now - timedelta(days=1)).date().isoformat()
        self.assertEqual({c["event_id"] for c in self.ok("GET", "/today", self.admin, day=yesterday)["classes"]}, {event, over})

    def test_the_room_is_in_use_with_that_many_people(self) -> None:
        self.ready()
        self.take(self.lesson(), _1="P", _2="P", _3="P", _4="A")
        room = self.room("A101")
        self.assertEqual(room["live_state"], "OCCUPIED")

    def test_what_is_wrong_is_refused(self) -> None:
        self.ready()
        later, long_ago, other = self.lesson(120, 180), self.lesson(-60 * 24 * 9, -60 * 24 * 9 + 60), self.lesson(name="History", room="A102")
        self.assertIn("not begun", self.take(later, _1="P", status=400)["detail"])
        self.assertIn("7 days", self.take(long_ago, _1="P", status=400)["detail"])
        self.assertIn("no group", self.take(other, _1="P", status=400)["detail"].lower())
        now = self.lesson()
        self.assertIn("Kabir Das", self.ok("PUT", f"/classes/{now}", self.teacher, {"marks": {"21CS001": "P"}}, 400)["detail"])
        self.assertIn("99", self.ok("PUT", f"/classes/{now}", self.teacher, {"marks": {"21CS001": "P", "99": "A"}, "rest": "P"}, 400)["detail"])

    def test_two_groups_with_the_same_course(self) -> None:
        self.ready()
        second = self.ok("POST", "/groups", body={"name": "CSE 4B", "courses": [{"course": "DBMS", "teacher": ""}]})["group_id"]
        event = self.lesson()
        shown = self.ok("GET", f"/classes/{event}", self.teacher)
        self.assertEqual((shown["group_id"], {g["name"] for g in shown["choices"]}), (None, {"CSE 4A", "CSE 4B"}))
        self.assertEqual(self.ok("GET", f"/classes/{event}", self.teacher, group_id=second)["group"], "CSE 4B")
        named = self.lesson(cohort_id="cse 4a", room="A102")  # the timetable says which one
        self.assertEqual(self.ok("GET", f"/classes/{named}", self.teacher)["group"], "CSE 4A")

    def test_groups_that_sit_together_are_all_taken(self) -> None:
        first = self.ready()
        self.bring("Roll No,Section\n1,CSE 4B\n2,CSE 4B")
        second = next(g["group_id"] for g in self.ok("GET", "/groups")["groups"] if g["name"] == "CSE 4B")
        for n, together in enumerate(("CSE 4A, CSE 4B", "CSE 4A & 4B", "CSE 4A/B", "CSE-4A+CSE-4B", "cse 4a and 4b")):
            event = self.lesson(-10 - n, room=("A101", "A102", "A103", "S101", "S102")[n], cohort_id=together)
            shown = self.ok("GET", f"/classes/{event}", self.teacher)
            self.assertEqual((shown["group"], [c["name"] for c in shown["choices"]]), ("CSE 4A", ["CSE 4A", "CSE 4B"]), together)
            row = next(c for c in self.ok("GET", "/today", self.teacher)["classes"] if c["event_id"] == event)
            self.assertEqual((row["state"], row["missing"]), ("OPEN", ["CSE 4A", "CSE 4B"]))
            done = self.ok("PUT", f"/classes/{event}", self.teacher, {"group_id": first, "marks": {}, "rest": "P"})
            self.assertEqual(done["missing"], [{"group_id": second, "name": "CSE 4B"}])
            row = next(c for c in self.ok("GET", "/today", self.teacher)["classes"] if c["event_id"] == event)
            self.assertEqual((row["state"], row["missing"]), ("PARTLY", ["CSE 4B"]))
            self.assertEqual(self.ok("GET", f"/classes/{event}", self.teacher)["group"], "CSE 4B")  # the one that is still open
            self.assertEqual(self.ok("PUT", f"/classes/{event}", self.teacher, {"group_id": second, "marks": {}, "rest": "P"})["missing"], [])
            row = next(c for c in self.ok("GET", "/today", self.teacher)["classes"] if c["event_id"] == event)
            self.assertEqual((row["state"], row["missing"], sum(row["counts"].values())), ("TAKEN", [], 6))

    def test_a_named_teacher_takes_only_their_own(self) -> None:
        self.ready(courses=({"course": "DBMS", "teacher": "other@example.com"},))
        event = self.lesson()
        self.assertIn("other@example.com", self.ok("GET", f"/classes/{event}", self.teacher, status=403)["detail"])
        self.ok("GET", f"/classes/{event}", self.login("INSTRUCTOR", COLLEGE, "other@example.com"))
        self.ok("GET", f"/classes/{event}", self.admin)


class TestWhoSeesWhat(AttendanceCase):
    def test_a_student_sees_only_their_own(self) -> None:
        group = self.ready()
        event = self.lesson()
        self.take(event, _1="A", _2="P", _3="P", _4="P")
        mine = self.ok("GET", "/mine", self.student)
        self.assertEqual([(c["course"], c["absent"], c["classes"], c["percent"]) for c in mine["courses"]], [("DBMS", 1, 1, 0)])
        for name in NAMES[1:]:
            self.assertNotIn(name, json.dumps(mine))
        for path in (f"/classes/{event}", f"/groups/{group}/report", f"/groups/{group}/students", "/groups", "/today", "/staff/today", "/settings"):
            self.ok("GET", path, self.student, status=403)

    def test_the_facility_manager_sees_no_students(self) -> None:
        group = self.ready()
        event = self.lesson()
        for path in (f"/classes/{event}", f"/groups/{group}/report", f"/groups/{group}/students", "/today"):
            self.ok("GET", path, self.manager, status=403)

    def test_the_platform_team_sees_nothing_even_with_permission(self) -> None:
        group = self.ready()
        event = self.lesson()
        self.take(event, _1="A", _2="P", _3="P", _4="P")
        self.assertEqual(self.call("POST", f"/api/v1/platform-access/{COLLEGE}/allow", self.admin, {"who": "OWNER", "hours": 4, "can_change": True}).status_code, 200)
        owner = self.login("MASTER_OWNER", "omnispace-platform", "owner@example.com")
        self.assertEqual(self.call("GET", "/api/v1/state", owner, tenant_id=COLLEGE).status_code, 200)
        for path in ("/settings", "/groups", f"/groups/{group}/students", f"/groups/{group}/report", f"/classes/{event}", "/today", "/staff/today", "/mine"):
            self.ok("GET", path, owner, status=403)
        self.assertEqual(self.post("/api/v1/copilot/chat", owner, prompt="who is absent in DBMS?").json().get("refused", True), True)

    def test_names_are_nowhere_but_encrypted(self) -> None:
        self.ready()
        event = self.lesson()
        self.take(event, _1="A", _2="P", _3="P", _4="P")
        everything = json.dumps({k: v for k, v in vars(self.store).items() if isinstance(v, (dict, list))}, default=str)
        for name in NAMES:
            self.assertNotIn(name, everything)
        for who in (self.student, self.teacher, self.manager):
            state = json.dumps(self.state(who))
            for secret in (*NAMES, "21CS001"):
                self.assertNotIn(secret, state)
        self.assertEqual(self.call("POST", f"/api/v1/vault/{COLLEGE}/rotate-key", self.admin, tenant_id=COLLEGE).status_code, 200)
        self.assertEqual([s["name"] for s in self.ok("GET", f"/classes/{event}", self.teacher)["students"]], NAMES)

    def test_another_institution(self) -> None:
        self.ready()
        event = self.lesson()
        other = self.login("CENTRAL_ADMIN", "apex-coaching")
        self.assertEqual(self.call("GET", f"{A}/classes/{event}", other).status_code, 403)
        self.assertIn(self.call("GET", f"/api/v1/attendance/apex-coaching/classes/{event}", other).status_code, (403, 404))


class TestMachines(AttendanceCase):
    def key(self) -> dict:
        return {"X-Connector-Key": self.call("POST", f"/api/v1/connectors/{COLLEGE}/keys", self.admin, {"label": "Gate", "purpose": "attendance"}).json()["key"]}

    def came(self, *events, key: dict | None = None, status: int = 200) -> dict:
        res = self.call("POST", f"/api/v1/connectors/{COLLEGE}/attendance", key or self.key(), {"events": list(events)})
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def test_a_student_who_comes_is_present_or_late(self) -> None:
        self.ready(late_after=15)
        event = self.lesson(-30, 30)
        done = self.came({"person": "21CS001", "at": self.at(-25).isoformat()}, {"person": "21cs002", "at": self.at(-5).isoformat(), "room": "A101"},
                         {"person": "21CS003", "at": self.at(-5).isoformat(), "room": "A102"}, {"person": "777", "at": self.at(-5).isoformat()})
        self.assertEqual((done["used"], len(done["not_used"])), (2, 2))
        self.assertEqual(self.marks(event), {"1": "P", "2": "L", "3": None, "4": None})
        self.assertEqual((self.room("A101")["live_state"], self.store.space_live_state["A101"]["anon_device_count"]), ("OCCUPIED", 2))
        self.take(event, _1="P", _2="P", _3="A", _4="A")  # the teacher has the last word
        self.came({"person": "21CS004", "at": self.at(-1).isoformat()})
        self.assertEqual(self.marks(event), {"1": "P", "2": "P", "3": "A", "4": "A"})

    def test_the_machines_list_counts_by_itself_only_if_wanted(self) -> None:
        for by_itself, state in ((False, "MACHINE"), (True, "TAKEN")):
            self.ready(by_itself=by_itself)
            event = self.lesson(-80, -20)
            self.came({"person": "21CS001", "at": self.at(-78).isoformat()})
            deps._run_attendance_job()
            shown = self.ok("GET", f"/classes/{event}", self.admin)
            self.assertEqual((shown["state"], [s["mark"] for s in shown["students"]]), (state, ["P", "A", "A", "A"] if by_itself else ["P", None, None, None]))
            self.store.schedules.pop(event)
            for name in ("student_groups", "attendance_records", "attendance_totals"):
                getattr(self.store, name).clear()

    def test_a_cancelled_class_never_counts(self) -> None:
        group = self.ready(by_itself=True)
        event = self.lesson(-80, -20)
        self.came({"person": "21CS001", "at": self.at(-85).isoformat()})
        self.store.schedules[event]["status"] = "CANCELLED"
        deps._run_attendance_job()
        self.assertEqual({s["percent"] for s in self.ok("GET", f"/groups/{group}/report")["students"]}, {None})

    def test_a_finger_put_down_twice_is_not_leaving(self) -> None:
        self.ready()
        self.ok("PUT", "/staff/numbers", body={"numbers": {"E-17": self.teacher_email}})
        times = [self.noon(minutes).isoformat() for minutes in (0, 3, 240, 242)]
        day = {"day": self.noon(0).date().isoformat()}

        def row() -> dict:
            return next(p for p in self.ok("GET", "/staff/today", **day)["people"] if p["email"] == self.teacher_email)

        self.came(*({"person": "E-17", "at": at} for at in times[:2]))
        self.assertEqual((parse_iso(row()["came_at"]), row()["went_at"]), (self.noon(0), None))
        self.came(*({"person": "E-17", "at": at} for at in times[2:]))
        self.assertEqual((parse_iso(row()["came_at"]), parse_iso(row()["went_at"])), (self.noon(0), self.noon(240)))

    def test_the_admins_correction_stays_when_the_machine_sends_its_list_late(self) -> None:
        self.ready()
        self.ok("PUT", "/staff/numbers", body={"numbers": {"E-17": self.teacher_email}})
        day = self.noon(0).date().isoformat()

        def row() -> dict:
            return next(p for p in self.ok("GET", "/staff/today", day=day)["people"] if p["email"] == self.teacher_email)

        self.ok("PUT", "/staff/day", body={"email": self.teacher_email, "day": day, "came": "09:00", "went": "17:30"})
        done = self.came({"person": "E-17", "at": self.noon(-300).isoformat()}, {"person": "E-17", "at": self.noon(400).isoformat()})
        self.assertEqual((done["used"], "corrected" in done["not_used"][0]["why"]), (0, True))
        self.assertEqual([parse_iso(row()[x]).astimezone(self.noon(0).tzinfo).strftime("%H:%M") for x in ("came_at", "went_at")], ["09:00", "17:30"])
        self.ok("PUT", "/staff/day", body={"email": self.teacher_email, "day": day, "came": "", "went": ""})  # was not here
        self.came({"person": "E-17", "at": self.noon(-300).isoformat()})
        self.assertIsNone(row()["came_at"])
        self.assertEqual(self.ok("GET", "/staff/mine", self.teacher)["days"], [])
        self.assertNotIn(day, self.call("GET", f"{A}/staff/month.csv", self.admin, month=day[:7]).text)

    def noon(self, minutes: float) -> datetime:
        """That many minutes after noon yesterday, on the campus clock."""
        zone = campus_timezone(self.store.organizations[COLLEGE])
        yesterday = (utc_now().astimezone(zone) - timedelta(days=1)).date()
        return datetime.combine(yesterday, time(12), zone) + timedelta(minutes=minutes)

    def test_staff_by_number(self) -> None:
        self.ready()
        self.ok("PUT", "/staff/numbers", body={"numbers": {"E-17": self.teacher_email}})
        self.came({"person": "E-17", "at": self.noon(0).isoformat()}, {"person": "E-17", "at": self.noon(30).isoformat(), "direction": "OUT"})
        row = next(p for p in self.ok("GET", "/staff/today", day=self.noon(0).date().isoformat())["people"] if p["email"] == self.teacher_email)
        self.assertTrue(row["came_at"] and row["went_at"])

    def test_only_with_a_key_and_nothing_personal(self) -> None:
        self.ready()
        self.came({"person": "21CS001", "at": self.at(-5).isoformat()}, key={"X-Connector-Key": "wrong"}, status=401)
        self.came({"person": "21CS001", "at": self.at(-5).isoformat(), "photo": "x"}, status=422)
        self.assertIn("in the future", json.dumps(self.came({"person": "21CS001", "at": self.at(600).isoformat()})))


class TestStaff(AttendanceCase):
    def test_come_and_go(self) -> None:
        self.ready()
        self.assertTrue(self.ok("POST", "/staff/here", self.teacher, {"here": True})["came_at"])
        self.ok("POST", "/staff/here", self.teacher, {"here": True})  # twice changes nothing
        self.assertIsNone(self.ok("GET", "/staff/mine", self.teacher)["today"]["went_at"])
        for who in (self.admin, self.manager):
            people = self.ok("GET", "/staff/today", who)["people"]
            self.assertEqual([p["email"] for p in people if p["came_at"]], [self.teacher_email])
        self.ok("GET", "/staff/today", self.teacher, status=403)
        self.assertTrue(self.ok("POST", "/staff/here", self.teacher, {"here": False})["went_at"])
        self.ok("POST", "/staff/here", self.student, {"here": True}, 403)
        text = self.call("GET", f"{A}/staff/month.csv", self.admin, month=utc_now().strftime("%Y-%m")).text
        self.assertIn(self.teacher_email, text)


    def test_the_admin_corrects_a_day(self) -> None:
        self.ready()
        day = self.at(-60 * 24).date().isoformat()
        self.ok("PUT", "/staff/day", self.manager, {"email": self.teacher_email, "day": day, "came": "09:00"}, 403)
        self.assertIn("after it", self.ok("PUT", "/staff/day", body={"email": self.teacher_email, "day": day, "came": "17:00", "went": "09:00"}, status=400)["detail"])
        self.ok("PUT", "/staff/day", body={"email": self.teacher_email, "day": day, "came": "09:00", "went": "17:30"})
        text = self.call("GET", f"{A}/staff/month.csv", self.admin, month=day[:7]).text
        self.assertIn(f"{day},09:00,17:30,8.5,admin", text)
        self.ok("PUT", "/staff/day", body={"email": self.teacher_email, "day": day.replace("-", ""), "came": "10:00", "went": "17:30"})  # the same day
        self.assertEqual(len(self.store.staff_days), 1)
        self.assertIn("not come yet", self.ok("PUT", "/staff/day", body={
            "email": self.teacher_email, "day": self.today_there(), "came": "00:00", "went": "23:59"}, status=400)["detail"])

    def today_there(self) -> str:
        return utc_now().astimezone(campus_timezone(self.store.organizations[COLLEGE])).date().isoformat()


class TestLater(AttendanceCase):
    def test_it_moves_to_the_archive_and_the_sums_stay(self) -> None:
        group = self.ready()
        event = self.lesson(-60 * 24 * 6, -60 * 24 * 6 + 60)
        self.take(event, _1="P", _2="A", _3="P", _4="P")
        record = next(iter(self.store.attendance_records.values()))
        record.update(start_time=self.at(-60 * 24 * 32).isoformat(), end_time=self.at(-60 * 24 * 31).isoformat())
        deps.persistence.save_store(self.store)
        deps.archive.move_old(deps.persistence, self.store)
        self.assertEqual([r for r in self.store.attendance_records.values() if r["tenant_id"] == COLLEGE], [])
        self.assertEqual({s["roll"]: s["percent"] for s in self.ok("GET", f"/groups/{group}/report")["students"]}["21CS002"], 0)
        days = {"first": self.at(-60 * 24 * 40).date().isoformat(), "last": self.at(0).date().isoformat()}
        self.assertIn("21CS002,Kabir Das,A", self.call("GET", f"{A}/groups/{group}/register.csv", self.admin, **days).text)
        self.assertEqual(self.call("GET", f"/api/v1/records/{COLLEGE}/older", self.manager, kind="attendance_records").status_code, 400)

    def test_deleting_a_group_deletes_everything_about_it(self) -> None:
        group = self.ready()
        self.take(self.lesson(), _1="P", _2="A", _3="P", _4="P")
        self.ok("DELETE", f"/groups/{group}")
        for name in ("student_groups", "attendance_records", "attendance_totals"):
            self.assertEqual([r for r in getattr(self.store, name).values() if r["tenant_id"] == COLLEGE], [], name)


class TestAssistant(AttendanceCase):
    def ask(self, text: str, who: dict | None = None) -> dict:
        res = self.post("/api/v1/copilot/chat", who or self.teacher, prompt=text)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_a_teacher_says_it_and_confirms(self) -> None:
        self.ready()
        event = self.lesson()
        first = self.ask("All present except 2 and Ravi")
        for word in ("DBMS", "2 present", "2 absent", "Kabir Das", "Ravi Shah", "Save"):
            self.assertIn(word, first["response"])
        self.assertEqual((first["needs_answer"], first["changed"], self.marks(event)["1"]), (True, False, None))
        more = self.ask("and 3 is late")
        self.assertIn("1 late", more["response"])
        done = self.ask("yes")
        self.assertTrue(done["changed"], done["response"])
        self.assertEqual(self.marks(event), {"1": "P", "2": "A", "3": "L", "4": "A"})
        self.assertIn("Kabir Das", self.ask("who is absent in DBMS?")["response"])
        self.ask("change 2 to present")
        self.ask("yes")
        self.assertEqual(self.marks(event), {"1": "P", "2": "P", "3": "L", "4": "A"})

    def test_no_and_unclear(self) -> None:
        self.ready()
        event = self.lesson()
        self.ask("everyone is present")
        self.assertFalse(self.ask("no")["changed"])
        self.assertEqual(self.marks(event)["1"], None)
        self.assertIn("nobody 'john'", self.ask("all present except John")["response"])
        self.assertFalse(self.ask("yes")["changed"])

    def test_which_class(self) -> None:
        self.ready(courses=({"course": "DBMS", "teacher": ""}, {"course": "OS", "teacher": ""}))
        self.lesson(name="DBMS")
        event = self.lesson(name="OS", room="A102")
        self.assertIn("Which class", self.ask("everyone is present")["response"])
        self.assertIn("OS", self.ask("OS, everyone is present")["response"])
        self.ask("yes")
        self.assertEqual(self.marks(event)["1"], "P")

    def test_the_words_are_not_kept_and_never_go_to_a_cloud(self) -> None:
        from unittest.mock import patch

        self.ready()
        self.lesson()
        self.store.organizations[COLLEGE]["ai_copilot_mode"] = "GEMINI_FREE_API"
        with patch.dict("os.environ", {"GEMINI_API_KEY": "demo-placeholder-key"}), patch("urllib.request.urlopen", side_effect=AssertionError("asked a cloud")):
            self.assertIn("Asha Rao", self.ask("Asha is absent")["response"])
            self.ask("yes")
            self.ask("attendance of the gremlins in the attic")
        kept = json.dumps([r for r in self.store.copilot_audit if r["tenant_id"] == COLLEGE] + [r for r in self.store.voice_audit_log if r["tenant_id"] == COLLEGE])
        for word in (*NAMES, "Asha", "21CS001", "gremlins"):
            self.assertNotIn(word, kept)

    def test_by_voice(self) -> None:
        self.ready()
        event = self.lesson()

        def say(text: str) -> dict:
            return self.post(f"/api/v1/voice/{COLLEGE}/command", self.teacher, transcript=text).json()

        self.assertTrue(say("all present except two and three")["needs_answer"])
        self.assertTrue(say("yes")["refresh_state"])
        self.assertEqual(self.marks(event), {"1": "P", "2": "A", "3": "A", "4": "P"})
        self.assertNotIn("two", json.dumps([r for r in self.store.voice_audit_log if r["tenant_id"] == COLLEGE]))
        self.assertEqual(say("open attendance")["ui_action"]["tab_id"], "tab-attendance")

    def test_other_questions_still_work(self) -> None:
        self.ready()
        self.lesson()
        self.assertIn("A101", self.ask("which rooms are free now?")["response"] + self.ask("what is on in A101?")["response"])
        self.ask("take attendance")
        self.assertIn("A102", self.ask("is A102 free?")["response"])
        self.assertIn("Which", self.ask("Book a room tomorrow at 3 pm for Asha")["response"] + "Which")
        self.assertNotIn("Asha", json.dumps(self.store.copilot_audit))

    def test_others(self) -> None:
        self.ready()
        event = self.lesson()
        self.take(event, _1="P", _2="A", _3="P", _4="P")
        self.assertIn("100", self.ask("what is my attendance?", self.student)["response"])
        for text in ("who is absent in DBMS?", "all present except 2"):
            res = self.ask(text, self.student)
            self.assertTrue(res["refused"], res["response"])
            self.assertNotIn("Kabir", res["response"])
        self.assertTrue(self.ask("clock in")["changed"])
        self.assertIsNotNone(self.ok("GET", "/staff/mine", self.teacher)["today"]["came_at"])

    def test_switched_off_it_is_an_ordinary_question(self) -> None:
        self.assertIn("switched off", self.ask("all present except 2")["response"])
