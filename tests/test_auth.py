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
            am.admin_emails.add("jeelpatel212530@gmail.com")
            owner = am.upsert_login_user({"sub": "g-owner", "email": "jeelpatel212530@gmail.com", "name": "Jeel Patel"})
            self.assertEqual(owner["role"], "MASTER_OWNER")
            owner_tok = am.issue_session_token(owner)
            owner_sess = am.get_session_from_headers_and_cookies(f"Bearer {owner_tok}", None)
            self.assertEqual(owner_sess["role"], "MASTER_OWNER")


if __name__ == "__main__":
    unittest.main()
