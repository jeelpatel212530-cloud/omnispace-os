"""Who belongs to an institution, and what each of them can open."""

from __future__ import annotations

import unittest
from unittest.mock import patch

import backend.main as main_mod
from backend.auth import AuthError
from tests.test_access_control import HOME, OTHER, AccessControlCase

PEOPLE = f"/api/v1/governance/org/{OTHER}/members"


class PeopleCase(AccessControlCase):
    def setUp(self) -> None:
        super().setUp()
        self.am.invite_only, self._invite = True, self.am.invite_only
        self.addCleanup(setattr, self.am, "invite_only", self._invite)
        self.admin = self.login("CENTRAL_ADMIN", OTHER, "apex.admin@example.com")

    def invite_and_join(self, email: str, role: str) -> dict:
        body = {"tenant_id": OTHER, "role": "CENTRAL_ADMIN", "display_name": email.split("@")[0], "email": email, "member_role": role}
        res = self.call("POST", PEOPLE, self.admin, body)
        self.assertEqual(res.status_code, 200, res.text)
        user = self.am.upsert_login_user({"email": email})
        self.member_id = res.json()["member_id"]
        return {"Authorization": f"Bearer {self.am.issue_session_token(user)}"}

    def me(self, headers: dict) -> dict:
        return self.call("GET", "/api/auth/me", headers).json()

    def roster(self) -> dict:
        return {m["email"]: m for m in main_mod.governance_engine._ensure_state()["org_members"][OTHER]}


class TestOneListOfPeople(PeopleCase):
    def test_removing_someone_ends_their_access(self) -> None:
        nisha = self.invite_and_join("nisha@example.com", "STANDARD_USER")
        self.assertEqual(self.call("GET", "/api/v1/state", nisha, tenant_id=OTHER).status_code, 200)
        self.assertEqual(self.call("DELETE", f"{PEOPLE}/{self.member_id}", self.admin, tenant_id=OTHER).status_code, 200)
        self.assertEqual(self.call("GET", "/api/v1/state", nisha, tenant_id=OTHER).status_code, 401)
        with self.assertRaises(AuthError):
            self.am.upsert_login_user({"email": "nisha@example.com"})

    def test_someone_removed_cannot_rejoin_through_the_college_domain(self) -> None:
        self.am.allowed_domains, saved = {"example.com": OTHER}, self.am.allowed_domains
        self.addCleanup(setattr, self.am, "allowed_domains", saved)
        self.invite_and_join("nisha@example.com", "STANDARD_USER")
        self.call("DELETE", f"{PEOPLE}/{self.member_id}", self.admin, tenant_id=OTHER)
        with self.assertRaises(AuthError):
            self.am.upsert_login_user({"email": "nisha@example.com"})
        self.invite_and_join("nisha@example.com", "INSTRUCTOR")
        self.assertEqual(self.db.get_user("nisha@example.com")["role"], "INSTRUCTOR")

    def test_a_new_role_applies_at_the_next_request(self) -> None:
        meera = self.invite_and_join("meera@example.com", "INSTRUCTOR")
        self.call("PATCH", f"{PEOPLE}/{self.member_id}", self.admin, {"tenant_id": OTHER, "role": "CENTRAL_ADMIN", "member_role": "FACILITY_MANAGER"})
        self.assertEqual(self.me(meera)["user"]["role"], "FACILITY_MANAGER")
        self.call("PATCH", "/api/auth/users/meera@example.com", self.admin, {"role": "STANDARD_USER"})
        self.assertEqual(self.roster()["meera@example.com"]["role"], "STANDARD_USER")

    def test_everyone_who_joins_is_on_the_list(self) -> None:
        self.am.allowed_domains, saved = {"college.example": OTHER}, self.am.allowed_domains
        self.addCleanup(setattr, self.am, "allowed_domains", saved)
        self.am.upsert_login_user({"email": "new@college.example", "name": "New Student"})
        self.assertEqual(self.roster()["new@college.example"]["role"], "STANDARD_USER")

    def test_the_last_admin_stays(self) -> None:
        second = self.invite_and_join("second@example.com", "CENTRAL_ADMIN")
        second_id = self.member_id
        self.assertEqual(self.call("PATCH", "/api/auth/users/apex.admin@example.com", second, {"role": "STANDARD_USER"}).status_code, 200)
        for method, path, body in (
            ("DELETE", f"{PEOPLE}/{second_id}", None),
            ("PATCH", f"{PEOPLE}/{second_id}", {"tenant_id": OTHER, "role": "CENTRAL_ADMIN", "member_role": "INSTRUCTOR"}),
            ("PATCH", "/api/auth/users/second@example.com", {"role": "INSTRUCTOR"}),
        ):
            self.assertEqual(self.call(method, path, second, body, tenant_id=OTHER).status_code, 400)
        self.assertEqual(self.me(second)["user"]["role"], "CENTRAL_ADMIN")

    def test_the_admin_sees_who_has_not_joined_yet(self) -> None:
        self.invite_and_join("here@example.com", "INSTRUCTOR")
        self.call("POST", PEOPLE, self.admin, {"tenant_id": OTHER, "role": "CENTRAL_ADMIN", "display_name": "Later", "email": "later@example.com", "member_role": "INSTRUCTOR"})
        members = self.call("GET", f"/api/v1/governance/org/{OTHER}/workspace", self.admin, tenant_id=OTHER).json()["members"]
        joined = {m["email"]: m["joined"] for m in members}
        self.assertEqual((joined["here@example.com"], joined["later@example.com"]), (True, False))


