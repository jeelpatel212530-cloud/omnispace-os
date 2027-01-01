"""
Extra roles really count (Jeel, 27 December 2026): what an admin allows on top of a basic role works, what they forbid is refused,
by the server and not only by the screens, and the assistant goes by the same rules.
"""

from __future__ import annotations

from pathlib import Path

from backend import deps, extra_rights
from tests.campus_case import COLLEGE
from tests.test_access_control import api_routes
from tests.test_attendance import AttendanceCase

ORG = f"/api/v1/governance/org/{COLLEGE}"
OFF = "switched this off for you"


class RightsCase(AttendanceCase):
    def setUp(self) -> None:
        super().setUp()
        self.manager_email = "facility_manager.north-college@example.com"
        self.who = {self.student_email: self.student, self.teacher_email: self.teacher, self.manager_email: self.manager}
        self.addCleanup(self.store.governance_state.clear)

    def member(self, email: str) -> dict:
        return next(m for m in deps.governance_engine.members(COLLEGE) if m["email"] == email)

    def set(self, email: str, roles=(), **rights: str) -> dict:
        res = self.call("PUT", f"{ORG}/members/{self.member(email)['member_id']}/custom-roles", self.admin, {
            "tenant_id": COLLEGE, "custom_role_ids": list(roles), "individual_permissions": {k: {"yes": "ALLOW", "no": "DENY"}[v] for k, v in rights.items()}})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def role(self, name: str, parent: str | None = None, **rights: str) -> str:
        res = self.post(f"{ORG}/custom-roles", self.admin, name=name, parent_role_id=parent, permissions={k: {"yes": "ALLOW", "no": "DENY"}[v] for k, v in rights.items()})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["role_id"]

    def forbid_for_all(self, *keys: str) -> None:
        res = self.call("PATCH", f"{ORG}/security-restrictions", self.admin, {"tenant_id": COLLEGE, "restricted_permissions": list(keys)})
        self.assertEqual(res.status_code, 200, res.text)

    def book(self, who: dict, room: str = "A101", start: float = 60, end: float = 90, **more):
        return self.post("/api/v1/scheduler/book", who, course_code="Study", title="Study", min_capacity=10, preferred_space_id=room,
                         start_time=self.at(start).isoformat(), end_time=self.at(end).isoformat(), **more)

    def say(self, who: dict, text: str) -> str:
        res = self.post("/api/v1/copilot/chat", who, prompt=text)
        return res.json()["response"] if res.status_code == 200 else res.json()["detail"]


class TestTheList(RightsCase):
    def test_every_right_is_about_requests_that_exist(self) -> None:
        there = {f"{method} {path}" for method, path in api_routes()}
        self.assertEqual({r for r in (*extra_rights.AT_ROUTE, *extra_rights.ASKS_ITSELF)} - there, set())
        for right in extra_rights.RIGHTS:
            self.assertTrue(right.routes, right.key)
            for role in extra_rights.BASIC_ROLES:  # it can be allowed to everybody who has not got it
                self.assertTrue(right.basic.get(role) == "YES" or role in right.acts_as, f"{right.key} for {role}")

    def test_whoever_may_change_buildings_may_do_all_of_the_designing(self) -> None:
        designing = {f"{method} {path}" for method, path in api_routes() if "/building-plans/" in path or "/architect/" in path}
        self.assertEqual(designing - set(extra_rights.BY_KEY["manage_rooms"].routes), set())

    def test_the_page_about_them_names_every_right(self) -> None:
        page = (Path(__file__).parent.parent / "docs" / "extra_roles.md").read_text(encoding="utf-8")
        self.assertEqual([r.label for r in extra_rights.RIGHTS if f"| {r.label} |" not in page], [])

    def test_without_extra_roles_nothing_changes(self) -> None:
        self.assertEqual([deps.governance_engine.rights_of(COLLEGE, e, r) for e, r in ((self.student_email, "STANDARD_USER"), (self.manager_email, "FACILITY_MANAGER"))], [{}, {}])
        self.assertEqual(self.state(self.teacher)["my_rights"], {})
        self.assertEqual([self.book(w, start=60 * n, end=60 * n + 30).status_code for n, w in enumerate((self.student, self.teacher, self.manager), 1)], [403, 200, 200])


