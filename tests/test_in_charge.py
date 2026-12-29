"""
Roles that institutions make themselves, and who is in charge (Jeel, 29 December 2026): nobody can give, make, change or keep more
rights than they have themselves, and whoever adds somebody is in charge of them. The server decides, not the screens.
"""

from __future__ import annotations

from backend import deps
from tests.campus_case import COLLEGE
from tests.test_extra_rights import ORG, RightsCase

MORE = "more than"


class ChargeCase(RightsCase):
    """The teacher heads a department: they may make roles, look after repairs and invite people. The student is in their charge."""

    def setUp(self) -> None:
        super().setUp()
        self.set(self.teacher_email, make_roles="yes", manage_repairs="yes", manage_people="yes")
        self.in_charge(self.student_email, self.teacher_email)

    def in_charge(self, email: str, boss: str, status: int = 200) -> dict:
        res = self.call("PATCH", f"{ORG}/members/{self.member(email)['member_id']}", self.admin, {"tenant_id": COLLEGE, "in_charge": boss})
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def make(self, who: dict | None = None, name: str = "Helper", status: int = 200, **rights: str) -> dict:
        res = self.post(f"{ORG}/custom-roles", who or self.teacher, name=name, permissions={k: {"yes": "ALLOW", "no": "DENY"}[v] for k, v in rights.items()})
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def change(self, role: str, who: dict | None = None, **more):
        return self.call("PATCH", f"{ORG}/custom-roles/{role}", who or self.teacher, {"tenant_id": COLLEGE, **more})

    def give(self, email: str, *roles: str, who: dict | None = None, **more):
        return self.call("PUT", f"{ORG}/members/{self.member(email)['member_id']}/custom-roles", who or self.teacher, {"tenant_id": COLLEGE, "custom_role_ids": list(roles), **more})

    def seen(self, who: dict | None = None) -> dict:
        res = self.call("GET", f"{ORG}/custom-roles", who or self.teacher, tenant_id=COLLEGE)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def invite(self, email: str, role: str, who: dict | None = None):
        return self.post(f"{ORG}/members", who or self.teacher, display_name="New", email=email, member_role=role)

    def rights(self, email: str) -> dict:
        return deps.governance_engine.rights_of(COLLEGE, email, self.member(email)["role"])


