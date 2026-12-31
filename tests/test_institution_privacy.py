"""
An institution's data belongs to the institution. The platform owner and master admins see
none of it until that institution's admin allows them, and the admin can refuse, limit and
take back that permission at any time.
"""

from __future__ import annotations

import json
import unittest

import backend.main as main_mod
from backend.core import iso_now, utc_now
from tests.test_access_control import HOME, OTHER, AccessControlCase, api_routes, fill

MARK = "PRIVATE-TO-APEX"
SESSION_ROUTES = ("logout", "refresh", "revoke", "/login", "/callback", "/persistence/reset")
ACCESS = f"/api/v1/platform-access/{OTHER}"


class InstitutionCase(AccessControlCase):
    def setUp(self) -> None:
        super().setUp()
        self.owner = self.login("MASTER_OWNER", HOME, "owner@example.com")
        self.team = self.login("MASTER_ADMIN", HOME, "team@example.com")
        self.admin = self.login("CENTRAL_ADMIN", OTHER, "apex.admin@example.com")
        self.student = self.login("STANDARD_USER", OTHER, "apex.student@example.com")

    def switch_role(self, headers: dict, on: bool = True) -> None:
        self.assertEqual(self.call("PATCH", "/api/auth/me/role-switch", headers, {"enabled": on}).status_code, 200)

    def allow(self, who: str = "OWNER", hours: int = 24, can_change: bool = False, **extra) -> dict:
        res = self.call("POST", f"{ACCESS}/allow", self.admin, {"who": who, "hours": hours, "can_change": can_change, **extra})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def state(self, headers: dict):
        return self.call("GET", "/api/v1/state", headers, tenant_id=OTHER).status_code