class TestAllowed(RightsCase):
    def test_somebody_else_who_may_approve_plans(self) -> None:
        plans = f"/api/v1/room-plans/{COLLEGE}"
        self.assertEqual(self.call("GET", plans, self.teacher).status_code, 403)
        teacher = self.email(self.teacher)
        self.set(teacher, [self.role("Dean", approve_plans="yes")])
        seen = self.call("GET", plans, self.teacher)
        self.assertEqual((seen.status_code, seen.json()["may_approve"]), (200, True))
        self.assertEqual(self.call("POST", f"{plans}/plans/none/approve", self.teacher, {"revision": "x"}).status_code, 404)
        self.assertEqual(self.call("POST", f"{plans}/plans/none/solve", self.teacher).status_code, 403)

    def test_a_student_who_may_book(self) -> None:
        self.assertEqual(self.book(self.student).status_code, 403)
        self.set(self.student_email, [self.role("Class representative", book_rooms="yes")])
        booked = self.book(self.student)
        self.assertEqual(booked.status_code, 200, booked.text)
        self.assertEqual(self.state(self.student)["my_rights"], {"book_rooms": True})
        event = booked.json()["booked_event"]["event_id"]
        self.assertEqual([e["created_by"] for e in self.state(self.student)["schedules"] if e["event_id"] == event], [self.student_email])
        lesson = self.add_class("A102", 60, 120)  # only this, and nothing else that teachers can do
        self.assertEqual(self.call("DELETE", f"/api/v1/scheduler/events/{lesson}", self.student, tenant_id=COLLEGE).status_code, 403)
        self.assertEqual(self.post(f"/api/v1/gatepasses/{COLLEGE}", self.student, visitor_label="Guest").status_code, 403)
        self.assertEqual(self.call("DELETE", f"/api/v1/scheduler/events/{event}", self.student, tenant_id=COLLEGE).status_code, 200)

    def test_it_ends_at_once(self) -> None:
        role = self.role("Class representative", book_rooms="yes")
        self.set(self.student_email, [role])
        self.assertEqual(self.book(self.student).status_code, 200)
        self.call("PATCH", f"{ORG}/custom-roles/{role}/status", self.admin, {"tenant_id": COLLEGE, "status": "INACTIVE"})
        self.assertEqual(self.book(self.student, "A102").status_code, 403)
        self.call("PATCH", f"{ORG}/custom-roles/{role}/status", self.admin, {"tenant_id": COLLEGE, "status": "ACTIVE"})
        self.assertEqual(self.book(self.student, "A102").status_code, 200)
        self.call("DELETE", f"{ORG}/custom-roles/{role}", self.admin, tenant_id=COLLEGE)
        self.assertEqual(self.book(self.student, "A103").status_code, 403)

    def test_an_exam_coordinator_gets_a_taken_room(self) -> None:
        self.add_class("A101", 60, 120)
        exam = dict(course_code="Exam", title="Exam", priority_weight=100)
        ask = lambda: self.post("/api/v1/scheduler/book", self.teacher, min_capacity=10, preferred_space_id="A101", start_time=self.at(60).isoformat(), end_time=self.at(90).isoformat(), **exam)  # noqa: E731
        self.refused(ask(), 400, "taken")
        self.set(self.teacher_email, move_classes="yes")
        done = ask()
        self.assertEqual((done.status_code, len(done.json()["preempted_and_relocated"])), (200, 1), done.text)

    def test_a_teacher_who_looks_after_repairs_and_visitors(self) -> None:
        repair = lambda: self.post("/api/v1/work-orders", self.teacher, space_id="A101", description="Lamp")  # noqa: E731
        self.assertEqual(repair().status_code, 403)
        self.set(self.teacher_email, manage_repairs="yes", manage_visitors="yes")
        ticket = repair().json()["ticket_id"]
        self.assertEqual(self.post(f"/api/v1/work-orders/{ticket}/resolve", self.teacher).status_code, 200)
        self.assertEqual(self.call("GET", f"/api/v1/sla/{COLLEGE}/roster", self.teacher).status_code, 200)
        asked = self.post(f"/api/v1/gatepasses/{COLLEGE}", self.manager, visitor_label="Guest").json()["pass_id"]
        self.assertIn(asked, self.call("GET", f"/api/v1/gatepasses/{COLLEGE}", self.teacher).text)
        self.assertEqual(self.post(f"/api/v1/gatepasses/{COLLEGE}/{asked}/approve", self.teacher).status_code, 200)
        self.assertEqual(self.call("PATCH", "/api/v1/organization/settings", self.teacher, {"tenant_id": COLLEGE}).status_code, 403)

    def test_buildings_timetable_and_reports(self) -> None:
        room = lambda who: self.call("PATCH", f"/api/v1/spatial/{COLLEGE}/units/A101", who, {"tenant_id": COLLEGE, "capacity": 61})  # noqa: E731
        holiday = lambda who: self.post("/api/v1/scheduler/days-off", who, first_day=self.at(5000).date().isoformat(), last_day="", name="Holi")  # noqa: E731
        report = lambda who: self.call("GET", "/api/v1/pilot/audit-report", who, tenant_id=COLLEGE)  # noqa: E731
        self.assertEqual([room(self.manager).status_code, holiday(self.teacher).status_code, report(self.teacher).status_code], [403, 403, 403])
        self.set(self.manager_email, manage_rooms="yes")
        self.set(self.teacher_email, manage_timetable="yes", see_reports="yes")
        self.assertEqual([room(self.manager).status_code, holiday(self.teacher).status_code, report(self.teacher).status_code], [200, 200, 200])


