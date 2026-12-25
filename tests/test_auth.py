"""
Unit tests for OmniSpace Google OAuth 2.0 (OIDC), HS256 JWT sessions,
and durable Neon PostgreSQL / SQLite user RBAC role directory.
"""

import tempfile
import unittest
from pathlib import Path

from backend.auth import AuthError, AuthManager, create_jwt, verify_jwt
from backend.persistence import PersistenceManager


class TestOmniSpaceAuth(unittest.TestCase):
    def test_hs256_jwt_roundtrip_tamper_and_expiry(self) -> None:
        key = "unit-test-signing-key"
        token = create_jwt(
            {"sub": "u-1", "email": "admin@horizon.edu", "role": "CENTRAL_ADMIN"},
            key,
            ttl_seconds=120,
        )
        claims = verify_jwt(token, key)
        self.assertIsNotNone(claims)
        self.assertEqual(claims["role"], "CENTRAL_ADMIN")
        self.assertIsNone(verify_jwt(token + "tampered", key))
        self.assertIsNone(verify_jwt(token, "wrong-key"))

        expired = create_jwt({"sub": "u-1"}, key, ttl_seconds=-5)
        self.assertIsNone(verify_jwt(expired, key))

    def test_oidc_login_url_and_durable_user_rbac(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = Path(tmpdir) / "test_auth.db"
            pm = PersistenceManager(database_url="", sqlite_path=str(db_file))
            am = AuthManager(pm)
            am.client_id = "demo-client-id"
            am.client_secret = "demo-client-secret"
            am.jwt_secret = "unit-test-signing-key"
            am.admin_emails = {"admin@horizon.edu"}
            am.master_owner_email = "owner@example.com"
            am._oidc_cache = {
                "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth",
                "token_endpoint": "https://oauth2.googleapis.com/token",
                "userinfo_endpoint": "https://openidconnect.googleapis.com/v1/userinfo",
            }
            login_url = am.build_login_url(
                state="csrf-state-123",
                redirect_uri="https://omnispace-os.onrender.com/api/auth/callback",
            )
            self.assertIn("scope=openid+profile+email", login_url)
            self.assertIn("state=csrf-state-123", login_url)

            admin = am.upsert_login_user({"sub": "g-1", "email": "admin@horizon.edu", "name": "Admin"})
            self.assertEqual(admin["role"], "CENTRAL_ADMIN")

            student = am.upsert_login_user({"sub": "g-2", "email": "student@horizon.edu", "name": "Student"})
            self.assertEqual(student["role"], "STANDARD_USER")

            # Non-admin JWT cannot spoof CENTRAL_ADMIN or cross tenants
            student_tok = am.issue_session_token(student)
            student_sess = am.get_session_from_headers_and_cookies(f"Bearer {student_tok}", None)
            tenant_id, role = am.resolve_actor(student_sess, "apex-coaching", "CENTRAL_ADMIN")
            self.assertEqual(tenant_id, "horizon-univ")
            self.assertEqual(role, "STANDARD_USER")

            # Admin role promotion persists across restarts
            am.update_user_role("student@horizon.edu", "INSTRUCTOR", "horizon-univ")
            pm_restarted = PersistenceManager(database_url="", sqlite_path=str(db_file))
            self.assertEqual(pm_restarted.get_user("student@horizon.edu")["role"], "INSTRUCTOR")

            # Invalid role rejected
            with self.assertRaises(AuthError):
                am.update_user_role("student@horizon.edu", "INVALID_ROLE")

            # Opt-in same-organization directory visibility (Admin, Manager, Teacher)
            mgr = am.upsert_login_user({"sub": "g-3", "email": "mgr@horizon.edu", "name": "Facility Mgr"})
            am.update_user_role("mgr@horizon.edu", "FACILITY_MANAGER", "horizon-univ")
            other_org = am.upsert_login_user({"sub": "g-4", "email": "boss@apex.edu", "name": "Apex Boss"}, default_tenant="apex-coaching")
            am.update_user_role("boss@apex.edu", "CENTRAL_ADMIN", "apex-coaching")

            # Regular member sees permitted Admin, Manager, Teacher in SAME org only (no emails, no cross-org)
            dir_public = am.get_org_directory("horizon-univ", viewer_session=None)
            names = {m["name"] for m in dir_public}
            self.assertIn("Admin", names)
            self.assertIn("Facility Mgr", names)
            self.assertIn("Student", names)  # promoted to INSTRUCTOR above
            self.assertNotIn("Apex Boss", names)
            self.assertTrue(all("email" not in m for m in dir_public))

            # Manager opts out of showing role publicly -> hidden from regular members, still visible to Admin
            pm.update_user_visibility("mgr@horizon.edu", False)
            dir_after_hide = am.get_org_directory("horizon-univ", viewer_session=None)
            self.assertNotIn("Facility Mgr", {m["name"] for m in dir_after_hide})
            dir_admin_view = am.get_org_directory("horizon-univ", viewer_session={"email": "admin@horizon.edu", "role": "CENTRAL_ADMIN"})
            self.assertIn("Facility Mgr", {m["name"] for m in dir_admin_view})

            # Platform creator email automatically receives MASTER_OWNER role (even if listed in ADMIN_EMAILS)
            am.admin_emails.add("owner@example.com")
            owner = am.upsert_login_user({"sub": "g-owner", "email": "owner@example.com", "name": "Jeel Patel"})
            self.assertEqual(owner["role"], "MASTER_OWNER")
            owner_tok = am.issue_session_token(owner)
            owner_sess = am.get_session_from_headers_and_cookies(f"Bearer {owner_tok}", None)
            self.assertEqual(owner_sess["role"], "MASTER_OWNER")


    def test_master_role_switch_toggle_and_escalation_guards(self) -> None:
        from backend.core import PermissionDeniedError

        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = Path(tmpdir) / "test_role_switch.db"
            pm = PersistenceManager(database_url="", sqlite_path=str(db_file))
            am = AuthManager(pm)
            am.jwt_secret = "unit-test-signing-key"
            am.master_owner_email = "owner@example.com"

            # Create MASTER_OWNER, MASTER_ADMIN, CENTRAL_ADMIN, and STANDARD_USER
            owner = am.upsert_login_user({"sub": "g-own", "email": "owner@example.com", "name": "Owner"})
            am.upsert_login_user({"sub": "g-ma", "email": "master.admin@omnispace.io", "name": "Master Admin"})
            pm.update_user_role("master.admin@omnispace.io", "MASTER_ADMIN", "horizon-univ")
            m_admin = pm.get_user("master.admin@omnispace.io")

            am.upsert_login_user({"sub": "g-ca", "email": "org.admin@horizon.edu", "name": "Org Admin"})
            am.update_user_role("org.admin@horizon.edu", "CENTRAL_ADMIN", "horizon-univ")
            c_admin = pm.get_user("org.admin@horizon.edu")

            user = am.upsert_login_user({"sub": "g-u", "email": "member@horizon.edu", "name": "Member"})

            owner_sess = am.get_session_from_headers_and_cookies(f"Bearer {am.issue_session_token(owner)}", None)
            ma_sess = am.get_session_from_headers_and_cookies(f"Bearer {am.issue_session_token(m_admin)}", None)
            ca_sess = am.get_session_from_headers_and_cookies(f"Bearer {am.issue_session_token(c_admin)}", None)
            u_sess = am.get_session_from_headers_and_cookies(f"Bearer {am.issue_session_token(user)}", None)

            # 1. Default state: toggle OFF for both MASTER_OWNER and MASTER_ADMIN
            self.assertFalse(am.is_role_switch_enabled(owner_sess["email"]))
            self.assertFalse(am.is_role_switch_enabled(ma_sess["email"]))

            # When toggle is OFF, MASTER_OWNER stays locked to MASTER_OWNER
            t, r = am.resolve_actor(owner_sess, "apex-coaching", "CENTRAL_ADMIN")
            self.assertEqual(r, "MASTER_OWNER")

            # When toggle is OFF, MASTER_ADMIN stays locked to MASTER_ADMIN, and requesting MASTER_OWNER is hard-blocked
            t, r = am.resolve_actor(ma_sess, "apex-coaching", "CENTRAL_ADMIN")
            self.assertEqual(r, "MASTER_ADMIN")
            with self.assertRaises(PermissionDeniedError):
                am.resolve_actor(ma_sess, "horizon-univ", "MASTER_OWNER")

            # 2. Non-master users CANNOT toggle role-switch
            for non_master in (ca_sess, u_sess):
                with self.assertRaises(PermissionDeniedError):
                    am.set_role_switch_enabled(non_master, True)

            # CENTRAL_ADMIN can never escalate to MASTER_OWNER or MASTER_ADMIN
            with self.assertRaises(PermissionDeniedError):
                am.resolve_actor(ca_sess, "horizon-univ", "MASTER_OWNER")
            with self.assertRaises(PermissionDeniedError):
                am.resolve_actor(ca_sess, "horizon-univ", "MASTER_ADMIN")

            # 3. MASTER_OWNER toggles ON -> can migrate to any of the 8 roles across tenants
            pol_owner = am.set_role_switch_enabled(owner_sess, True)
            self.assertTrue(pol_owner["enabled"])
            self.assertTrue(pol_owner["can_assume_master_owner"])
            for target_role in ("MASTER_OWNER", "MASTER_ADMIN", "CENTRAL_ADMIN", "PLATFORM_ADMIN", "ON_PREM_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR", "STANDARD_USER"):
                t, r = am.resolve_actor(owner_sess, "apex-coaching", target_role)
                self.assertEqual(t, "apex-coaching")
                self.assertEqual(r, target_role)

            # 4. MASTER_ADMIN toggles ON -> can migrate to any non-owner role across tenants, NEVER MASTER_OWNER
            pol_ma = am.set_role_switch_enabled(ma_sess, True)
            self.assertTrue(pol_ma["enabled"])
            self.assertFalse(pol_ma["can_assume_master_owner"])
            self.assertNotIn("MASTER_OWNER", pol_ma["allowed_roles"])
            for target_role in ("MASTER_ADMIN", "CENTRAL_ADMIN", "PLATFORM_ADMIN", "ON_PREM_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR", "STANDARD_USER"):
                t, r = am.resolve_actor(ma_sess, "apex-coaching", target_role)
                self.assertEqual(t, "apex-coaching")
                self.assertEqual(r, target_role)
            with self.assertRaises(PermissionDeniedError):
                am.resolve_actor(ma_sess, "horizon-univ", "MASTER_OWNER")

    def test_role_switch_api_endpoints(self) -> None:
        from types import SimpleNamespace
        from fastapi import HTTPException
        import backend.main as main_mod

        am = main_mod.auth_manager

        def make_req(token: str | None = None):
            headers = {"authorization": f"Bearer {token}"} if token else {}
            return SimpleNamespace(headers=headers, cookies={})

        # Unauthenticated PATCH -> 401
        with self.assertRaises(HTTPException) as ctx_unauth:
            main_mod.auth_toggle_role_switch(main_mod.RoleSwitchToggleReq(enabled=True), make_req(None))
        self.assertEqual(ctx_unauth.exception.status_code, 401)

        # Create test users in live persistence manager
        self.addCleanup(setattr, am, "master_owner_email", am.master_owner_email)
        am.master_owner_email = "owner@example.com"
        owner = am.upsert_login_user({"sub": "api-own", "email": "owner@example.com", "name": "Owner"})
        owner_tok = am.issue_session_token(owner)

        am.upsert_login_user({"sub": "api-ma", "email": "qa.masteradmin@omnispace.io", "name": "QA Master Admin"})
        main_mod.persistence.update_user_role("qa.masteradmin@omnispace.io", "MASTER_ADMIN", "horizon-univ")
        ma = main_mod.persistence.get_user("qa.masteradmin@omnispace.io")
        ma_tok = am.issue_session_token(ma)

        am.upsert_login_user({"sub": "api-ca", "email": "qa.orgadmin@horizon.edu", "name": "QA Org Admin"})
        am.update_user_role("qa.orgadmin@horizon.edu", "CENTRAL_ADMIN", "horizon-univ")
        ca = main_mod.persistence.get_user("qa.orgadmin@horizon.edu")
        ca_tok = am.issue_session_token(ca)

        std = am.upsert_login_user({"sub": "api-std", "email": "qa.member@horizon.edu", "name": "QA Member"})
        std_tok = am.issue_session_token(std)

        try:
            # Non-master roles get 403 on PATCH /api/auth/me/role-switch
            for tok in (ca_tok, std_tok):
                with self.assertRaises(HTTPException) as ctx_forbid:
                    main_mod.auth_toggle_role_switch(main_mod.RoleSwitchToggleReq(enabled=True), make_req(tok))
                self.assertEqual(ctx_forbid.exception.status_code, 403)

            # MASTER_OWNER: default OFF -> org workspace blocked by privacy firewall (403)
            me_off = main_mod.auth_me(make_req(owner_tok))
            self.assertTrue(me_off["role_switch"]["eligible"])
            self.assertFalse(me_off["role_switch"]["enabled"])

            with self.assertRaises(HTTPException) as ctx_ws_off:
                main_mod.get_org_workspace("horizon-univ", make_req(owner_tok), tenant_id="horizon-univ", role="CENTRAL_ADMIN")
            self.assertEqual(ctx_ws_off.exception.status_code, 403)

            # MASTER_OWNER toggles ON -> can test org workspace as CENTRAL_ADMIN (200)
            res_on = main_mod.auth_toggle_role_switch(main_mod.RoleSwitchToggleReq(enabled=True), make_req(owner_tok))
            self.assertTrue(res_on["role_switch"]["enabled"])

            ws_on = main_mod.get_org_workspace("apex-coaching", make_req(owner_tok), tenant_id="apex-coaching", role="CENTRAL_ADMIN")
            self.assertEqual(ws_on["access_mode"], "ORG_ADMIN")

            # ... but only in a demo organisation. Real people have joined horizon-univ, so it stays closed.
            with self.assertRaises(HTTPException) as ctx_real:
                main_mod.get_org_workspace("horizon-univ", make_req(owner_tok), tenant_id="horizon-univ", role="CENTRAL_ADMIN")
            self.assertEqual(ctx_real.exception.status_code, 403)

            # MASTER_ADMIN toggles ON -> can test org workspace as CENTRAL_ADMIN (200),
            # but requesting MASTER_OWNER is ALWAYS blocked with HTTP 403
            res_ma_on = main_mod.auth_toggle_role_switch(main_mod.RoleSwitchToggleReq(enabled=True), make_req(ma_tok))
            self.assertTrue(res_ma_on["role_switch"]["enabled"])
            self.assertFalse(res_ma_on["role_switch"]["can_assume_master_owner"])

            ws_ma_on = main_mod.get_org_workspace("apex-coaching", make_req(ma_tok), tenant_id="apex-coaching", role="CENTRAL_ADMIN")
            self.assertEqual(ws_ma_on["access_mode"], "ORG_ADMIN")

            with self.assertRaises(HTTPException) as ctx_ma_esc:
                main_mod.get_master_owner_dashboard(make_req(ma_tok), role="MASTER_OWNER")
            self.assertEqual(ctx_ma_esc.exception.status_code, 403)
        finally:
            # Reset toggle state cleanly
            am._role_switch_enabled.clear()


if __name__ == "__main__":
    unittest.main()
