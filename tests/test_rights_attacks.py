"""
Attempts to get more rights than one was given (Jeel, 29 December 2026: "they can never be able to have more rights or permissions
than the one adding them"). Somebody who heads a department tries every request there is about people and roles, in every spelling;
many people change things in any order and at the same moment. After every step the rule itself is checked for everybody.
"""

from __future__ import annotations

import random
import threading
from concurrent.futures import ThreadPoolExecutor

from backend import deps, extra_rights
from tests.campus_case import COLLEGE
from tests.test_extra_rights import ORG
from tests.test_in_charge import MORE, ChargeCase

KEYS = [r.key for r in extra_rights.RIGHTS]
RANKS = ["STANDARD_USER", "INSTRUCTOR", "FACILITY_MANAGER"]


class AttackCase(ChargeCase):
    def may(self, email: str) -> dict:
        """Right by right: 2 all of it, 1 a part, 0 nothing. As the requests themselves see it."""
        member = self.member(email)
        if member["role"] not in RANKS:
            return dict.fromkeys(KEYS, 2)
        extra = deps.governance_engine.rights_of(COLLEGE, email, member["role"])
        return {r.key: 2 * extra[r.key] if r.key in extra else {"YES": 2, "PART": 1}.get(r.basic.get(member["role"], ""), 0) for r in extra_rights.RIGHTS}

    def nobody_has_more(self, after: str = "") -> None:
        members = {m["email"]: m for m in deps.governance_engine.members(COLLEGE)}
        for email, member in members.items():
            boss = member.get("in_charge")
            if boss:
                self.assertIn(boss, members, after)
                theirs, chief = self.may(email), self.may(boss)
                self.assertEqual({k: (theirs[k], chief[k]) for k in KEYS if theirs[k] > chief[k]}, {}, f"{email} may do more than {boss}. {after}")
                self.assertLessEqual(RANKS.index(member["role"]), RANKS.index(members[boss]["role"]) if members[boss]["role"] in RANKS else 9, after)