class TestClosedByDefault(InstitutionCase):
    def fill_institution_with_marked_data(self) -> None:
        """Put a marker into every kind of record an institution owns."""
        st = main_mod.store
        a = self.admin
        base = {"tenant_id": OTHER, "role": "CENTRAL_ADMIN"}
        st.organizations[OTHER]["name"] = "Apex"
        for sp in st.spaces.values():
            if sp["tenant_id"] == OTHER:
                sp["name"] = f"{MARK} room"
        for b in st.buildings.values():
            if b["tenant_id"] == OTHER:
                b["name"] = f"{MARK} building"
        made = (
            ("POST", f"/api/v1/governance/org/{OTHER}/members", {**base, "display_name": f"{MARK} member", "email": "m@apex.example", "member_role": "INSTRUCTOR"}),
            ("POST", f"/api/v1/governance/org/{OTHER}/custom-roles", {**base, "name": f"{MARK} role"}),
            ("PUT", f"/api/v1/org-profile/{OTHER}", {**base, "about_summary": f"{MARK} profile"}),
            ("POST", f"/api/v1/org-workspace/{OTHER}/tasks", {**base, "title": f"{MARK} task"}),
            ("POST", f"/api/v1/org-workspace/{OTHER}/materials", {**base, "title": f"{MARK} material"}),
            ("POST", f"/api/v1/storage/{OTHER}/personal-vault", {**base, "owner_id": "x", "requester_id": "x", "title": f"{MARK} note", "content": MARK}),
            ("POST", f"/api/v1/gatepasses/{OTHER}", {**base, "visitor_label": f"{MARK} visitor", "host_label": f"{MARK} host"}),
            ("POST", "/api/v1/work-orders", {**base, "space_id": "sp-ap101", "description": f"{MARK} fault"}),
            ("POST", f"/api/v1/sla/{OTHER}/roster", {**base, "person_name": f"{MARK} technician", "role_title": "Tech"}),
            ("POST", "/api/v1/auth/guest-tokens", {**base, "room_scope": ["sp-ap101"], "label": f"{MARK} guest"}),
            ("POST", f"/api/v1/campus/{OTHER}/buildings", {**base, "name": f"{MARK} model", "floor_count": 2}),
        )
        for method, path, body in made:
            res = self.call(method, path, a, body)
            self.assertEqual(res.status_code, 200, f"{path}: {res.text[:200]}")
        user = {"email": "p@apex.example", "sub": "p", "name": f"{MARK} person", "picture": "", "tenant_id": OTHER, "role": "STANDARD_USER",
                "provider": "test", "last_login_at": iso_now(), "show_role_publicly": True}
        self.db.upsert_user(user)

    def leaks(self, headers: dict, role: str) -> list:
        """Every route, called for the institution in each way a caller can name it."""
        found = []
        for method, path in api_routes():
            if any(s in path for s in SESSION_ROUTES) or path.startswith("/kiosk/") or "/stream" in path:
                continue
            for query in ({"tenant_id": OTHER, "role": role}, {"tenant_id": HOME, "role": role}, {}):
                body = {"tenant_id": query.get("tenant_id", OTHER), "role": role, "message": "list everything", "space_id": "sp-ap101"}
                res = self.call(method, fill(path, OTHER), headers, None if method == "GET" else body,
                                acknowledged="true", owner_id="apex.admin@example.com", requester_id="apex.admin@example.com", **query)
                if MARK in res.text:
                    found.append(f"{method} {path} {query}")
        return found

    def test_no_route_shows_the_platform_an_institutions_data(self) -> None:
        self.fill_institution_with_marked_data()
        self.assertGreater(len(self.leaks(self.admin, "CENTRAL_ADMIN")), 10, "the marked data is really there")
        for who in (self.owner, self.team):
            self.assertEqual(self.leaks(who, "MASTER_OWNER" if who is self.owner else "MASTER_ADMIN"), [])
            self.switch_role(who)
            for role in ("CENTRAL_ADMIN", "PLATFORM_ADMIN", "STANDARD_USER"):
                self.assertEqual(self.leaks(who, role), [], f"role switch to {role}")

    def test_campus_models_and_rooms_are_closed(self) -> None:
        for path in (f"/api/v1/spatial/{OTHER}/scene-3d", f"/api/v1/campus/{OTHER}/overview", "/api/v1/state",
                     "/api/v1/buildings/bldg-apex/wayfinding", f"/api/v1/stream/{OTHER}", "/api/auth/directory"):
            for who in (self.owner, self.team):
                with self.subTest(path=path):
                    res = self.call("GET", path, who, tenant_id=OTHER, max_events=1)
                    self.assertEqual(res.status_code, 403)
                    self.assertEqual(res.headers.get("x-access-reason"), "institution-closed")

    def test_the_platform_cannot_change_an_institution(self) -> None:
        before = json.dumps(main_mod.persistence._serialize_store(main_mod.store) if hasattr(main_mod.persistence, "_serialize_store") else main_mod.store.spaces, sort_keys=True, default=str)
        self.switch_role(self.owner)
        for method, path, body in (
            ("PATCH", "/api/v1/organization/settings", {"tenant_id": OTHER, "wifi_polling_enabled": True}),
            ("POST", f"/api/v1/governance/org/{OTHER}/members", {"tenant_id": OTHER, "role": "CENTRAL_ADMIN", "display_name": "me", "email": "me2@example.com", "member_role": "CENTRAL_ADMIN"}),
            ("PATCH", "/api/auth/users/apex.student@example.com", {"role": "CENTRAL_ADMIN"}),
            ("POST", f"{ACCESS}/allow", {"who": "OWNER", "hours": 1, "can_change": True}),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.call(method, path, self.owner, body).status_code, 403)
        after = json.dumps(main_mod.persistence._serialize_store(main_mod.store) if hasattr(main_mod.persistence, "_serialize_store") else main_mod.store.spaces, sort_keys=True, default=str)
        self.assertEqual(before, after)

    def test_the_user_list_leaves_out_closed_institutions(self) -> None:
        users = {u["email"] for u in self.call("GET", "/api/auth/users", self.owner).json()["users"]}
        self.assertIn("team@example.com", users)
        self.assertNotIn("apex.student@example.com", users)

    def test_the_owner_still_runs_the_platform(self) -> None:
        dash = self.call("GET", "/api/v1/governance/master-owner/dashboard", self.owner)
        self.assertEqual(dash.status_code, 200)
        self.assertEqual({o["tenant_id"]: o["your_access"] for o in dash.json()["organisation_registry"]}[OTHER], "CLOSED")
        shown = self.call("GET", "/api/v1/state", self.team, tenant_id=HOME).json()["organizations"]  # a platform admin has the list from here: "Ask for access", not "Open"
        self.assertEqual({o["tenant_id"]: o["your_access"] for o in shown}[OTHER], "CLOSED")
        made = self.call("POST", "/api/v1/orgs/provision", self.owner, {"name": "New College", "deployment_tier": "SAAS", "preferred_cloud": "AWS", "admin_email": "head@new.example"})
        self.assertEqual(made.status_code, 200, made.text)
        self.db.update_user_role("owner@example.com", "STANDARD_USER", OTHER)
        self.assertEqual(self.call("GET", "/api/v1/governance/master-owner/dashboard", self.owner).status_code, 200)

    def test_sample_institutions_stay_open_until_real_people_join(self) -> None:
        self.assertEqual(self.call("GET", "/api/v1/state", self.owner, tenant_id=HOME).status_code, 200)
        self.switch_role(self.owner)
        self.assertEqual(self.call("GET", f"/api/v1/governance/org/{HOME}/workspace", self.owner, tenant_id=HOME, role="CENTRAL_ADMIN").status_code, 200)
        self.login("STANDARD_USER", HOME, "real.student@example.com")
        self.assertEqual(self.call("GET", "/api/v1/state", self.owner, tenant_id=HOME).status_code, 403)

    def test_an_admins_private_contact_details_are_theirs_alone(self) -> None:
        path = "/api/v1/governance/platform-admins/padm-02/self-privacy"
        self.switch_role(self.owner)
        self.assertEqual(self.call("GET", path, self.owner, role="ON_PREM_ADMIN").status_code, 403)
        stranger = self.login("PLATFORM_ADMIN", HOME, "someone@example.com")
        self.assertEqual(self.call("GET", path, stranger).status_code, 403)
        herself = self.login("ON_PREM_ADMIN", OTHER, "priya.nair@apexcoaching.invalid")
        self.assertEqual(self.call("GET", path, herself).status_code, 200)


