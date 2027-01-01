"""Who teaches a class in the timetable, and short names for two teachers with the same name."""

from __future__ import annotations

from unittest.mock import patch

from backend import source_reader as reader
from backend.deps import governance_engine
from backend.teachers import names_in, plain
from tests.campus_case import COLLEGE
from tests.test_csv_timetable import HEAD, CsvCase
from tests.test_sources import SourcesCase

T = "/api/v1/scheduler/teachers"
WITH = HEAD + ",teacher"


class TeachersCase(CsvCase):
    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(self.store.teacher_names.clear)

    def shown(self, who: dict | None = None) -> dict:
        res = self.call("GET", "/api/v1/scheduler/classes", who or self.student, tenant_id=COLLEGE,
                        start_time=f"{self.dates['first_day']}T00:00", end_time=f"{self.dates['last_day']}T23:59")
        self.assertEqual(res.status_code, 200, res.text)
        return {c["course_or_dept_code"]: [t.get("short") or t["name"] for t in c["teachers"]] for c in res.json()["classes"]}

    def names(self, who: dict | None = None) -> dict:
        res = self.call("GET", T, who or self.admin, tenant_id=COLLEGE)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def give(self, who: dict | None = None, status: int = 200, name: str = "R. Shah", **by_course) -> dict:
        every = self.names()
        one = next(s for s in (*every["same"], *every["others"]) if s["name"] == name)
        short = {line["id"]: by_course[line["what"].split(",")[0]] for line in one["lines"] if line["what"].split(",")[0] in by_course}
        res = self.post(T, who or self.admin, tenant_id=COLLEGE, key=one["key"], short=short)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def two_shahs(self) -> None:
        self.add("MATH,A101,Monday,09:00,10:00,50,R. Shah", "PHYS,A102,Monday,09:30,10:30,50,Dr. R. Shah", "CHEM,A103,Friday,09:00,10:00,20,B. Rao", head=WITH)


class TestInTheTimetable(TeachersCase):
    def test_everybody_sees_who_teaches(self) -> None:
        self.add("CS-1,A101,Monday,09:00,10:30,50,Dr. Rao", "CS-2,A101,Tuesday,09:00,10:30,50,A. Rao / B. Shah", "CS-3,A101,Friday,09:00,10:30,50,", head=WITH)
        self.assertEqual(self.shown(), {"CS-1": ["Dr. Rao"], "CS-2": ["A. Rao", "B. Shah"], "CS-3": []})

    def test_a_file_without_teachers_keeps_the_known_ones_and_another_teacher_is_taken_over(self) -> None:
        line = "CS-1,A101,Monday,09:00,10:30,50"
        self.add(line + ",Dr. Rao", head=WITH)
        self.add(line)
        self.assertEqual(self.shown(), {"CS-1": ["Dr. Rao"]})
        self.assertEqual(self.result(line + ",Dr. Rao", head=WITH)["classes_to_change"], 0)
        self.assertGreater(self.add(line + ",Dr. Mehta", head=WITH)["classes_to_change"], 0)
        self.assertEqual(self.shown(), {"CS-1": ["Dr. Mehta"]})

    def test_two_lines_for_two_teachers_are_one_class(self) -> None:
        res = self.add("CS-1,A101,Monday,09:00,10:30,50,A. Rao", "CS-1,A101,Monday,09:00,10:30,50,B. Shah", "CS-1,A101,Monday,09:00,10:30,50,A. Rao", head=WITH)
        self.assertEqual([p["type"] for p in res["anomalies_flagged"]], ["REPEATED_LINE"])
        self.assertEqual(self.shown(), {"CS-1": ["A. Rao", "B. Shah"]})

    def test_no_address_and_no_number_of_a_teacher_is_kept(self) -> None:
        self.add("CS-1,A101,Monday,09:00,10:30,50,Dr. Rao rao@college.example 9876543210", head=WITH)
        self.assertNotIn("rao@college", str(self.rows()))
        self.assertNotIn("9876543210", str(self.rows()))

    def test_students_do_not_learn_who_booked_a_room(self) -> None:
        people = [{"email": "instructor.north-college@example.com", "display_name": "Farida Khan", "role": "INSTRUCTOR"}]
        with patch.object(governance_engine, "members", lambda _t: people), patch("backend.deps.teachers.members", lambda _t: people):
            start = 24 * 60 * (self.monday - self.at(0).date()).days
            self.add_class("A101", start, start + 60, "Counselling", created_by="instructor.north-college@example.com")
            self.assertEqual(self.shown(self.manager), {"Counselling": ["Farida Khan"]})
            self.assertEqual(self.shown(self.student), {"Booked": []})

    def test_the_tablet_at_the_door_shows_no_teacher(self) -> None:
        self.add_class("A101", -5, 50, "CS-1", teachers=["Dr. Rao"], sync_source="csv_timetable")
        res = self.call("GET", f"/api/v1/kiosk/{COLLEGE}/A101/status", self.admin)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["current_booking"]["course_or_dept_code"], "CS-1")
        self.assertNotIn("Rao", res.text)