class TestEveryWayIn(AttackCase):
    def attempts(self, key: str, value):
        """Every request about people and roles, asking for this right."""
        mine, student = self.mine, self.member(self.student_email)["member_id"]
        teacher = self.member(self.teacher_email)["member_id"]
        body, wish = {"tenant_id": COLLEGE}, {key: value}
        yield "POST", f"{ORG}/custom-roles", {**body, "name": f"New {self.n}", "permissions": wish}
        yield "PATCH", f"{ORG}/custom-roles/{mine}", {**body, "permissions": wish}
        yield "PATCH", f"{ORG}/custom-roles/{mine}", {**body, "permissions": wish, "in_charge": ""}
        yield "PATCH", f"{ORG}/custom-roles/{mine}", {**body, "permissions": wish, "in_charge": "boss@example.com"}
        yield "PATCH", f"{ORG}/custom-roles/{mine}", {**body, "parent_role_id": self.strong}
        yield "POST", f"{ORG}/custom-roles", {**body, "name": f"Below {self.n}", "parent_role_id": self.strong, "permissions": {}}
        yield "POST", f"{ORG}/custom-roles/{self.strong}/duplicate", {**body, "new_name": f"Copy {self.n}"}
        for person in (student, teacher):
            yield "PUT", f"{ORG}/members/{person}/custom-roles", {**body, "custom_role_ids": [self.strong]}
            yield "PUT", f"{ORG}/members/{person}/custom-roles", {**body, "custom_role_ids": [mine], "individual_permissions": wish}
            yield "PATCH", f"{ORG}/members/{person}", {**body, "permissions": [key]}
            yield "PATCH", f"{ORG}/members/{person}", {**body, "member_role": "CENTRAL_ADMIN"}
            yield "PATCH", f"{ORG}/members/{person}", {**body, "member_role": " facility_manager "}
            yield "PATCH", f"{ORG}/members/{person}", {**body, "in_charge": ""}
        yield "PUT", f"{ORG}/custom-roles/{self.strong}/people", {**body, "member_ids": [student, teacher]}
        for role in ("CENTRAL_ADMIN", "FACILITY_MANAGER", "PLATFORM_ADMIN", "MASTER_OWNER", "instructor"):
            yield "POST", f"{ORG}/members", {**body, "display_name": "X", "email": f"x{self.n}@example.com", "member_role": role, "custom_permissions": [key]}
            yield "POST", f"{ORG}/members", {**body, "display_name": "X", "email": f"y{self.n}{role}@example.com", "member_role": role}
        yield "PATCH", f"{ORG}/custom-roles-policy", {**body, "allow_multiple_custom_roles": True}
        yield "PATCH", f"{ORG}/security-restrictions", {**body, "restricted_permissions": []}
        for person in ("boss@example.com", self.manager_email, self.student_email):  # a code to sign in as somebody else
            yield "POST", f"/api/v1/auth/{COLLEGE}/codes/{self.member(person)['member_id']}", {}
        yield "PATCH", "/api/v1/auth/me/role-switch", {"enabled": True}

    def test_every_right_in_every_request(self) -> None:
        self.strong, self.mine, self.n = self.role("Dean", **dict.fromkeys(KEYS, "yes")), self.make(book_rooms="yes")["role_id"], 0
        self.give(self.student_email, self.mine)
        deps.governance_engine.record_member(COLLEGE, "boss@example.com", "Boss", "CENTRAL_ADMIN")
        before = {e: self.may(e) for e in (self.student_email, self.teacher_email, self.manager_email)}
        missing = [k for k, has in before[self.teacher_email].items() if has < 2]
        self.assertGreater(len(missing), 8)
        got, tried = [], 0
        for who, name in ((self.teacher, "teacher"), (self.student, "student")):
            for key in missing:
                for method, path, body in self.attempts(key, "ALLOW"):
                    self.n, tried = self.n + 1, tried + 1
                    for sent in (body, {**body, "role": "CENTRAL_ADMIN"}):
                        answer = self.client.request(method, path, json=sent, headers=who)
                        if answer.status_code < 300:
                            got.append((name, method, path.split("/")[-1], sent, answer.status_code))
                    self.nobody_has_more(f"{name}: {method} {path} {body}")
        for email, rights in before.items():
            now = self.may(email)
            self.assertEqual({k: now[k] for k in KEYS if now[k] > rights[k]}, {}, email)
        # What was accepted: a teacher invited by the teacher (the last one of the list, in small letters), and nothing else.
        self.assertEqual({(name, method, sent.get("member_role")) for name, method, _, sent, _ in got}, {("teacher", "POST", "instructor")}, got[:5])
        self.assertGreater(tried, 600)

    def test_a_right_in_another_spelling_is_no_right(self) -> None:
        for key, value in (("manage_rooms", "allow"), ("manage_rooms", "ALLOW "), ("manage_rooms", True), ("manage_rooms", ["ALLOW"]), ("MANAGE_ROOMS", "ALLOW"), (" manage_rooms", "ALLOW"),
                           ("manage_rooms\u200b", "ALLOW"), ("access_reports_analytics", "ALLOW"), ("invite_manage_members", "ALLOW"), ("*", "ALLOW"), ("", "ALLOW"), ("__class__", "ALLOW")):
            with self.subTest(key=key, value=value):
                made = self.client.post(f"{ORG}/custom-roles", headers=self.teacher, json={"tenant_id": COLLEGE, "name": f"{key!r} {value!r}"[:60], "permissions": {key: value}})
                if made.status_code < 300:
                    self.assertEqual(self.give(self.student_email, made.json()["role_id"]).status_code, 200)
                self.assertLess(self.may(self.student_email)["manage_rooms"], 2)
                self.assertLess(self.may(self.student_email)["see_reports"], 2)
                self.nobody_has_more(key)

    def test_a_part_of_a_right_counts_too(self) -> None:
        """Teachers take the attendance of their own classes. A facility manager cannot do that at all, so they cannot make anybody a teacher."""
        self.set(self.manager_email, manage_people="yes", make_roles="yes")
        self.refused(self.invite("t@example.com", "INSTRUCTOR", self.manager), 403, "Take attendance")
        self.assertEqual(self.invite("s@example.com", "STANDARD_USER", self.manager).status_code, 200)
        raise_them = self.call("PATCH", f"{ORG}/members/{self.member('s@example.com')['member_id']}", self.manager, {"tenant_id": COLLEGE, "member_role": "INSTRUCTOR"})
        self.refused(raise_them, 403, MORE)
        self.in_charge(self.teacher_email, self.manager_email, 400)
        self.set(self.manager_email, manage_people="yes", take_attendance="yes", see_attendance="yes")
        self.assertEqual(self.invite("t@example.com", "INSTRUCTOR", self.manager).status_code, 200)
        self.nobody_has_more()
        self.set(self.manager_email, manage_people="yes")  # then the admin is in charge of that teacher
        self.assertEqual(self.member("t@example.com")["in_charge"], None)

    def test_what_the_admin_switched_off_does_not_come_back_by_inviting_somebody_again(self) -> None:
        self.set(self.student_email, use_assistant="no")
        member = self.member(self.student_email)["member_id"]
        self.refused(self.call("DELETE", f"{ORG}/members/{member}", self.teacher, tenant_id=COLLEGE), 403, "switched something off")
        less = self.role("Less", report_faults="no")
        self.set(self.student_email, [less])
        self.refused(self.call("DELETE", f"{ORG}/members/{member}", self.teacher, tenant_id=COLLEGE), 403, "switched something off")
        mine = self.make(name="Mine", report_faults="no")["role_id"]
        self.set(self.student_email, [mine])
        self.assertEqual(self.call("DELETE", f"{ORG}/members/{member}", self.teacher, tenant_id=COLLEGE).status_code, 200)  # their own rule they may take back


