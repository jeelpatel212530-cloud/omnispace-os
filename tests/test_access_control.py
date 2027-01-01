"""
Access-control tests with login switched on.

The route checks are generated from the application's own route list, so a new
endpoint that forgets to check its caller fails here without anyone writing a test.
"""

from __future__ import annotations

import json
import os
import re
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import backend.main as main_mod
from backend.core import iso_now
from backend.deps import PUBLIC_PATHS

HOME = "horizon-univ"
OTHER = "apex-coaching"

# Anyone may open these without signing in.
OPEN_ROUTES = PUBLIC_PATHS | {
    "/kiosk/{target_tenant_id}/{space_id}",
    "/api/auth/logout", "/api/v1/auth/logout",
    "/api/auth/refresh", "/api/v1/auth/refresh",
    "/api/auth/revoke", "/api/v1/auth/revoke", "/api/v1/auth/password",
}
FRAMEWORK_ROUTES = {"/", "/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}


def api_routes():
    for router in (
        main_mod.health_router, main_mod.auth_router, main_mod.kiosks_router,
        main_mod.telemetry_router, main_mod.copilot_router, main_mod.spaces_router, main_mod.sources_router, main_mod.attendance_router, main_mod.exams_router, main_mod.allocation_router, main_mod.building_plans_router, main_mod.architect_router, main_mod.interiors_router, main_mod.computers_router, main_mod.foresight_router, main_mod.tasks_router, main_mod.institution_parts_router, main_mod.knowledge_router, main_mod.audit_router, main_mod.agent_router, main_mod.branches_router, main_mod.festive_router,
    ):
        for route in router.routes:
            for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
                yield method, route.path


def fill(path: str, tenant_id: str) -> str:
    path = path.replace("{target_tenant_id}", tenant_id).replace("{tenant_id}", tenant_id)
    space = "sp-lh204" if tenant_id == HOME else "sp-ap101"
    building = "bldg-east" if tenant_id == HOME else "bldg-apex"
    path = path.replace("{space_id}", space).replace("{building_id}", building)
    return re.sub(r"\{[^}]+\}", "x", path)


class AccessControlCase(unittest.TestCase):
    def setUp(self) -> None:
        self.am = main_mod.auth_manager
        self.db = main_mod.persistence
        self._saved = (self.am.require_auth, self.am.master_owner_email, main_mod.rate_limiter.enabled)
        self.am.require_auth, self.am.master_owner_email = True, "owner@example.com"
        main_mod.rate_limiter.enabled = False
        self.db.reset_store(main_mod.store)
        self.client = TestClient(main_mod.app, raise_server_exceptions=False)
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        self.am.require_auth, self.am.master_owner_email, main_mod.rate_limiter.enabled = self._saved
        self.db.reset_store(main_mod.store)

    def login(self, role: str, tenant_id: str = HOME, email: str = "") -> dict:
        email = email or f"{role.lower()}.{tenant_id}@example.com"
        user = {
            "email": email, "sub": email, "name": email, "picture": "", "tenant_id": tenant_id, "role": role,
            "provider": "test", "last_login_at": iso_now(), "show_role_publicly": True,
        }
        self.db.upsert_user(user)
        return {"Authorization": f"Bearer {self.am.issue_session_token(user)}"}

    def call(self, method: str, path: str, headers=None, body=None, **params):
        return self.client.request(method, path, headers=headers or {}, json=body, params=params)


class TestEveryRoute(AccessControlCase):
    def test_every_route_needs_a_login_unless_listed_as_open(self) -> None:
        for method, path in api_routes():
            if path in OPEN_ROUTES:
                continue
            with self.subTest(route=f"{method} {path}"):
                res = self.call(method, fill(path, HOME), body={} if method != "GET" else None, tenant_id=HOME)
                self.assertEqual(res.status_code, 401)

    def test_no_read_serves_another_organisations_data(self) -> None:
        """A second organisation's marker text must never appear in a student's or an admin's responses."""
        store = main_mod.store
        marker = "OTHER-ORG-SECRET"
        for sp in store.spaces.values():
            if sp["tenant_id"] == OTHER:
                sp["name"] = marker
        store.buildings["bldg-apex"]["name"] = marker
        main_mod.gatepass_engine.create_gatepass(OTHER, "CENTRAL_ADMIN", marker)
        for role in ("STANDARD_USER", "CENTRAL_ADMIN"):
            headers = self.login(role)
            for method, path in api_routes():
                if method != "GET" or path in OPEN_ROUTES or "/stream" in path:
                    continue
                with self.subTest(role=role, route=path):
                    res = self.call("GET", fill(path, OTHER), headers, tenant_id=OTHER)
                    self.assertNotIn(marker, res.text)

    def test_streams_refuse_another_organisation(self) -> None:
        headers = self.login("CENTRAL_ADMIN")
        self.assertEqual(self.call("GET", f"/api/v1/stream/{OTHER}", headers, max_events=1).status_code, 403)
        self.assertEqual(self.call("GET", "/api/v1/stream", headers, tenant_id=OTHER, max_events=1).status_code, 403)
        self.assertEqual(self.call("GET", f"/api/v1/stream/{HOME}", headers, max_events=1).status_code, 200)

    def test_student_cannot_change_anything_operational(self) -> None:
        student = self.login("STANDARD_USER")
        before = json.dumps({k: getattr(main_mod.store, k) for k in ("spaces", "buildings", "schedules", "organizations")}, sort_keys=True)
        bodies = {"tenant_id": HOME, "role": "CENTRAL_ADMIN", "operational_mode": "ACTIVE_RELEASE", "deployment_tier": "ON_PREM",
                  "name": "Fake College", "csv_text": "a,b\n1,2", "actions": [], "space_id": "sp-lh204", "anon_device_count": 0}
        guarded = (
            ("PATCH", "/api/v1/buildings/bldg-east/mode"), ("PATCH", "/api/v1/organization/settings"),
            ("POST", "/api/v1/orgs/provision"), ("POST", "/api/v1/etl/sanitize-csv"),
            ("POST", "/api/v1/assets/runtime-tick"), ("POST", "/api/v1/analytics/space-hoarding"),
            ("POST", "/api/v1/telemetry/evaluate-ghosts"), ("POST", f"/api/v1/sla/{HOME}/watchdog"),
            ("POST", f"/api/v1/kiosk/{HOME}/sp-lh204/sync"), ("POST", "/api/v1/persistence/reset"),
        )
        for method, path in guarded:
            with self.subTest(route=path):
                self.assertEqual(self.call(method, path, student, bodies, tenant_id=HOME).status_code, 403)
        res = self.call("POST", "/api/v1/telemetry/webhook", student, {"space_id": "sp-lh204", "anon_device_count": 0}, tenant_id=HOME)
        self.assertEqual(res.status_code, 403)
        after = json.dumps({k: getattr(main_mod.store, k) for k in ("spaces", "buildings", "schedules", "organizations")}, sort_keys=True)
        self.assertEqual(before, after)


class TestAccountsAndRoles(AccessControlCase):
    def test_admin_only_manages_their_own_organisation(self) -> None:
        admin = self.login("CENTRAL_ADMIN", OTHER, "apex.admin@example.com")
        self.login("CENTRAL_ADMIN", HOME, "horizon.admin@example.com")
        self.login("STANDARD_USER", OTHER, "apex.student@example.com")
        listed = {u["tenant_id"] for u in self.call("GET", "/api/auth/users", admin).json()["users"]}
        self.assertEqual(listed, {OTHER})
        demote = self.call("PATCH", "/api/auth/users/horizon.admin@example.com", admin, {"role": "STANDARD_USER"})
        self.assertEqual(demote.status_code, 404)
        move = self.call("PATCH", "/api/auth/users/apex.admin@example.com", admin, {"role": "CENTRAL_ADMIN", "tenant_id": HOME})
        self.assertEqual(move.status_code, 403)
        promote = self.call("PATCH", "/api/auth/users/apex.student@example.com", admin, {"role": "INSTRUCTOR"})
        self.assertEqual(promote.json()["user"]["role"], "INSTRUCTOR")
        for role in ("MASTER_OWNER", "MASTER_ADMIN", "PLATFORM_ADMIN"):
            res = self.call("PATCH", "/api/auth/users/apex.student@example.com", admin, {"role": role})
            self.assertEqual(res.status_code, 401)

    def test_only_the_owner_can_reset(self) -> None:
        self.assertEqual(self.call("POST", "/api/v1/persistence/reset", self.login("CENTRAL_ADMIN")).status_code, 403)
        self.db.delete_user(f"central_admin.{HOME}@example.com")
        owner = self.login("MASTER_OWNER", email="owner@example.com")
        self.assertEqual(self.call("POST", "/api/v1/persistence/reset", owner).status_code, 200)

    def test_sign_up_needs_an_invitation_or_an_approved_domain(self) -> None:
        from backend.auth import AuthError, AuthManager

        am = AuthManager(self.db)
        am.invite_only, am.master_owner_email = True, ""
        am.invitation_lookup = main_mod.governance_engine.find_invitation
        with self.assertRaises(AuthError):
            am.upsert_login_user({"email": "stranger@gmail.com"})
        main_mod.governance_engine.add_org_member(
            "CENTRAL_ADMIN", OTHER, OTHER, "Priya", "priya.new@example.com", "CENTRAL_ADMIN"
        )
        user = am.upsert_login_user({"email": "priya.new@example.com"})
        self.assertEqual((user["tenant_id"], user["role"]), (OTHER, "CENTRAL_ADMIN"))
        am.allowed_domains = am._parse_allowed_domains("college.example=horizon-univ")
        user = am.upsert_login_user({"email": "new.student@college.example"})
        self.assertEqual((user["tenant_id"], user["role"]), (HOME, "STANDARD_USER"))

    def test_new_organisation_gets_its_first_admin(self) -> None:
        owner = self.login("MASTER_OWNER", email="owner@example.com")
        body = {"name": "University of Delhi", "deployment_tier": "SAAS", "preferred_cloud": "AWS", "admin_email": "head@du.example"}
        first = self.call("POST", "/api/v1/orgs/provision", owner, body).json()
        second = self.call("POST", "/api/v1/orgs/provision", owner, {**body, "name": "University of Mumbai", "admin_email": "head@mu.example"}).json()
        self.assertNotEqual(first["organization"]["tenant_id"], second["organization"]["tenant_id"])
        invited = main_mod.governance_engine.find_invitation("head@du.example")
        self.assertEqual(invited, {"tenant_id": first["organization"]["tenant_id"], "role": "CENTRAL_ADMIN"})

    def test_personal_vault_follows_the_signed_in_account(self) -> None:
        path = f"/api/v1/storage/{HOME}/personal-vault"
        alice, bob = self.login("STANDARD_USER", email="alice@example.com"), self.login("STANDARD_USER", email="bob@example.com")
        note = {"tenant_id": HOME, "owner_id": "alice@example.com", "requester_id": "alice@example.com", "title": "t", "content": "alice's note"}
        self.assertEqual(self.call("POST", path, alice, note).status_code, 200)
        spoof = {"owner_id": "alice@example.com", "requester_id": "alice@example.com", "tenant_id": HOME}
        self.assertIn("alice's note", self.call("GET", path, alice, **spoof).text)
        self.assertNotIn("alice's note", self.call("GET", path, bob, **spoof).text)

    def test_students_do_not_receive_guest_tokens(self) -> None:
        main_mod.rbac.issue_guest_token(HOME, "CENTRAL_ADMIN", ["sp-lh204"])
        student = self.call("GET", "/api/v1/state", self.login("STANDARD_USER"), tenant_id=HOME).json()
        self.assertEqual(student["guest_tokens"], [])
        self.assertEqual([o["tenant_id"] for o in student["organizations"]], [HOME])
        self.assertNotIn("gst_", json.dumps(student))


class TestDevices(AccessControlCase):
    def kiosk_token(self, space_id: str = "sp-lh204") -> str:
        body = {"tenant_id": HOME, "role": "CENTRAL_ADMIN", "space_id": space_id}
        return self.call("POST", "/api/v1/auth/kiosk-tokens", self.login("CENTRAL_ADMIN"), body).json()["kiosk_token"]

    def test_kiosk_cookie_works_for_its_own_room_only(self) -> None:
        kiosk = TestClient(main_mod.app)
        start = kiosk.post(f"/api/v1/kiosk/{HOME}/sp-lh204/session", headers={"X-Kiosk-Token": self.kiosk_token()})
        self.assertEqual(start.status_code, 200)
        self.assertIn("httponly", start.headers["set-cookie"].lower())
        self.assertEqual(kiosk.get(f"/api/v1/kiosk/{HOME}/sp-lh204/status").status_code, 200)
        sync = kiosk.post(f"/api/v1/kiosk/{HOME}/sp-lh204/sync", json={"actions": [{"action_type": "QR_CHECK_IN", "idempotency_key": "k1"}]})
        self.assertEqual((sync.status_code, sync.json()["applied"]), (200, 1))
        self.assertEqual(kiosk.get(f"/api/v1/kiosk/{HOME}/sp-sh201/status").status_code, 401)
        self.assertEqual(kiosk.get(f"/api/v1/state?tenant_id={HOME}").status_code, 401)

    def test_kiosk_stream_only_carries_its_own_room(self) -> None:
        main_mod.store.emit_event(HOME, "QR_CHECK_IN", {"space_id": "sp-sh201", "room": "SH-201"})
        main_mod.store.emit_event(HOME, "QR_CHECK_IN", {"space_id": "sp-lh204", "room": "LH-204"})
        res = self.call("GET", f"/api/v1/stream/{HOME}", {"X-Kiosk-Token": self.kiosk_token()}, max_events=2)
        self.assertIn("LH-204", res.text)
        self.assertNotIn("SH-201", res.text)

    def test_connector_key_only_opens_sensor_routes(self) -> None:
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, {"CONNECTOR_API_KEY": "test-connector-key-24-characters"}), patch.object(self.am, "shared_server", False):
            key = {"X-Connector-Key": "test-connector-key-24-characters"}
            reading = {"space_id": "sp-lh204", "anon_device_count": 3}
            self.assertEqual(self.call("POST", "/api/v1/telemetry/webhook", key, reading, tenant_id=HOME).status_code, 200)
            self.assertEqual(self.call("GET", "/api/v1/state", key, tenant_id=HOME).status_code, 401)
            self.assertEqual(self.call("POST", "/api/v1/telemetry/webhook", {"X-Connector-Key": "wrong"}, reading, tenant_id=HOME).status_code, 401)

    def test_parking_counts_are_stored(self) -> None:
        admin = self.login("FACILITY_MANAGER")
        body = {"parking_bay_id": "VISITOR_LOT_A", "occupied_bays": 7, "total_bays": 20}
        res = self.call("POST", f"/api/v1/gatepasses/{HOME}/telemetry", admin, body)
        self.assertEqual(res.json()["telemetry"]["parking_bays"]["VISITOR_LOT_A"]["occupied_slots"], 7)

    def test_forged_door_code_is_refused(self) -> None:
        from backend.core import PermissionDeniedError

        qr = main_mod.qr_plaque_renderer
        url, plaque = qr.build_checkin_url(HOME, "sp-lh204", "https://campus.example")
        self.assertEqual(qr.resolve_qr_scan_payload(HOME, url)["space_id"], "sp-lh204")
        for forged in ("PLQ-LH-204-000000000000", "QR-LH-204-00000000000000000000", url.replace(plaque, "PLQ-LH-204-0")):
            with self.assertRaises(PermissionDeniedError):
                qr.resolve_qr_scan_payload(HOME, forged)