class TestTheSameName(TeachersCase):
    def test_one_name_in_two_classes_at_once_is_noticed(self) -> None:
        self.two_shahs()
        found = self.names()
        self.assertEqual([(s["name"], s["why"], s["done"], [line["what"] for line in s["lines"]]) for s in found["same"]], [("R. Shah", "SAME_TIME", False, ["MATH", "PHYS"])])
        self.assertEqual(found["to_do"], 1)

    def test_one_teacher_with_several_courses_is_no_question(self) -> None:
        self.add("MATH,A101,Monday,09:00,10:00,50,R. Shah", "PHYS,A102,Monday,10:00,11:00,50,R. Shah", head=WITH)
        self.assertEqual((self.names()["same"], self.names()["to_do"]), ([], 0))
        self.assertEqual([s["name"] for s in self.names()["others"]], ["R. Shah"])  # but the admin can say so

    def test_the_timetable_shows_what_the_admin_has_typed(self) -> None:
        self.two_shahs()
        self.assertEqual(self.give(MATH="RS Maths", PHYS="Ravi S.")["to_do"], 0)
        self.assertEqual(self.shown(), {"MATH": ["RS Maths"], "PHYS": ["Ravi S."], "CHEM": ["B. Rao"]})
        self.add("MATH,A101,Monday,09:00,10:00,50,R. Shah", "PHYS,A102,Monday,09:30,10:30,50,Dr. R. Shah", head=WITH)  # the same file again
        self.assertEqual(self.shown()["MATH"], ["RS Maths"])

    def test_half_done_and_a_new_course_ask_again(self) -> None:
        self.two_shahs()
        self.assertEqual(self.give(MATH="RS1")["to_do"], 1)
        self.assertEqual(self.give(PHYS="RS2")["to_do"], 0)
        self.add("STAT,A103,Thursday,09:00,10:00,20,R. Shah", head=WITH)
        self.assertEqual(self.names()["to_do"], 1)

    def test_the_same_short_name_on_two_lines_means_one_person(self) -> None:
        self.two_shahs()
        self.assertEqual(self.give(MATH="RS", PHYS="RS")["same"], [])

    def test_a_short_name_belongs_to_one_teacher(self) -> None:
        self.add("MATH,A101,Monday,09:00,10:00,50,R. Shah", "PHYS,A102,Monday,09:00,10:00,50,R. Shah",
                 "BIO,A101,Tuesday,09:00,10:00,50,K. Rao", "CHEM,A102,Tuesday,09:00,10:00,50,K. Rao", head=WITH)
        self.give(MATH="First", PHYS="Second")
        self.assertIn("R. Shah is called 'first' already", self.give(name="K. Rao", status=400, BIO="first", CHEM="KR2")["detail"])
        self.assertIn("name of a teacher already", self.give(name="K. Rao", status=400, BIO="R Shah", CHEM="KR2")["detail"])
        self.assertIn("cannot be a short name", self.give(name="K. Rao", status=400, BIO="<b>x</b>", CHEM="KR2")["detail"])

    def test_two_accounts_with_one_name(self) -> None:
        people = [{"email": f"{n}@college.example", "display_name": "R. Shah", "role": "INSTRUCTOR"} for n in "ab"]
        with patch("backend.deps.teachers.members", lambda _t: people):
            found = self.names()["same"]
            self.assertEqual([(s["why"], [line["what"] for line in s["lines"]]) for s in found], [("ACCOUNTS", ["a@college.example", "b@college.example"])])
            ids = [line["id"] for line in found[0]["lines"]]
            self.assertNotIn("@", "".join(ids))
            res = self.post(T, self.admin, tenant_id=COLLEGE, key="r shah", short=dict.fromkeys(ids, "RS"))
            self.assertIn("Two accounts have the same short name", res.json()["detail"])
            self.assertEqual(self.post(T, self.admin, tenant_id=COLLEGE, key="r shah", short=dict(zip(ids, ("RS1", "RS2"), strict=True))).json()["to_do"], 0)

    def test_who_may(self) -> None:
        self.two_shahs()
        for who in (self.student, self.teacher):
            self.assertEqual(self.call("GET", T, who, tenant_id=COLLEGE).status_code, 403)
            self.assertEqual(self.post(T, who, tenant_id=COLLEGE, key="r shah", short={}).status_code, 403)
        self.give(MATH="RS1", PHYS="RS2")
        self.assertNotIn("RS1", str(self.state(self.student)["active_org"]))
        self.assertEqual(self.post(T, self.admin, tenant_id=COLLEGE, key="r shah", short={"name:somebody|else|": "X"}).status_code, 400)


