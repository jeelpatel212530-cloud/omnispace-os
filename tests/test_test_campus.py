"""The test institution must never reach real data, and must not exist in the real app."""

from __future__ import annotations

import importlib.util
import os
import unittest
from pathlib import Path
from unittest import mock

import backend.main as main_mod

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "test_campus.py"


def script():
    spec = importlib.util.spec_from_file_location("campus_script", SCRIPT)
    campus = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(campus)
    return campus


class TestTestCampus(unittest.TestCase):
    def test_it_says_which_packages_are_missing(self) -> None:
        campus = script()
        self.assertEqual(campus.missing_packages(), [])
        with mock.patch.object(campus, "find_spec", lambda name: None if name in ("openpyxl", "pytds") else True):
            self.assertEqual(campus.missing_packages(), ["openpyxl", "python-tds"])
        campus.ROOT = Path("/nowhere")  # the browser tests start it from another folder
        self.assertEqual(campus.missing_packages(), [])

    def test_it_ignores_the_real_database_and_google_settings(self) -> None:
        campus = script()
        real = {"DATABASE_URL": "postgresql://real/data", "GOOGLE_CLIENT_SECRET": "real", "REQUIRE_AUTH": "false"}
        with mock.patch.dict(os.environ, real):
            campus.configure()
            self.assertEqual((os.environ["DATABASE_URL"], os.environ["GOOGLE_CLIENT_SECRET"]), ("", ""))
            self.assertEqual(os.environ["REQUIRE_AUTH"], "true")
            self.assertTrue(os.environ["OMNISPACE_SQLITE_PATH"].endswith("test_campus.db"))

    def test_the_real_app_has_no_test_sign_in(self) -> None:
        self.assertFalse([r.path for r in main_mod.app.routes if "test-login" in getattr(r, "path", "")])


if __name__ == "__main__":
    unittest.main()
