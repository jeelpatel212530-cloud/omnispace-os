"""Who changed what: every change, refusal and saved list has a line, and a line touched in the database is noticed."""

import json
import tempfile
import unittest
from datetime import timedelta
from typing import Any, Dict, List
from unittest.mock import patch

from backend import audit_trail, backup, deps
from backend.core import utc_now
from backend.database import transaction
from backend.persistence import PersistenceManager
from tests.campus_case import COLLEGE, CampusCase
from tests.test_access_control import HOME

A = f"/api/v1/audit/{COLLEGE}"


class AuditCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        with deps.persistence.change(self.store, COLLEGE):
            pass
        self.sql("DELETE FROM omnispace_logs WHERE tenant_id = ? AND collection = 'audit_trail'", COLLEGE)
        self.sql("DELETE FROM omnispace_records WHERE tenant_id = ? AND collection = 'audit_head'", COLLEGE)

    def sql(self, text: str, *params: Any) -> List[Any]:
        with transaction(deps.persistence.database, change=True) as session:
            session.name_institution(COLLEGE)
            done = session.execute(text, params)
            return done.fetchall() if text.startswith("SELECT") else []

    def rows(self) -> List[Any]:
        found = self.sql("SELECT id, body FROM omnispace_logs WHERE tenant_id = ? AND collection = 'audit_trail' ORDER BY id", COLLEGE)
        return [(row_id, body if isinstance(body, dict) else json.loads(body)) for row_id, body in found]

    def lines(self, **query: Any) -> List[Dict[str, Any]]:
        res = self.client.get(A, params=query, headers=self.admin)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["lines"]

    def check(self) -> Dict[str, Any]:
        res = self.call("GET", f"{A}/check", self.admin)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def report(self, text: str = "Lamp is broken") -> None:
        res = self.post("/api/v1/work-orders/report", self.teacher, space_id="A101", description=text)
        self.assertEqual(res.status_code, 200, res.text)


class TestWhatIsWrittenDown(AuditCase):
    def test_a_change_a_refusal_and_a_saved_list(self) -> None:
        self.report("Secret words of mine")
        self.assertEqual(self.call("GET", A, self.student).status_code, 403)
        self.assertEqual(self.call("GET", f"{A}/list.csv", self.admin).status_code, 200)
        self.call("GET", "/api/v1/state", self.teacher, tenant_id=COLLEGE)  # looking is not written down
        now = self.lines()
        self.assertEqual([(line["result"], line["role"]) for line in now], [("downloaded", "CENTRAL_ADMIN"), ("refused", "STANDARD_USER"), ("done", "INSTRUCTOR")])
        self.assertIn("work_orders", now[2]["changed"])
        self.assertNotIn("Secret words", json.dumps([body for _, body in self.rows()]))
        self.assertEqual(len(self.lines(search="refused")), 1)
        self.assertTrue(self.check()["fine"])

    def test_only_admins_of_this_institution_read_it(self) -> None:
        self.report()
        for path in (A, f"{A}/check", f"{A}/list.csv"):
            for who in (self.student, self.teacher, self.manager, self.login("CENTRAL_ADMIN", HOME)):
                self.assertEqual(self.call("GET", path, who).status_code, 403, path)

    def test_a_failed_request_that_changed_nothing_has_no_line(self) -> None:
        self.assertGreaterEqual(self.post("/api/v1/work-orders/report", self.teacher, space_id="nowhere", description="x").status_code, 400)
        self.assertEqual([line for line in self.lines() if line["result"] == "done"], [])

    def test_all_pages(self) -> None:
        with patch.object(audit_trail, "SHOWN", 3):
            for n in range(7):
                self.report(f"Lamp {n}")
            seen, before = [], None
            while True:
                page = self.client.get(A, params={} if before is None else {"before": before}, headers=self.admin).json()
                seen += [line["number"] for line in page["lines"]]
                before = page["older"]
                if before is None:
                    break
        self.assertEqual(seen, [7, 6, 5, 4, 3, 2, 1])


    def test_door_tablets_accounts_and_sessions(self) -> None:
        made = self.post("/api/v1/auth/kiosk-tokens", self.admin, space_id="A101")
        self.assertEqual(made.status_code, 200, made.text)
        self.assertEqual(self.lines()[0]["changed"], ["door_tablets"])
        self.assertEqual(self.call("POST", "/api/v1/auth/revoke", self.teacher, {}).status_code, 200)
        self.assertEqual((self.lines()[0]["changed"], self.lines()[0]["role"]), (["sessions"], "INSTRUCTOR"))

    def test_a_changed_role_counts_at_once(self) -> None:
        """The token of somebody still says what they were when they signed in."""
        deps.auth_manager.update_user_role(self.email(self.student), "INSTRUCTOR")
        self.assertEqual(self.post("/api/v1/work-orders/report", self.student, space_id="A101", description="Lamp").status_code, 200)
        self.assertEqual(self.lines()[0]["role"], "INSTRUCTOR")
        mover = self.login("FACILITY_MANAGER", HOME, "mover@example.com")
        deps.persistence.update_user_role("mover@example.com", "FACILITY_MANAGER", COLLEGE)
        self.assertEqual(self.post("/api/v1/work-orders/report", mover, space_id="A101", description="Lamp").status_code, 200)
        self.assertEqual(self.lines()[0]["who"], "mover@example.com")