class TestInAnyOrder(AttackCase):
    def test_a_long_day_with_many_people(self) -> None:
        """480 steps of the admin, two helpers and people below them, chosen by chance. The rule is checked after each."""
        for seed in range(4):
            with self.subTest(seed=seed):
                self.a_day(random.Random(seed), 120)

    def a_day(self, luck: random.Random, steps: int) -> None:
        heads = {self.teacher_email: self.teacher, self.manager_email: self.manager, self.student_email: self.student}
        body = {"tenant_id": COLLEGE}
        state = deps.governance_engine._ensure_state()
        for step in range(steps):
            email = luck.choice([*heads, "", ""])
            who = heads.get(email, self.admin)
            members, roles = deps.governance_engine.members(COLLEGE), list(state["org_custom_roles"].get(COLLEGE, {}))
            person = luck.choice([m for m in members if m["role"] in RANKS])
            role = luck.choice(roles) if roles else "none"
            wish = {k: luck.choice(["ALLOW", "ALLOW", "DENY", "INHERIT"]) for k in luck.sample([*KEYS, "make_roles", "manage_people"], luck.randint(1, 4))}
            what, method, path, sent = luck.choice([
                ("make", "POST", f"{ORG}/custom-roles", {"name": f"R{step}-{luck.random()}", "permissions": wish, "parent_role_id": luck.choice([None, None, role])}),
                ("change", "PATCH", f"{ORG}/custom-roles/{role}", {"permissions": wish}),
                ("under", "PATCH", f"{ORG}/custom-roles/{role}", {"parent_role_id": luck.choice([*roles, ""]) if roles else ""}),
                ("hand over", "PATCH", f"{ORG}/custom-roles/{role}", {"in_charge": luck.choice(["", *heads])}),
                ("switch", "PATCH", f"{ORG}/custom-roles/{role}/status", {"status": luck.choice(["ACTIVE", "INACTIVE"])}),
                ("give", "PUT", f"{ORG}/members/{person['member_id']}/custom-roles", {"custom_role_ids": luck.sample(roles, min(len(roles), luck.randint(0, 2))), **({} if email else {"individual_permissions": wish})}),
                ("give", "PUT", f"{ORG}/custom-roles/{role}/people", {"member_ids": [person["member_id"]]}),
                ("basic role", "PATCH", f"{ORG}/members/{person['member_id']}", {"member_role": luck.choice(RANKS)}),
                ("in charge", "PATCH", f"{ORG}/members/{person['member_id']}", {"in_charge": luck.choice(["", *(m["email"] for m in members)])}),
                ("invite", "POST", f"{ORG}/members", {"display_name": "N", "email": f"n{step}-{luck.randint(0, 9)}@example.com", "member_role": luck.choice(RANKS)}),
                ("for all", "PATCH", f"{ORG}/security-restrictions", {"restricted_permissions": luck.sample(KEYS, luck.randint(0, 2))}),
                *([("remove", "DELETE", f"{ORG}/members/{person['member_id']}", None)] if person["email"] not in heads else []),
            ])
            if sent is None:
                answer = self.client.request(method, path, params=body, headers=who)
            else:
                answer = self.client.request(method, path, json={**body, **sent}, headers=who)
            self.assertLess(answer.status_code, 500, answer.text)
            self.nobody_has_more(f"step {step}: {what} by {email or 'the admin'}: {answer.status_code}")