class TestWhatStudentsAndTeachersCanOpen(PeopleCase):
    def test_a_student_cannot_open_staff_records_or_change_them(self) -> None:
        student = self.login("STANDARD_USER", OTHER, "s@example.com")
        base = {"tenant_id": OTHER, "role": "STANDARD_USER"}
        task = self.call("POST", f"/api/v1/org-workspace/{OTHER}/tasks", self.admin, {**base, "role": "CENTRAL_ADMIN", "title": "t"}).json()
        for method, path, body in (
            ("GET", f"/api/v1/notifications/{OTHER}/log", None),
            ("GET", f"/api/v1/notifications/{OTHER}/config", None),
            ("GET", f"/api/v1/voice/{OTHER}/audit", None),
            ("GET", f"/api/v1/vault/{OTHER}/status", None),
            ("GET", f"/api/v1/storage/{OTHER}/connections", None),
            ("POST", f"/api/v1/gatepasses/{OTHER}", {**base, "visitor_label": "v"}),
            ("PATCH", f"/api/v1/org-workspace/{OTHER}/tasks/{task['task_id']}", {**base, "stage": "Completed"}),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.call(method, path, student, body, tenant_id=OTHER).status_code, 403)

    def test_a_student_cannot_stop_a_repair_alarm(self) -> None:
        body = {"tenant_id": OTHER, "role": "CENTRAL_ADMIN", "space_id": "sp-ap101", "description": "fault"}
        made = self.call("POST", f"/api/v1/sla/{OTHER}/work-orders", self.admin, body).json()
        path = f"/api/v1/sla/{OTHER}/work-orders/{made['ticket_id']}/acknowledge"
        self.assertEqual(self.call("POST", path, self.login("STANDARD_USER", OTHER, "s@example.com"), tenant_id=OTHER).status_code, 403)
        self.assertEqual(self.call("POST", path, self.login("FACILITY_MANAGER", OTHER), tenant_id=OTHER).status_code, 200)

    def test_the_whole_platforms_database_is_not_an_institutions_business(self) -> None:
        for method, path, body in (
            ("GET", "/api/v1/ops/db-snapshots", None), ("POST", "/api/v1/ops/db-snapshot", {"role": "CENTRAL_ADMIN"}),
            ("GET", "/api/v1/persistence/status", None), ("GET", "/api/v1/ops/security-status", None),
        ):
            self.assertEqual(self.call(method, path, self.admin, body).status_code, 403)
        owner = self.login("MASTER_OWNER", HOME, "owner@example.com")
        self.assertEqual(self.call("GET", "/api/v1/ops/db-snapshots", owner).status_code, 200)

    def test_the_owner_sees_which_address_the_server_takes_for_theirs(self) -> None:
        """Behind Render or another entrance the owner has to find out whether TRUSTED_PROXY_HOPS is right."""
        owner = self.login("MASTER_OWNER", HOME, "owner@example.com")
        passed_on = {"X-Forwarded-For": "6.6.6.6, 203.0.113.7, 10.0.0.1"}  # the first was made up by the visitor, the last is an entrance
        for hops, taken in (("1", "10.0.0.1"), ("2", "203.0.113.7")):
            with patch.dict("os.environ", {"TRUSTED_PROXY_HOPS": hops}):
                res = self.client.get("/api/v1/ops/security-status", headers={**owner, **passed_on})
            self.assertEqual(res.json()["your_address"], {"taken": taken, "from_the_end": int(hops), "passed_on": ["6.6.6.6", "203.0.113.7", "10.0.0.1"]})

    def test_reset_is_refused_once_real_people_have_joined(self) -> None:
        owner = self.login("MASTER_OWNER", HOME, "owner@example.com")
        self.assertEqual(self.call("POST", "/api/v1/persistence/reset", owner).status_code, 409)


if __name__ == "__main__":
    unittest.main()