class TestForbidden(RightsCase):
    def test_for_one_person(self) -> None:
        self.set(self.teacher_email, book_rooms="no", report_faults="no")
        self.refused(self.book(self.teacher), 403, OFF, "Book rooms")
        self.refused(self.post("/api/v1/work-orders/report", self.teacher, space_id="A101", description="Lamp"), 403, OFF)
        self.refused(self.qr(self.teacher, "A101", "EARLY_RELEASE", "EQUIPMENT_FAULT"), 403, OFF)
        self.assertEqual(self.qr(self.teacher, "A101", "CHECK_IN").status_code, 200)

    def test_for_everybody_but_never_for_the_admin(self) -> None:
        self.set(self.teacher_email, book_rooms="yes")
        self.forbid_for_all("book_rooms", "manage_repairs")
        for who in (self.student, self.teacher, self.manager):
            self.refused(self.book(who), 403, OFF)
        self.refused(self.post("/api/v1/work-orders", self.manager, space_id="A101", description="Lamp"), 403, OFF)
        self.assertEqual(self.book(self.admin).status_code, 200)
        self.assertEqual(self.post("/api/v1/work-orders", self.admin, space_id="A101", description="Lamp").status_code, 200)
        self.forbid_for_all()
        self.assertEqual(self.book(self.manager, "A102").status_code, 200)

    def test_what_they_booked_themselves_can_always_be_cancelled(self) -> None:
        mine, other = self.book(self.manager).json()["booked_event"]["event_id"], self.add_class("A102", 60, 120)
        self.set(self.manager_email, manage_timetable="no")
        cancel = lambda event: self.call("DELETE", f"/api/v1/scheduler/events/{event}", self.manager, tenant_id=COLLEGE)  # noqa: E731
        self.refused(cancel(other), 403, "Only the person who booked this")
        self.assertEqual(cancel(mine).status_code, 200)

    def test_a_manager_without_visitors_sees_only_their_own_passes(self) -> None:
        theirs = self.post(f"/api/v1/gatepasses/{COLLEGE}", self.teacher, visitor_label="Guest").json()["pass_id"]
        mine = self.post(f"/api/v1/gatepasses/{COLLEGE}", self.manager, visitor_label="Guest").json()["pass_id"]
        self.set(self.manager_email, manage_visitors="no")
        seen = self.call("GET", f"/api/v1/gatepasses/{COLLEGE}", self.manager).text
        self.assertEqual((theirs in seen, mine in seen), (False, True))
        self.refused(self.post(f"/api/v1/gatepasses/{COLLEGE}/{theirs}/approve", self.manager), 403, OFF)

    def test_the_stronger_rule_counts(self) -> None:
        allows, forbids = self.role("Coordinator", book_rooms="yes"), self.role("Quiet", book_rooms="no")
        child = self.role("Helper", parent=allows)
        steps = (([allows], {}, 200), ([allows, forbids], {}, 403), ([child], {}, 200), ([allows], {"book_rooms": "no"}, 403), ([forbids], {"book_rooms": "yes"}, 403))
        for n, (roles, own, status) in enumerate(steps, 1):
            with self.subTest(n):
                self.set(self.student_email, roles, **own)
                self.assertEqual(self.book(self.student, start=60 * n, end=60 * n + 30).status_code, status)


