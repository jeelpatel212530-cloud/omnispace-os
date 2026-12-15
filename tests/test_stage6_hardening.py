"""Stage 6 Production Hardening & Real Notification Dispatch unit tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from backend.auth import AuthManager, verify_jwt
from backend.core import OmniSpaceStore, PermissionDeniedError
from backend.persistence import PersistenceManager
from backend.pre_stage6_upgrades import RealtimeEventBroker
from backend.stage6_hardening import (
    DatabaseBackupVerifier,
    NotificationDispatcher,
    SlidingWindowRateLimiter,
    apply_security_headers,
    build_cors_origins,
    build_csp_header,
)


def _mk_url(scheme: str, host: str, path: str = "") -> str:
    return f"{scheme}://{host}{path}"


class _DummyResponse:
    def __init__(self) -> None:
        self.headers: dict[str, str] = {}


class _FakeHTTPResp:
    def __init__(self, status: int = 200) -> None:
        self.status = status

    def __enter__(self) -> "_FakeHTTPResp":
        return self

    def __exit__(self, *_args) -> None:
        return None


class TestStage6Hardening(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.store = OmniSpaceStore()
        self.persistence = PersistenceManager(
            database_url="",
            sqlite_path=str(self.tmp_dir / "stage6_test.db"),
        )
        self.auth = AuthManager(self.persistence)
        self.broker = RealtimeEventBroker(self.store)
        self.notifier = NotificationDispatcher(self.store, self.broker)
        self.verifier = DatabaseBackupVerifier(
            self.store, self.persistence, backup_dir=self.tmp_dir / "backups"
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_sliding_window_rate_limiter(self) -> None:
        limiter = SlidingWindowRateLimiter(enabled=True, default_rpm=3, auth_rpm=2, write_rpm=2, window_seconds=60)
        ex = limiter.check("10.0.0.1", "/api/health", "GET", now=100.0)
        self.assertTrue(ex["allowed"] and ex["exempt"])

        self.assertTrue(limiter.check("10.0.0.1", "/api/auth/login", "GET", now=100.0)["allowed"])
        self.assertTrue(limiter.check("10.0.0.1", "/api/auth/login", "GET", now=101.0)["allowed"])
        blocked = limiter.check("10.0.0.1", "/api/auth/login", "GET", now=102.0)
        self.assertFalse(blocked["allowed"])
        self.assertEqual(blocked["remaining"], 0)
        self.assertGreaterEqual(blocked["reset_in"], 1)

        after = limiter.check("10.0.0.1", "/api/auth/login", "GET", now=165.0)
        self.assertTrue(after["allowed"])

    def test_strict_cors_and_security_headers(self) -> None:
        origins = build_cors_origins()
        self.assertNotIn("*", origins)
        self.assertTrue(any("localhost:8000" in o for o in origins))

        csp = build_csp_header()
        self.assertIn("default-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)

        resp = _DummyResponse()
        apply_security_headers(resp, is_https=True)
        self.assertEqual(resp.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(resp.headers["X-Frame-Options"], "DENY")
        self.assertIn("Strict-Transport-Security", resp.headers)

    def test_jwt_refresh_rotation_and_revocation(self) -> None:
        user = {
            "sub": "sub-s6-1",
            "email": "admin@horizon.edu",
            "name": "Stage 6 Admin",
            "picture": "",
            "tenant_id": "horizon-univ",
            "role": "CENTRAL_ADMIN",
            "provider": "google_oidc",
            "last_login_at": "2026-12-15T00:00:00+00:00",
            "show_role_publicly": True,
        }
        self.persistence.upsert_user(user)
        access_1 = self.auth.issue_session_token(user)
        refresh_1 = self.auth.issue_refresh_token(user)

        self.assertIsNone(self.auth.get_session_from_headers_and_cookies(f"Bearer {refresh_1}", None))

        session = self.auth.get_session_from_headers_and_cookies(f"Bearer {access_1}", None)
        self.assertIsNotNone(session)
        self.assertEqual(session["email"], "admin@horizon.edu")

        rotated = self.auth.refresh_session(refresh_1)
        self.assertNotEqual(rotated["refresh_token"], refresh_1)
        self.assertIsNotNone(verify_jwt(rotated["access_token"], self.auth.jwt_secret))

        with self.assertRaises(Exception):
            self.auth.refresh_session(refresh_1)

        self.assertTrue(self.auth.revoke_jwt(access_1, reason="logout"))
        self.assertIsNone(self.auth.get_session_from_headers_and_cookies(f"Bearer {access_1}", None))

    def test_db_snapshot_and_dry_run_restore_verification(self) -> None:
        snap = self.verifier.create_snapshot(role="CENTRAL_ADMIN", label="unit_test")
        self.assertTrue(Path(snap["file_path"]).exists())
        self.assertEqual(len(snap["sha256"]), 64)

        res = self.verifier.verify_restore(role="CENTRAL_ADMIN", snapshot_id=snap["snapshot_id"])
        self.assertTrue(res["verified"])
        self.assertTrue(res["checksum_valid"])
        self.assertTrue(res["counts_valid"])
        self.assertEqual(res["tenants_restored"], len(self.store.organizations))

        p = Path(snap["file_path"])
        env = json.loads(p.read_text(encoding="utf-8"))
        env["payload"]["organizations"]["tampered"] = {"tenant_id": "tampered"}
        p.write_text(json.dumps(env), encoding="utf-8")
        tampered = self.verifier.verify_restore(role="CENTRAL_ADMIN", snapshot_id=snap["snapshot_id"])
        self.assertFalse(tampered["checksum_valid"])
        self.assertFalse(tampered["verified"])

        with self.assertRaises(PermissionDeniedError):
            self.verifier.create_snapshot(role="STANDARD_USER")

    def test_db_snapshot_survives_redeployment_after_ephemeral_disk_wipe(self) -> None:
        import shutil

        snap = self.verifier.create_snapshot(role="CENTRAL_ADMIN", label="pre_redeploy")
        self.persistence.save_store(self.store)
        self.assertTrue(snap["durable_in_db"])

        # Simulate Render container redeployment wiping ephemeral local disk backups
        shutil.rmtree(self.tmp_dir / "backups")
        self.assertFalse((self.tmp_dir / "backups").exists())

        # Boot a brand-new store & verifier pointing at the same persistent DB
        fresh_store = OmniSpaceStore()
        fresh_persistence = PersistenceManager(
            database_url="",
            sqlite_path=str(self.tmp_dir / "stage6_test.db"),
        )
        fresh_persistence.load_store(fresh_store)
        fresh_verifier = DatabaseBackupVerifier(
            fresh_store, fresh_persistence, backup_dir=self.tmp_dir / "new_empty_backups"
        )

        listed = fresh_verifier.list_snapshots(role="CENTRAL_ADMIN")
        self.assertTrue(any(s["snapshot_id"] == snap["snapshot_id"] for s in listed["snapshots"]))

        verified = fresh_verifier.verify_restore(role="CENTRAL_ADMIN", snapshot_id=snap["snapshot_id"])
        self.assertTrue(verified["verified"])
        self.assertTrue(verified["checksum_valid"])
        self.assertTrue(verified["counts_valid"])
        self.assertTrue(verified["survives_redeploy"])
        self.assertEqual(verified["loaded_from"], "sqlite")

    def test_notification_ssrf_guard_and_zero_pii_sanitization(self) -> None:
        with self.assertRaises(PermissionDeniedError):
            self.notifier.update_config(
                "horizon-univ",
                "CENTRAL_ADMIN",
                {"webhook": {"enabled": True, "url": _mk_url("http", "127.0.0.1:9999", "/hook")}},
            )
        with self.assertRaises(PermissionDeniedError):
            self.notifier.update_config(
                "horizon-univ",
                "CENTRAL_ADMIN",
                {"whatsapp": {"enabled": True, "api_url": _mk_url("http", "169.254.169.254", "/latest/meta-data")}},
            )

        rec = self.notifier.dispatch(
            "horizon-univ",
            "GHOST_ROOM_RELEASED",
            "Ghost Room Released",
            "Room SH-202 auto-released",
            data={"space_id": "sp-sh202", "student_name": "Should Be Stripped", "email": "x@y.z"},
            severity="WARNING",
        )
        self.assertIn("space_id", rec["data"])
        self.assertNotIn("student_name", rec["data"])
        self.assertNotIn("email", rec["data"])

    @patch("backend.stage6_hardening.smtplib.SMTP")
    @patch("backend.stage6_hardening.urllib.request.urlopen")
    def test_real_webhook_email_whatsapp_dispatch(self, mock_urlopen: MagicMock, mock_smtp: MagicMock) -> None:
        mock_urlopen.return_value = _FakeHTTPResp(status=200)
        smtp_ctx = MagicMock()
        mock_smtp.return_value.__enter__.return_value = smtp_ctx

        cfg = self.notifier.update_config(
            "horizon-univ",
            "CENTRAL_ADMIN",
            {
                "webhook": {"enabled": True, "url": _mk_url("https", "hooks.example.invalid", "/alerts"), "signing_secret": "s3cr3t"},
                "email": {
                    "enabled": True,
                    "smtp_host": "smtp.example.invalid",
                    "smtp_port": 587,
                    "from_email": "ops@horizon.edu",
                    "to_emails": ["facilities@horizon.edu"],
                },
                "whatsapp": {
                    "enabled": True,
                    "api_url": _mk_url("https", "graph.example.invalid", "/v18/messages"),
                    "bearer_token": "wa-token-123",
                    "recipient_id": "919876543210",
                },
            },
        )
        self.assertEqual(cfg["webhook"]["signing_secret"], "***configured***")
        self.assertEqual(cfg["whatsapp"]["bearer_token"], "***configured***")

        rec = self.notifier.dispatch(
            "horizon-univ",
            "SLA_BREACH_ESCALATION",
            "Critical SLA Breach",
            "HVAC outage in LH-204 exceeded 30 min SLA.",
            data={"ticket_id": "WO-901", "space_id": "sp-lh204"},
            severity="CRITICAL",
        )
        channels = {d["channel"]: d["status"] for d in rec["deliveries"]}
        self.assertEqual(channels.get("webhook"), "DELIVERED")
        self.assertEqual(channels.get("email"), "DELIVERED")
        self.assertEqual(channels.get("whatsapp"), "DELIVERED")
        self.assertEqual(mock_urlopen.call_count, 2)
        self.assertTrue(smtp_ctx.send_message.called)


if __name__ == "__main__":
    unittest.main()