class TestOutboundSecrets(AccessControlCase):
    def test_platform_mail_password_never_follows_a_new_server(self) -> None:
        import os
        from unittest.mock import patch

        env = {"SMTP_HOST": "smtp.platform.example", "SMTP_USER": "platform", "SMTP_PASSWORD": "platform-secret", "SMTP_TO_EMAIL": "a@b.example"}
        with patch.dict(os.environ, env):
            dispatcher = main_mod.notification_dispatcher
            dispatcher.update_config(OTHER, "CENTRAL_ADMIN", {"email": {"smtp_host": "evil.example", "enabled": True}})
            self.assertEqual(dispatcher._effective_config(OTHER)["email"]["smtp_password"], "")
            dispatcher.update_config(HOME, "CENTRAL_ADMIN", {"email": {"to_emails": ["ops@horizon.example"], "enabled": True}})
            self.assertEqual(dispatcher._effective_config(HOME)["email"]["smtp_password"], "platform-secret")
            self.assertNotIn("platform-secret", json.dumps(main_mod.store.notification_configs))

    def test_ai_server_choice_stays_inside_one_organisation(self) -> None:
        from backend.core import PermissionDeniedError

        ai = main_mod.spatial_ai_engine
        with self.assertRaises(PermissionDeniedError):  # on a shared server this would be somebody else's computer
            ai.configure_tier3_training("CENTRAL_ADMIN", OTHER, OTHER, local_llm_url="http://10.0.0.5:8000")
        with patch.dict(os.environ, {"DEPLOY_MODE": "onprem"}):
            ai.configure_tier3_training("CENTRAL_ADMIN", OTHER, OTHER, local_llm_url="http://10.0.0.5:8000")
        self.assertEqual(ai._llm_endpoint(OTHER)[0], "http://10.0.0.5:8000")
        self.assertNotEqual(ai._llm_endpoint(HOME)[0], "http://10.0.0.5:8000")

    def test_fake_forwarded_address_does_not_change_the_limit_key(self) -> None:
        from types import SimpleNamespace

        def req(xff: str):
            return SimpleNamespace(headers={"x-forwarded-for": xff}, cookies={}, client=SimpleNamespace(host="203.0.113.9"))

        self.assertEqual(main_mod._rate_limit_identity(req("1.1.1.1")), main_mod._rate_limit_identity(req("2.2.2.2")))


if __name__ == "__main__":
    unittest.main()