class TestNobodyGivesMore(ChargeCase):
    def test_a_role_holds_only_what_its_maker_may_do(self) -> None:
        role = self.make(book_rooms="yes", manage_repairs="yes")["role_id"]
        self.assertEqual(self.give(self.student_email, role).status_code, 200)
        self.assertEqual(self.book(self.student).status_code, 200)
        said = self.make(name="Too much", status=403, manage_rooms="yes", see_reports="yes", book_rooms="yes")["detail"]
        self.assertIn(MORE, said)
        self.assertIn("Change buildings and rooms, See reports and older records", said)
        self.assertNotIn("Book rooms", said)
        self.make(name="In part", status=403, take_attendance="yes")  # teachers have only a part of it, and a role gives all of it
        self.refused(self.change(role, permissions={"manage_rooms": "ALLOW"}), 403, MORE)
        self.assertEqual(deps.governance_engine._ensure_state()["org_custom_roles"][COLLEGE][role]["permissions"]["manage_repairs"], "ALLOW")

    def test_not_through_a_role_above_or_a_copy(self) -> None:
        strong = self.role("Dean", approve_plans="yes")  # made by the admin
        self.refused(self.post(f"{ORG}/custom-roles", self.teacher, name="Under the dean", parent_role_id=strong, permissions={}), 403)
        mine = self.make()["role_id"]
        for asked in (self.change(mine, parent_role_id=strong), self.post(f"{ORG}/custom-roles/{strong}/duplicate", self.teacher), self.change(strong, name="Mine now"),
                      self.call("PATCH", f"{ORG}/custom-roles/{strong}/status", self.teacher, {"tenant_id": COLLEGE, "status": "INACTIVE"}),
                      self.call("DELETE", f"{ORG}/custom-roles/{strong}", self.teacher, tenant_id=COLLEGE), self.call("GET", f"{ORG}/custom-roles/{strong}/preview", self.teacher, tenant_id=COLLEGE),
                      self.give(self.student_email, strong)):
            self.assertEqual(asked.status_code, 403, asked.text)
        # even if it stood there from before, it gives nothing that the person in charge has not got
        deps.governance_engine._ensure_state()["org_custom_roles"][COLLEGE][mine]["parent_role_id"] = strong
        self.give(self.student_email, mine)
        self.assertNotIn("approve_plans", self.rights(self.student_email))

    def test_only_to_people_in_their_charge_and_never_to_themselves(self) -> None:
        role = self.make(book_rooms="yes")["role_id"]
        for email in (self.teacher_email, self.manager_email):
            self.refused(self.give(email, role), 403, "in your charge")
        self.refused(self.give(self.student_email, role, individual_permissions={"manage_rooms": "ALLOW"}), 403)
        self.assertEqual(self.student_email in [m["email"] for m in self.seen()["members"]], True)
        self.assertNotIn(self.manager_email, [m["email"] for m in self.seen()["members"]])
        manager = self.member(self.manager_email)["member_id"]
        self.assertEqual(self.call("GET", f"{ORG}/members/{manager}/permission-evaluation", self.teacher, tenant_id=COLLEGE).status_code, 403)

    def test_what_the_admin_gave_stays(self) -> None:
        given = self.role("Given by the admin", ask_visitors="yes")
        self.set(self.student_email, [given], report_faults="no")
        role = self.make(book_rooms="yes")["role_id"]
        self.assertEqual(self.give(self.student_email, role).status_code, 200)
        self.assertEqual(self.rights(self.student_email), {"ask_visitors": True, "report_faults": False, "book_rooms": True})
        self.assertEqual(self.give(self.student_email).status_code, 200)
        self.assertEqual(self.rights(self.student_email), {"ask_visitors": True, "report_faults": False})

    def test_nobody_invites_or_makes_somebody_above_themselves(self) -> None:
        made = self.invite("new@example.com", "INSTRUCTOR")
        self.assertEqual((made.status_code, self.member("new@example.com")["in_charge"]), (200, self.teacher_email), made.text)
        self.set(self.student_email, manage_people="yes", make_roles="yes")
        self.refused(self.invite("more@example.com", "INSTRUCTOR", self.student), 403, MORE)
        self.assertEqual(self.invite("fellow@example.com", "STANDARD_USER", self.student).status_code, 200)
        fellow = self.member("fellow@example.com")["member_id"]
        raise_them = self.call("PATCH", f"{ORG}/members/{fellow}", self.student, {"tenant_id": COLLEGE, "member_role": "INSTRUCTOR"})
        self.refused(raise_them, 403, MORE)
        boss = self.member(self.teacher_email)["member_id"]
        for asked in (self.call("PATCH", f"{ORG}/members/{boss}", self.student, {"tenant_id": COLLEGE, "member_role": "STANDARD_USER"}),
                      self.call("DELETE", f"{ORG}/members/{boss}", self.student, tenant_id=COLLEGE)):
            self.assertEqual(asked.status_code, 403, asked.text)
        # what is forbidden for the teacher they cannot hand on with a basic role either
        self.set(self.teacher_email, make_roles="yes", manage_people="yes", book_rooms="no")
        self.refused(self.invite("other@example.com", "INSTRUCTOR"), 403, "Book rooms")

    def test_who_is_in_charge_is_for_the_admin(self) -> None:
        self.set(self.manager_email, manage_people="yes")
        member = self.member(self.student_email)["member_id"]
        for who in (self.teacher, self.manager):
            self.assertEqual(self.call("PATCH", f"{ORG}/members/{member}", who, {"tenant_id": COLLEGE, "in_charge": self.manager_email}).status_code, 403)
        self.in_charge(self.teacher_email, self.student_email, 400)  # in a circle
        self.in_charge(self.teacher_email, self.teacher_email, 400)
        self.in_charge(self.student_email, "nobody@example.com", 400)
        self.in_charge(self.manager_email, self.teacher_email, 400)  # they may do more
        self.in_charge(self.student_email, "")
        self.assertEqual(self.member(self.student_email)["in_charge"], None)

    def test_everybody_with_a_role_in_one_go(self) -> None:
        role = self.make(book_rooms="yes")["role_id"]
        given = self.role("Given by the admin", ask_visitors="yes")
        self.set(self.manager_email, [given])
        self.set(self.student_email, [given])
        put = lambda who, *emails: self.call("PUT", f"{ORG}/custom-roles/{role}/people", who, {"tenant_id": COLLEGE, "member_ids": [self.member(e)["member_id"] for e in emails]})  # noqa: E731
        self.refused(put(self.teacher, self.student_email, self.manager_email), 403, "not in your charge")
        self.assertEqual(self.member(self.student_email)["custom_role_ids"], [given])
        self.assertEqual(put(self.teacher, self.student_email).json()["people"], 1)
        self.assertEqual(put(self.admin, self.student_email, self.manager_email).json()["people"], 2)
        self.assertEqual(put(self.teacher).json()["people"], 1)  # the manager is not theirs, and keeps it
        self.assertEqual((self.member(self.student_email)["custom_role_ids"], self.member(self.manager_email)["custom_role_ids"]), ([given], [given, role]))
        self.assertEqual(self.call("PUT", f"{ORG}/custom-roles/{given}/people", self.teacher, {"tenant_id": COLLEGE, "member_ids": []}).status_code, 403)
        self.call("PATCH", f"{ORG}/custom-roles-policy", self.admin, {"tenant_id": COLLEGE, "allow_multiple_custom_roles": False})
        self.refused(put(self.teacher, self.student_email), 400, "One person can have one extra role")

    def test_the_settings_of_the_institution_stay_with_the_admin(self) -> None:
        for asked in (self.call("PATCH", f"{ORG}/security-restrictions", self.teacher, {"tenant_id": COLLEGE, "restricted_permissions": []}),
                      self.call("PATCH", f"{ORG}/custom-roles-policy", self.teacher, {"tenant_id": COLLEGE, "allow_multiple_custom_roles": True}),
                      self.call("GET", f"{ORG}/permission-audit", self.teacher, tenant_id=COLLEGE)):
            self.assertEqual(asked.status_code, 403, asked.text)
        self.assertEqual(self.call("GET", f"{ORG}/custom-roles", self.student, tenant_id=COLLEGE).status_code, 403)