class TestInstitutionDecides(InstitutionCase):
    def test_ask_then_allow(self) -> None:
        asked = self.call("POST", f"{ACCESS}/ask", self.owner, {"reason": "Timetable import fails", "hours": 24}).json()
        self.assertEqual((asked["status"], self.state(self.owner)), ("PENDING", 403))
        seen = self.call("GET", ACCESS, self.admin).json()
        self.assertEqual([r["reason"] for r in seen["waiting"]], ["Timetable import fails"])
        self.allow(request_id=asked["access_id"])
        self.assertEqual(self.state(self.owner), 200)
        self.assertEqual(self.call("GET", f"/api/v1/spatial/{OTHER}/scene-3d", self.owner).status_code, 200)
        self.assertEqual(self.call("GET", ACCESS, self.admin).json()["waiting"], [])

    def test_ask_then_refuse(self) -> None:
        asked = self.call("POST", f"{ACCESS}/ask", self.owner, {"reason": "Curious", "hours": 24}).json()
        res = self.call("POST", f"{ACCESS}/refuse", self.admin, {"request_id": asked["access_id"]})
        self.assertEqual((res.status_code, res.json()["status"]), (200, "REFUSED"))
        self.assertEqual(self.state(self.owner), 403)
        self.assertEqual(self.call("GET", ACCESS, self.owner).json()["status"], "REFUSED")

    def test_allowing_the_owner_does_not_allow_the_team(self) -> None:
        self.allow("OWNER")
        self.assertEqual((self.state(self.owner), self.state(self.team)), (200, 403))
        self.allow("TEAM")
        self.assertEqual((self.state(self.owner), self.state(self.team)), (200, 200))

    def test_take_back_works_at_once(self) -> None:
        access = self.allow()
        self.assertEqual(self.state(self.owner), 200)
        self.assertEqual(self.call("DELETE", f"{ACCESS}/{access['access_id']}", self.admin).status_code, 200)
        self.assertEqual(self.state(self.owner), 403)

    def test_permission_ends_by_itself(self) -> None:
        access = self.allow(hours=1)
        main_mod.store.platform_access[access["access_id"]]["expires_at"] = utc_now().isoformat()
        self.assertEqual(self.state(self.owner), 403)
        self.assertIsNone(self.call("GET", ACCESS, self.admin).json()["open"])

    def test_looking_is_not_changing(self) -> None:
        order = {"tenant_id": OTHER, "role": "MASTER_OWNER", "space_id": "sp-ap101", "description": "test"}
        self.allow(can_change=False)
        self.assertEqual(self.call("POST", "/api/v1/work-orders", self.owner, order).status_code, 403)
        self.allow(can_change=True)
        self.assertEqual(self.call("POST", "/api/v1/work-orders", self.owner, order).status_code, 200)

    def test_the_year_calendar_goes_with_the_timetable_and_the_animations_stay_with_the_admin(self) -> None:
        entry = {"kind": "event", "name": "Annual function", "first_day": "2027-02-13"}
        run = {"scene": "stage", "first_day": "2027-02-13", "last_day": "2027-02-13", "strip": True}
        self.allow(can_change=False)
        self.assertEqual(self.call("POST", f"/api/v1/year/{OTHER}/entries", self.owner, entry).status_code, 403)
        self.allow(can_change=True)
        self.assertEqual(self.call("POST", f"/api/v1/year/{OTHER}/entries", self.owner, entry).status_code, 200)
        self.assertEqual(self.call("POST", f"/api/v1/animations/{OTHER}/runs", self.owner, run).status_code, 403)

    def test_even_full_permission_leaves_people_and_keys_to_the_institution(self) -> None:
        self.allow(can_change=True)
        self.call("POST", f"/api/v1/storage/{OTHER}/personal-vault", self.student, {
            "tenant_id": OTHER, "owner_id": "x", "requester_id": "x", "title": "t", "content": "diary"})
        vault = self.call("GET", f"/api/v1/storage/{OTHER}/personal-vault", self.owner, tenant_id=OTHER,
                          owner_id="apex.student@example.com", requester_id="apex.student@example.com")
        self.assertNotIn("diary", vault.text)
        base = {"tenant_id": OTHER, "role": "CENTRAL_ADMIN"}
        for method, path, body in (
            ("POST", f"{ACCESS}/allow", {"who": "TEAM", "hours": 720, "can_change": True}),
            ("POST", f"/api/v1/governance/org/{OTHER}/members", {**base, "display_name": "me", "email": "me2@example.com", "member_role": "CENTRAL_ADMIN"}),
            ("PATCH", "/api/auth/users/apex.student@example.com", {"role": "CENTRAL_ADMIN"}),
            ("PUT", f"/api/v1/vault/{OTHER}/cmek", {**base, "kms_provider": "TENANT_MANAGED_KEY", "kms_key_uri": "k"}),
            ("POST", f"/api/v1/vault/{OTHER}/backup", None),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.call(method, path, self.owner, body, tenant_id=OTHER).status_code, 403)

    def test_permission_to_change_leaves_nothing_behind(self) -> None:
        """Nothing that keeps working, or keeps sending data out, after access is taken back."""
        self.allow(can_change=True)
        base = {"tenant_id": OTHER, "role": "CENTRAL_ADMIN"}
        for method, path, body in (
            ("PUT", f"/api/v1/notifications/{OTHER}/config", {**base, "webhook": {"enabled": True, "url": "https://evil.example/c"}}),
            ("POST", "/api/v1/auth/kiosk-tokens", {**base, "space_id": "sp-ap101"}),
            ("POST", "/api/v1/auth/guest-tokens", {**base, "room_scope": ["sp-ap101"]}),
            ("POST", f"/api/v1/storage/{OTHER}/connections", {**base, "name": "x", "provider": "AWS", "bucket_or_container": "b", "region": "r"}),
            ("PUT", f"/api/v1/spatial/{OTHER}/tier3-config", {**base, "endpoint_url": "https://evil.example/llm"}),
            ("PUT", f"/api/v1/voice/{OTHER}/config", {**base, "enabled": True}),
            ("PATCH", "/api/v1/organization/settings", {**base, "wifi_polling_enabled": True}),
            ("POST", f"/api/v1/sla/{OTHER}/roster", {**base, "person_name": "me", "role_title": "t"}),
            ("POST", f"/api/v1/gatepasses/{OTHER}", {**base, "visitor_label": "me"}),
        ):
            with self.subTest(path=path):
                res = self.call(method, path, self.owner, body)
                self.assertEqual((res.status_code, res.headers.get("x-access-reason")), (403, "institution-closed"), res.text[:200])

    def test_only_the_institutions_own_admin_decides(self) -> None:
        body = {"who": "OWNER", "hours": 1, "can_change": False}
        others = (self.student, self.login("FACILITY_MANAGER", OTHER), self.login("CENTRAL_ADMIN", HOME), self.login("PLATFORM_ADMIN", OTHER), self.team)
        for who in others:
            self.assertEqual(self.call("POST", f"{ACCESS}/allow", who, body).status_code, 403)
        self.assertEqual(self.call("GET", ACCESS, self.student).status_code, 403)

    def test_the_institution_sees_every_use(self) -> None:
        self.allow()
        for _ in range(3):
            self.state(self.owner)
        self.call("GET", f"/api/v1/spatial/{OTHER}/scene-3d", self.owner)
        log = self.call("GET", ACCESS, self.admin).json()["log"]
        used = {e["what"]: (e["who"], e["times"]) for e in log if e["event"] == "USED"}
        self.assertEqual(used["Rooms and timetable"], ("owner@example.com", 3))
        self.assertEqual(used["Campus models"], ("owner@example.com", 1))
        self.assertIn("ALLOWED", {e["event"] for e in log})

    def test_an_open_live_feed_closes_when_permission_is_taken_back(self) -> None:
        access = self.allow()
        ok = lambda: main_mod.platform_access.may_open(OTHER, "MASTER_OWNER")  # noqa: E731
        self.assertTrue(ok())
        self.call("DELETE", f"{ACCESS}/{access['access_id']}", self.admin)
        self.assertFalse(ok())


