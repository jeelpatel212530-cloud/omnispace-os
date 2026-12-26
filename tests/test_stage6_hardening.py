"""Stage 6 Production Hardening & Real Notification Dispatch unit tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from backend.auth import AuthManager, verify_jwt
from backend.core import OmniSpaceStore, PermissionDeniedError
from backend.persistence import PersistenceManager
from backend.pre_stage6_upgrades import RealtimeEventBroker
from backend.stage6_hardening import (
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
    @patch("backend.outbound.urlopen")
    def test_real_webhook_email_whatsapp_dispatch(self, mock_urlopen: MagicMock, mock_smtp: MagicMock) -> None:
        mock_urlopen.return_value = _FakeHTTPResp(status=200)
        smtp_ctx = MagicMock()
        mock_smtp.return_value.__enter__.return_value = smtp_ctx
        smtp_ctx.sock.getpeername.return_value = ("8.8.8.8", 587)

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