class TestNobodyKeepsMore(ChargeCase):
    def setUp(self) -> None:
        super().setUp()
        self.mine = self.make(manage_repairs="yes", book_rooms="yes")["role_id"]
        self.give(self.student_email, self.mine)
        self.assertEqual(self.rights(self.student_email), {"manage_repairs": True, "book_rooms": True})

    def test_what_the_person_in_charge_loses_is_gone_at_once(self) -> None:
        self.set(self.teacher_email, make_roles="yes")
        self.assertEqual(self.rights(self.student_email), {"book_rooms": True})
        self.assertEqual(self.post("/api/v1/work-orders", self.student, space_id="A101", description="Lamp").status_code, 403)
        role = next(r for r in self.seen()["roles"] if r["role_id"] == self.mine)
        self.assertEqual(role["not_counting"], ["manage_repairs"])
        self.forbid_for_all("book_rooms")
        self.assertEqual(self.rights(self.student_email), {"book_rooms": False})

    def test_it_holds_through_several_people(self) -> None:
        """The admin, the teacher, the student, and somebody the student added."""
        role = self.make(name="Second", make_roles="yes", manage_people="yes", manage_repairs="yes")["role_id"]
        self.give(self.student_email, role)
        self.assertEqual(self.invite("third@example.com", "STANDARD_USER", self.student).status_code, 200)
        third = self.make(self.student, "Third", manage_repairs="yes")["role_id"]
        self.assertEqual(self.give("third@example.com", third, who=self.student).status_code, 200)
        self.assertEqual(self.rights("third@example.com"), {"manage_repairs": True})
        self.assertIn("third@example.com", [m["email"] for m in self.seen()["members"]])  # the teacher is in charge of them too
        self.set(self.teacher_email, make_roles="yes", manage_people="yes")
        self.assertEqual(self.rights("third@example.com"), {})
        self.assertEqual(self.make(self.student, "Again", 403, manage_repairs="yes")["detail"].count(MORE), 1)

    def test_when_they_leave_their_people_and_roles_go_one_up_with_no_right_more(self) -> None:
        self.set(self.teacher_email, make_roles="yes")  # repairs are taken away, then they leave
        self.call("DELETE", f"{ORG}/members/{self.member(self.teacher_email)['member_id']}", self.admin, tenant_id=COLLEGE)
        self.assertEqual(self.member(self.student_email)["in_charge"], None)
        role = next(r for r in self.seen(self.admin)["roles"] if r["role_id"] == self.mine)
        self.assertEqual((role["in_charge"], role["permissions"]["manage_repairs"], role["permissions"]["book_rooms"]), (None, "INHERIT", "ALLOW"))
        self.assertEqual(self.rights(self.student_email), {"book_rooms": True})

    def test_a_lower_basic_role_is_not_in_charge_of_higher_ones(self) -> None:
        self.invite("new@example.com", "INSTRUCTOR")
        self.call("PATCH", f"{ORG}/members/{self.member(self.teacher_email)['member_id']}", self.admin, {"tenant_id": COLLEGE, "member_role": "STANDARD_USER"})
        self.assertEqual((self.member("new@example.com")["in_charge"], self.member(self.student_email)["in_charge"]), (None, self.teacher_email))

    def test_more_from_the_admin_means_the_admin_is_in_charge(self) -> None:
        self.set(self.student_email, [self.mine], approve_plans="yes")
        self.assertEqual((self.rights(self.student_email)["approve_plans"], self.member(self.student_email)["in_charge"]), (True, None))

    def test_somebody_who_is_not_there_gives_nothing(self) -> None:
        deps.governance_engine._ensure_state()["org_custom_roles"][COLLEGE][self.mine]["in_charge"] = "gone@example.com"
        self.assertEqual(self.rights(self.student_email), {})

    def test_the_admin_can_take_a_role_over_and_hand_it_out(self) -> None:
        self.assertEqual(self.change(self.mine, self.admin, permissions={"manage_rooms": "ALLOW"}).status_code, 403)  # not while the teacher is in charge of it
        taken = self.change(self.mine, self.admin, in_charge="", permissions={"manage_rooms": "ALLOW"})
        self.assertEqual((taken.status_code, taken.json()["in_charge"]), (200, None), taken.text)
        self.assertEqual(self.rights(self.student_email), {"manage_rooms": True})
        self.assertNotIn(self.mine, [r["role_id"] for r in self.seen()["roles"]])
        self.refused(self.change(self.mine, self.admin, in_charge=self.teacher_email), 403, MORE)
        self.assertEqual(self.change(self.mine, self.admin, in_charge=self.teacher_email, permissions={"book_rooms": "ALLOW"}).status_code, 200)

    def test_the_page_gets_what_it_needs(self) -> None:
        seen = self.seen()
        mine = {p["key"] for p in seen["permission_catalog"] if p["mine"]}
        self.assertEqual({"make_roles", "manage_repairs", "book_rooms"} <= mine, True)
        self.assertEqual({"manage_rooms", "take_attendance"} & mine, set())
        self.assertEqual((seen["helper"], seen["permission_change_history"], [r["role_id"] for r in seen["roles"]]), (True, [], [self.mine]))
        self.assertEqual(self.state(self.teacher)["my_rights"]["make_roles"], True)
        everything = self.seen(self.admin)
        self.assertEqual((everything["helper"], all(p["mine"] for p in everything["permission_catalog"])), (False, True))
        self.assertEqual(next(r for r in everything["roles"] if r["role_id"] == self.mine)["in_charge_name"], self.member(self.teacher_email)["display_name"])
        self.assertEqual(everything["permission_change_history"][0]["by"], self.member(self.teacher_email)["display_name"])

    def waits(self) -> dict:
        return {p["key"]: p["waits_for"] for p in self.seen(self.admin)["permission_catalog"] if p["waits_for"]}

    def test_a_right_that_does_nothing_yet_says_why(self) -> None:
        """Gemini, 29 December: a student got "Look after the lists of students" and found no Attendance, because attendance is off to begin with."""
        about_students = {"take_attendance", "see_attendance", "student_lists"}
        self.assertEqual(set(self.waits()), about_students)
        self.assertIn("switched off", self.waits()["student_lists"])
        self.assertIn("under Attendance", self.waits()["student_lists"])
        on = self.call("PUT", f"/api/v1/attendance/{COLLEGE}/settings", self.admin, {"students": True})
        self.assertEqual(on.status_code, 200, on.text)
        self.assertEqual(self.waits(), {})
        self.set(self.student_email, student_lists="yes")
        self.assertEqual(self.call("GET", f"/api/v1/attendance/{COLLEGE}/groups", self.student).status_code, 200)
        self.store.organizations[COLLEGE]["parts_off"] = ["visitors", "attendance", "exams"]
        self.addCleanup(self.store.organizations[COLLEGE].pop, "parts_off", None)
        self.assertEqual(set(self.waits()), about_students | {"ask_visitors", "manage_visitors"})  # plans for rooms can still be approved
        self.assertIn("Records and settings", self.waits()["ask_visitors"])


