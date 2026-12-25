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


if __name__ == "__main__":
    unittest.main()