class TestFromAFile(SourcesCase):
    def test_only_the_column_of_the_teacher_and_only_when_chosen(self) -> None:
        given = {"kind": "WEB", "url": "https://data.example.org/t.csv"}
        seen = self.send("look", what="TIMETABLE", given=given)["tables"][0]
        self.assertEqual(seen["teachers"], ["Faculty name"])
        self.assertNotIn("Faculty name", seen["suggested"].values())
        self.send("connect", name="Without", given=given, plan=self.plan(), every_hours=24)
        self.assertNotIn("Rao", str(list(self.store.schedules.values())))
        with_them = self.plan(columns={**self.plan()["columns"], "teacher": "Faculty name"})
        self.send("connect", name="With", given=given, plan=with_them, every_hours=24)
        self.assertIn("Dr. Rao", str(list(self.store.schedules.values())))

    def test_a_source_that_is_read_by_itself_tells_the_admin_once(self) -> None:
        from backend.deps import data_sources

        given = {"kind": "WEB", "url": "https://data.example.org/t.csv"}
        plan = self.plan(columns={**self.plan()["columns"], "teacher": "Faculty name"})
        self.send("connect", name="Ours", given=given, plan=plan, every_hours=24)
        self.rows = [["DBMS", "A101", "Mon", "9:00", "10:00", "Dr. Rao"], ["OS", "A102", "Mon", "9:00", "10:00", "Dr. Rao"], ["OS", "A102", "Tue/Thu", "14:00", "15:00", "Dr. Shah"]]
        with patch.object(data_sources, "tell") as told:
            for _ in range(2):
                self.send(f"{self.source()['source_id']}/read")
        self.assertEqual([call.args[1] for call in told.call_args_list], ["Teachers with the same name"])


def test_which_columns_may_name_a_teacher() -> None:
    yes = ("Teacher", "Faculty Name", "faculty", "Name of the Teacher", "Instructor", "Prof. Name", "Taught by", "Staff Name", "Lecturer")
    no = ("Faculty email", "Teacher phone", "Teacher ID", "Student name", "Staff mobile", "Name", "Employee name", "Faculty contact", "Faculty Aadhaar", "Head of department")
    assert [c for c in yes if not reader.may_name_a_teacher(c)] == []
    assert [c for c in no if reader.may_name_a_teacher(c)] == []


def test_names() -> None:
    assert plain("Dr. R. Shah") == plain("r shah") == "r shah"
    assert names_in("A. Rao / B. Shah & Dr. A. Rao") == ["Dr. A. Rao", "B. Shah"]
    assert names_in("Shah, R.") == ["Shah, R."]
    assert names_in("-") == names_in("") == names_in("12") == []


def test_a_drawn_week() -> None:
    assert reader.teachers_in_a_cell("DBMS\nLH-204\nDr. Rao") == "Dr. Rao"
    assert reader.teachers_in_a_cell("DBMS\nLH-204") == ""