class TestTwoWindows(ChargeCase):
    def test_the_second_one_does_not_wipe_out_the_first(self) -> None:
        role = self.make(name="Lab", manage_repairs="yes")
        both_saw = role["updated_at"]
        first = self.change(role["role_id"], name="Lab one", seen=both_saw)
        self.assertEqual(first.status_code, 200, first.text)
        self.refused(self.change(role["role_id"], name="Lab two", permissions={"book_rooms": "ALLOW"}, seen=both_saw), 409, "changed since you opened it")
        kept = next(r for r in self.seen()["roles"] if r["role_id"] == role["role_id"])
        self.assertEqual((kept["name"], kept["permissions"]["manage_repairs"]), ("Lab one", "ALLOW"))
        self.assertEqual(self.change(role["role_id"], name="Lab two", seen=kept["updated_at"]).status_code, 200)

    def test_who_has_it_counts_as_a_change_too(self) -> None:
        role = self.make(name="Lab", manage_repairs="yes")
        people = f"{ORG}/custom-roles/{role['role_id']}/people"
        given = self.call("PUT", people, self.teacher, {"tenant_id": COLLEGE, "member_ids": [self.member(self.student_email)["member_id"]]})
        self.assertEqual(given.status_code, 200, given.text)
        self.refused(self.change(role["role_id"], name="Other", seen=role["updated_at"]), 409, "changed since you opened it")

    def test_a_role_without_a_text_has_none(self) -> None:
        self.assertEqual(self.make(name="Lab", manage_repairs="yes")["description"], "")
        old = deps.governance_engine._ensure_state()["org_custom_roles"][COLLEGE]
        role = next(iter(old.values()))
        role["description"] = f"Custom organisational role: {role['name']}"  # as it was written until 29 December
        self.assertEqual([r["description"] for r in self.seen()["roles"]], [""])