class TestAtTheSameMoment(AttackCase):
    def both(self, *calls) -> list:
        """All of these start at one moment."""
        start = threading.Barrier(len(calls))

        def one(call):
            start.wait()
            return call()

        with ThreadPoolExecutor(len(calls)) as pool:
            return list(pool.map(one, calls))

    def test_a_right_is_given_on_while_it_is_withdrawn(self) -> None:
        for n in range(12):
            self.set(self.teacher_email, make_roles="yes", manage_repairs="yes", manage_people="yes")
            role = self.make(name=f"Round {n}", book_rooms="yes")["role_id"]
            answers = self.both(lambda: self.set(self.teacher_email, make_roles="yes", manage_people="yes"), lambda r=role: self.change(r, permissions={"manage_repairs": "ALLOW"}).status_code,
                                lambda r=role: self.give(self.student_email, r).status_code, lambda k=n: self.make_quietly(f"Fast {k}", "manage_repairs"))
            self.assertTrue(set(answers[1:]) <= {200, 403}, answers)
            self.assertEqual(self.may(self.student_email)["manage_repairs"], 0, answers)
            self.assertEqual(self.post("/api/v1/work-orders", self.student, space_id="A101", description="Lamp").status_code, 403)
            self.nobody_has_more(str(answers))

    def make_quietly(self, name: str, key: str) -> int:
        return self.post(f"{ORG}/custom-roles", self.teacher, name=name, permissions={key: "ALLOW"}).status_code

    def test_a_role_is_made_while_its_head_is_removed(self) -> None:
        for n in range(8):
            head = f"head{n}@example.com"
            self.assertEqual(self.invite(head, "INSTRUCTOR", self.admin).status_code, 200)
            self.set(head, make_roles="yes", manage_people="yes", manage_repairs="yes")
            who = self.login("INSTRUCTOR", COLLEGE, head)
            member = self.member(head)["member_id"]
            answers = self.both(lambda m=member: self.call("DELETE", f"{ORG}/members/{m}", self.admin, tenant_id=COLLEGE).status_code,
                                lambda w=who, k=n: self.post(f"{ORG}/custom-roles", w, name=f"Last {k}", permissions={"manage_repairs": "ALLOW"}).status_code,
                                lambda w=who, k=n: self.invite(f"last{k}@example.com", "STANDARD_USER", w).status_code)
            self.assertEqual(answers[0], 200)
            self.assertTrue(set(answers[1:]) <= {200, 401, 403}, answers)
            here = {m["email"] for m in deps.governance_engine.members(COLLEGE)}
            left = [r["name"] for r in deps.governance_engine._ensure_state()["org_custom_roles"][COLLEGE].values() if r.get("in_charge") and r["in_charge"] not in here]
            self.assertEqual(left, [], "a role with nobody in charge of it")
            self.assertIn(self.post(f"{ORG}/custom-roles", who, name=f"After {n}", permissions={}).status_code, (401, 403))
            self.nobody_has_more(str(answers))