class TestAttendance(RightsCase):
    def test_a_class_representative_takes_it_for_their_own_group(self) -> None:
        self.ready([{"course": "DBMS", "teacher": self.teacher_email}])
        self.bring("Enrollment No,Student Name\n31,Dev Nair", "CSE 4B")
        mine, other = self.lesson(cohort_id="CSE 4A"), self.lesson(room="A102", name="OS", cohort_id="CSE 4B")
        everybody = {f"_{n}": "P" for n in range(1, 5)}
        self.take(mine, self.student, 403, **everybody)
        self.set(self.student_email, take_attendance="yes")
        self.assertEqual([c["event_id"] for c in self.ok("GET", "/today", self.student)["classes"]], [mine])
        self.assertEqual(self.take(mine, self.student, **{**everybody, "_2": "A"})["counts"]["A"], 1)
        self.assertIn("own group", self.ok("GET", f"/classes/{other}", self.student, status=403)["detail"])
        self.ok("GET", "/reports", self.student, status=403)
        # The teacher has the last word, and what the teacher saves is not for a student.
        self.take(mine, self.teacher, **{**everybody, "_3": "A"})
        self.assertIn("Your teacher", self.take(mine, self.student, 400, **everybody)["detail"])
        seen = self.ok("GET", f"/classes/{mine}", self.student)
        self.assertEqual((seen["students"], "Your teacher" in seen["why_not"]), ([], True))

    def test_only_on_the_day(self) -> None:
        self.ready()
        self.set(self.student_email, take_attendance="yes")
        old = self.lesson(-60 * 50, -60 * 49, cohort_id="CSE 4A")
        self.assertIn("more than 1 day ago", self.take(old, self.student, 400, _1="P", _2="P", _3="P", _4="P")["detail"])

    def test_a_head_of_department_sees_all_groups_but_changes_nothing(self) -> None:
        group = self.ready([{"course": "DBMS", "teacher": "somebody@example.com"}])
        self.ok("GET", f"/groups/{group}/report", self.teacher, status=403)
        self.set(self.teacher_email, see_attendance="yes")
        self.assertEqual(self.ok("GET", f"/groups/{group}/report", self.teacher)["group"], "CSE 4A")
        self.ok("DELETE", f"/groups/{group}", self.teacher, status=403)
        self.set(self.teacher_email, see_attendance="no")
        self.assertIn(OFF, self.ok("GET", "/reports", self.teacher, status=403)["detail"])

    def test_the_office_looks_after_the_lists(self) -> None:
        self.ready()
        self.ok("GET", "/groups", self.manager, status=403)
        self.set(self.manager_email, student_lists="yes")
        made = self.ok("POST", "/groups", self.manager, {"name": "CSE 4C", "courses": []})["group_id"]
        self.ok("DELETE", f"/groups/{made}", self.manager)
        self.ok("PUT", "/settings", self.manager, {"students": False}, 403)
        self.ok("DELETE", "/everything", self.manager, status=403)

    def test_a_teacher_who_stands_in_for_others_and_one_who_may_not(self) -> None:
        self.ready([{"course": "OS", "teacher": "somebody@example.com"}])
        theirs, everybody = self.lesson(name="OS", cohort_id="CSE 4A"), {f"_{n}": "P" for n in range(1, 5)}
        self.take(theirs, status=403, **everybody)
        self.set(self.teacher_email, take_attendance="yes")
        self.take(theirs, **everybody)
        self.set(self.teacher_email, take_attendance="no")
        self.assertIn(OFF, self.take(self.lesson(cohort_id="CSE 4A"), status=403, _1="P")["detail"])