class TestTampering(AuditCase):
    def setUp(self) -> None:
        super().setUp()
        for n in range(5):
            self.report(f"Lamp {n}")
        self.assertTrue(self.check()["fine"])

    def noticed(self, words: str) -> None:
        found = self.check()
        self.assertFalse(found["fine"])
        self.assertIn(words, " ".join(found["problems"]))

    def test_a_changed_line(self) -> None:
        for at in (0, 2, 4):
            with self.subTest(at):
                row_id, body = self.rows()[at]
                self.sql("UPDATE omnispace_logs SET body = ? WHERE id = ?", json.dumps({**body, "who": "somebody.else@example.com"}), row_id)
                self.noticed(f"Line {at + 1} ")
                self.sql("UPDATE omnispace_logs SET body = ? WHERE id = ?", json.dumps(body), row_id)
        self.assertTrue(self.check()["fine"])

    def test_missing_lines(self) -> None:
        rows = self.rows()
        self.sql("DELETE FROM omnispace_logs WHERE id = ?", rows[2][0])
        self.noticed("Between line 2 and line 4")

    def test_the_newest_or_oldest_missing(self) -> None:
        rows = self.rows()
        self.sql("DELETE FROM omnispace_logs WHERE id = ?", rows[4][0])
        self.noticed("newest lines are missing")
        self.sql("DELETE FROM omnispace_logs WHERE id = ?", rows[0][0])
        self.noticed("oldest lines are missing")

    def test_everything_missing(self) -> None:
        self.sql("DELETE FROM omnispace_logs WHERE tenant_id = ? AND collection = 'audit_trail'", COLLEGE)
        self.noticed("newest lines are missing")
        self.sql("DELETE FROM omnispace_records WHERE tenant_id = ? AND collection = 'audit_head'", COLLEGE)
        self.assertEqual(self.check()["lines"], 0)

    def test_a_changed_note_of_the_ends(self) -> None:
        self.sql("DELETE FROM omnispace_logs WHERE id = ?", self.rows()[4][0])
        [(body,)] = self.sql("SELECT body FROM omnispace_records WHERE tenant_id = ? AND collection = 'audit_head'", COLLEGE)
        head = {**(body if isinstance(body, dict) else json.loads(body)), "last": 4, "last_seal": self.rows()[3][1]["seal"]}
        self.sql("UPDATE omnispace_records SET body = ? WHERE tenant_id = ? AND collection = 'audit_head'", json.dumps(head), COLLEGE)
        self.noticed("note of the first and the last line was changed")

    def test_another_server_secret_is_not_called_tampering(self) -> None:
        with patch.dict("os.environ", {"DATA_ENCRYPTION_SECRET": "another-secret-for-this-test-only-0123456789"}):
            found = deps.audit_trail.check(COLLEGE, "CENTRAL_ADMIN")
            self.assertEqual((found["fine"], found["problems"], found["unchecked"]), (False, [], 5))  # not tampering, but not proved either
            self.assertIn("5 lines were sealed with an earlier secret", found["note"])

    def test_what_is_past_its_time_goes_without_alarm(self) -> None:
        self.assertEqual(self.forget_the_first(2), 2)
        self.assertTrue(self.check()["fine"], self.check())
        self.report()
        self.assertTrue(self.check()["fine"])
        self.assertEqual(self.forget_the_first(1), 1)
        self.assertTrue(self.check()["fine"], self.check())

    def forget_the_first(self, how_many: int) -> int:
        """What happens at night with lines that are past their time."""
        kept = len(self.rows()) - how_many
        tomorrow = (utc_now() + timedelta(days=1)).isoformat()
        with transaction(deps.persistence.database, change=True) as session:
            session.name_institution(COLLEGE)
            return deps.persistence._tidy_by_age(session, COLLEGE, "audit_trail", kept, tomorrow)

    def test_tidying_up_hides_nothing(self) -> None:
        self.sql("DELETE FROM omnispace_logs WHERE id = ?", self.rows()[0][0])
        self.noticed("oldest lines are missing")
        deps.persistence.tidy(self.store)
        self.noticed("oldest lines are missing")
        self.assertEqual(self.forget_the_first(2), 0)
        self.noticed("oldest lines are missing")

    def test_a_changed_line_does_not_go_unseen_with_its_time(self) -> None:
        row_id, body = self.rows()[1]
        self.sql("UPDATE omnispace_logs SET body = ? WHERE id = ?", json.dumps({**body, "timestamp": "2020-01-01T00:00:00+00:00"}), row_id)
        self.assertEqual(self.forget_the_first(3), 0)
        self.noticed("Line 2 ")

    def test_it_is_still_fine_after_a_backup_is_put_back(self) -> None:
        with patch.dict("os.environ", {"BACKUP_KEY": "k" * 40}):
            saved = backup.open_backup(backup.make(deps.persistence, COLLEGE))
        kept = [body for tenant, name, body in saved["logs"] if name == "audit_trail"]
        self.assertEqual([entry["number"] for entry in kept], [1, 2, 3, 4, 5])
        self.assertEqual(len([1 for row in saved["records"] if row[1] == "audit_head"]), 1)


class TestBackup(AuditCase):
    def test_a_backup_with_the_list_in_it_can_be_put_back_and_the_list_is_whole(self) -> None:
        """27 December 2026: the lines were written behind those of other lists, so a restored backup was refused as different."""
        for _ in range(2):
            self.report()
            with deps.persistence.change(self.store, COLLEGE):  # two lists in one change, the sealed one first
                self.store.audit_trail.insert(0, audit_trail.line(COLLEGE, "a@example.com", "CENTRAL_ADMIN", "SIGN IN", {}, "done"))
                self.store.emit_event(COLLEGE, "ROOM_CHANGED", {"space_id": "A101"})
        with patch.dict("os.environ", {"BACKUP_KEY": "b" * 64}), tempfile.TemporaryDirectory() as folder:
            document = backup.make(deps.persistence)
            target = PersistenceManager(database_url="", sqlite_path=f"{folder}/restored.db")
            self.assertGreater(backup.restore(target, document)["log_entries"], 3)
            self.assertEqual(audit_trail.AuditTrail(target).check(COLLEGE, "CENTRAL_ADMIN")["problems"], [])


if __name__ == "__main__":
    unittest.main()
