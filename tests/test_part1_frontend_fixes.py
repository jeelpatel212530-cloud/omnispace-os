"""Targeted regression tests for Part 1 live Chrome frontend fixes."""
from __future__ import annotations

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent


class TestPart1FrontendFixes(unittest.TestCase):
    def test_no_invented_gps_or_elevators_in_wayfinding(self) -> None:
        app_js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("23.0365", app_js, "Must not hardcode Ahmedabad latitude fallback")
        self.assertNotIn("72.5462", app_js, "Must not hardcode Ahmedabad longitude fallback")
        self.assertNotIn('"Main elevator & ramp"', app_js, "Must not invent lifts/ramps when absent")
        self.assertNotIn("MAIN ENTRANCE • ELEVATOR &amp; STAIRS", app_js, "Must not hardcode elevator in corridor header")

    def test_work_orders_render_sla_due_at_and_status(self) -> None:
        app_js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        self.assertIn("w.sla_due_at", app_js, "Work order cards must display sla_due_at")
        self.assertIn("w.sla_status", app_js, "Work order cards must display sla_status")

    def test_sse_stops_reconnecting_when_sign_in_gate_is_active(self) -> None:
        v_js = (ROOT / "frontend" / "vertical_and_upgrades.js").read_text(encoding="utf-8")
        self.assertIn("isSignedOutGateActive", v_js, "SSE controller must check sign-in gate before connecting/reconnecting")
        self.assertIn("signInNotice", v_js, "SSE controller must inspect signInNotice visibility")


if __name__ == "__main__":
    unittest.main()