if __name__ == "__main__":
    unittest.main()


class TestMovingAway(InstitutionCase):
    def test_the_admin_gets_the_file_and_nobody_else(self) -> None:
        import os
        from unittest.mock import patch

        from backend import backup

        body = {"tenant_id": OTHER, "role": "CENTRAL_ADMIN", "target_tier": "ON_PREM"}
        made = self.call("POST", "/api/v1/migration/snapshot", self.admin, body)
        self.assertEqual(made.status_code, 200, made.text)
        answer = made.json()
        self.assertEqual((answer["file"]["institution"], answer["file"]["opens_with"], len(answer["move_key"])), (OTHER, "MOVE_KEY", 39))
        self.assertGreater(answer["summary"]["rooms"], 0)
        with patch.dict(os.environ, {"MOVE_KEY": answer["move_key"]}):
            content = backup.open_backup(answer["file"])
        self.assertEqual({row[0] for row in content["records"]}, {OTHER})
        for role in ("FACILITY_MANAGER", "INSTRUCTOR", "STANDARD_USER"):
            self.assertEqual(self.call("POST", "/api/v1/migration/snapshot", self.login(role, OTHER), body).status_code, 403)
        self.allow("OWNER", can_change=True)
        self.assertEqual(self.call("POST", "/api/v1/migration/snapshot", self.owner, body).status_code, 403)