class TestPeople(RightsCase):
    def test_who_helps_with_the_people_cannot_make_an_admin(self) -> None:
        self.set(self.manager_email, manage_people="yes", take_attendance="yes", see_attendance="yes")  # what teachers may do in part
        invite = lambda role, email: self.post(f"{ORG}/members", self.manager, display_name="New", email=email, member_role=role)  # noqa: E731
        made = invite("INSTRUCTOR", "new@example.com")
        self.assertEqual(made.status_code, 200, made.text)
        for role in ("CENTRAL_ADMIN", "FACILITY_MANAGER"):
            self.refused(invite(role, "more@example.com"), 403, "for the admin of your institution")
        change = lambda member, role: self.call("PATCH", f"{ORG}/members/{member}", self.manager, {"tenant_id": COLLEGE, "member_role": role})  # noqa: E731
        new, me = made.json()["member_id"], self.member(self.manager_email)["member_id"]
        self.assertEqual(change(new, "STANDARD_USER").status_code, 200)
        self.refused(change(new, "CENTRAL_ADMIN"), 403, "for the admin")
        self.refused(change(me, "STANDARD_USER"), 403, "yourself")
        deps.governance_engine.record_member(COLLEGE, "boss@example.com", "Boss", "CENTRAL_ADMIN")
        self.refused(self.call("DELETE", f"{ORG}/members/{self.member('boss@example.com')['member_id']}", self.manager, tenant_id=COLLEGE), 403, "for the admin")
        self.assertEqual(self.call("DELETE", f"{ORG}/members/{new}", self.manager, tenant_id=COLLEGE).status_code, 200)
        # Extra roles stay with the admin, and the list shows no more than is needed.
        self.assertEqual(self.call("PUT", f"{ORG}/members/{me}/custom-roles", self.manager, {"tenant_id": COLLEGE, "custom_role_ids": []}).status_code, 403)
        self.assertEqual(self.call("GET", f"{ORG}/custom-roles", self.manager, tenant_id=COLLEGE).status_code, 403)
        seen = self.call("GET", f"{ORG}/workspace", self.manager, tenant_id=COLLEGE).json()
        self.assertEqual((seen["private_activity"], "custom_role_ids" in seen["members"][0], "workspace" in seen), ([], False, False))

    def test_what_one_person_may_do_is_what_the_server_does(self) -> None:
        self.set(self.teacher_email, move_classes="yes", book_rooms="no")
        shown = self.call("GET", f"{ORG}/members/{self.member(self.teacher_email)['member_id']}/permission-evaluation", self.admin, tenant_id=COLLEGE).json()["effective"]
        by_key = {r["key"]: (r["decision"], r["winning_rule"]) for r in shown["evaluation"]}
        self.assertEqual([by_key[k] for k in ("move_classes", "book_rooms", "ask_visitors", "take_attendance", "manage_people")], [
            ("ALLOW", "EXPLICIT_INDIVIDUAL_ALLOW"), ("DENY", "EXPLICIT_INDIVIDUAL_DENY"), ("ALLOW", "BASIC_ROLE"), ("PART", "BASIC_ROLE"), ("DENY", "BASIC_ROLE")])


class TestTheAssistant(RightsCase):
    def test_it_goes_by_the_same_rules(self) -> None:
        self.assertIn("cannot book", self.say(self.student, "Book A101 tomorrow 10 to 11 am for Study circle"))
        self.set(self.student_email, book_rooms="yes")
        self.assertIn("Booked A101", self.say(self.student, "Book A101 tomorrow 10 to 11 am for Study circle"))
        self.assertIn("Say 'yes'", self.say(self.student, "Cancel my booking in A101 tomorrow"))
        self.assertIn("Cancelled", self.say(self.student, "yes"))
        self.set(self.teacher_email, book_rooms="no", report_faults="no")
        self.assertIn(OFF, self.say(self.teacher, "Book A102 tomorrow 10 to 11 am for Study circle"))
        self.assertIn(OFF, self.say(self.teacher, "Report a broken projector in A102"))
        self.assertEqual([e["title"] for e in self.store.schedules.values() if e["tenant_id"] == COLLEGE and e["status"] == "ACTIVE"], [])

    def test_attendance(self) -> None:
        self.ready()
        self.lesson(cohort_id="CSE 4A")
        self.assertIn("Your teacher takes", self.say(self.student, "All present except 2"))
        self.set(self.student_email, take_attendance="yes")
        self.assertIn("Save it?", self.say(self.student, "All present except 2"))
        self.assertIn("Saved", self.say(self.student, "yes"))

    def test_it_can_be_switched_off_for_some(self) -> None:
        self.forbid_for_all("use_assistant")
        self.assertIn(OFF, self.say(self.student, "Which rooms are free now?"))
        self.assertIn("A101", self.say(self.admin, "Which rooms are free now?"))


class TestWhatWasSavedBefore(RightsCase):
    def test_what_was_forbidden_stays_and_nobody_gets_more(self) -> None:
        old = {"manage_exam_activities": "ALLOW", "invite_manage_members": "ALLOW", "access_reports_analytics": "DENY", "delete_info": "DENY", "view_specific_info": "INHERIT"}
        self.assertEqual(extra_rights.current(old), {"see_reports": "DENY"})
        with deps.persistence.change(self.store, COLLEGE):
            self.member(self.manager_email)["individual_permissions"] = old
        self.assertEqual(self.state(self.manager)["my_rights"], {"see_reports": False})
