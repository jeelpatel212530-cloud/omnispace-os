"""What the page Branches draws (frontend/branches.js), run with Node on real answers of the server. In a real browser: tests/e2e."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.campus_case import COLLEGE
from tests.test_branches import BASE, BranchCase

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(shutil.which("node"), "Node is not installed")
class TestThePage(BranchCase):
    def draw(self, who: dict, home: str = COLLEGE, **more) -> dict:
        answer = self.ok(self.call("GET", f"/api/v1/branches/{home}", who))
        with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
            json.dump({"answer": answer, "home": home, "time": "2027-01-15T04:30:00Z", **more}, file)
            file.flush()
            done = subprocess.run(["node", str(ROOT / "tests" / "js" / "branches_page.js"), str(ROOT / "frontend"), file.name], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_a_dot_and_a_card_for_each_branch_with_its_own_time(self) -> None:
        page = self.draw(self.admin)
        self.assertEqual(page["branchesCount"]["text"], "2 branches in 2 countries")
        self.assertEqual(page["branchMap"]["html"].count('class="branch-dot'), 2)
        self.assertIn('is-night "', page["branchMap"]["html"])
        self.assertIn("is-day is-here", page["branchMap"]["html"])
        cards = page["branchList"]["html"]
        self.assertIn("Friday, <strong>10:00</strong>", cards)
        self.assertIn('Friday, <strong>04:30</strong> <span class="muted">(5:30 h behind Ahmedabad)</span>', cards)
        self.assertIn("1 building · 1 room · 1 person", cards)
        self.assertIn("1 Example Street, United Kingdom", cards)  # the city is not said twice
        self.assertFalse(page["btnAddBranch"]["hidden"])
        self.assertIn("Ahmedabad", page["branchButton"]["html"])

    def test_a_student_opens_but_does_not_change(self) -> None:
        page = self.draw(self.student)
        acts = set(re.findall(r'data-act="(\w+)"', page["branchList"]["html"]))
        self.assertEqual(acts, {"openBranch"})
        self.assertIn("You may look around", page["branchList"]["html"])
        self.assertTrue(page["btnAddBranch"]["hidden"] and page["btnMoveBuilding"]["hidden"])

    def test_branches_close_together_share_a_dot_that_shows_only_them(self) -> None:
        self.add("Reading", country="GB", latitude=51.45, longitude=-0.97)
        self.add("Lima", country="PE")
        page = self.draw(self.admin)
        self.assertEqual(page["branchMap"]["html"].count('class="branch-dot'), 3)
        self.assertRegex(page["branchMap"]["html"], r">2</text>")
        only = self.draw(self.admin, press=self.london)
        self.assertEqual(only["branchList"]["html"].count("<li"), 1)
        self.assertFalse(only["branchesNear"]["hidden"])
        self.assertEqual(self.draw(self.admin, search="peru")["branchList"]["html"].count("<li"), 1)
        self.assertIn("No branch fits", self.draw(self.admin, search="atlantis")["branchList"]["html"])

    def test_a_branch_on_its_own_server_is_a_link(self) -> None:
        there = self.add("Lima", country="PE")
        self.ok(self.call("PATCH", f"{BASE}/{there}", self.admin, {"server": "https://lima.example.org"}))
        self.assertIn('href="https://lima.example.org" target="_blank" rel="noopener"', self.draw(self.student)["branchList"]["html"])

    def test_names_are_text_and_never_part_of_the_page(self) -> None:
        self.ok(self.call("PATCH", f"{BASE}/{self.london}", self.admin, {"name": '<img src=x onerror="alert(1)">', "address": "<b>x"}))
        page = self.draw(self.admin)
        for box in page.values():
            self.assertNotIn("<img", box["html"])
            self.assertNotIn("<b>x", box["html"])

    def test_the_first_steps_of_an_organisation_with_one_campus(self) -> None:
        self.store.organizations[self.london]["group"] = "somebody-else"
        self.assertIn('data-act="addBranch"', self.draw(self.admin)["branchesFirst"]["html"])
        del self.store.organizations[COLLEGE]["branch"]
        page = self.draw(self.admin)
        self.assertIn("First say where you are", page["branchesFirst"]["html"])
        self.assertTrue(page["branchMapCard"]["hidden"])