class TestSeveralAtOnce(ChargeCase):
    def test_the_admin_puts_several_people_into_somebodys_charge(self) -> None:
        ids = [self.member(e)["member_id"] for e in (self.student_email, self.manager_email)]
        path = f"{ORG}/in-charge"
        body = {"tenant_id": COLLEGE, "member_ids": ids, "in_charge": self.teacher_email}
        self.refused(self.call("PUT", path, self.teacher, body), 403, "admin")
        self.refused(self.call("PUT", path, self.admin, {**body, "in_charge": "nobody@example.com"}), 400, "belongs to your institution")
        self.refused(self.call("PUT", path, self.admin, body), 400, MORE)  # a teacher is not in charge of a facility manager
        self.assertEqual(self.member(self.manager_email).get("in_charge"), None)
        self.in_charge(self.student_email, "")
        self.refused(self.call("PUT", path, self.admin, body), 400, MORE)
        self.assertIsNone(self.member(self.student_email)["in_charge"])  # all of them or nobody
        done = self.call("PUT", path, self.admin, {**body, "member_ids": ids[:1], "in_charge": ""})
        self.assertEqual((done.status_code, done.json()["people"], self.member(self.student_email)["in_charge"]), (200, 1, None), done.text)
        self.assertEqual(self.call("PUT", path, self.admin, {**body, "member_ids": ids[:1]}).status_code, 200)
        self.assertEqual(self.member(self.student_email)["in_charge"], self.teacher_email)
