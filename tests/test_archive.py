"""Old records leave the daily data, stay findable, and go for good when the institution says so."""

from __future__ import annotations

import csv
import io
from datetime import timedelta

import backend.main as main_mod
from backend import archive
from backend.core import utc_now
from tests.campus_case import COLLEGE, CampusCase

OLDER = f"/api/v1/records/{COLLEGE}/older"
KEEP = f"/api/v1/records/{COLLEGE}/keep"
DAY = 24 * 60


class ArchiveCase(CampusCase):
    def setUp(self) -> None:
        super().setUp()
        self.db.save_store(self.store)
        with self.db.transaction_of(COLLEGE) as db:  # the archive outlives a reset only if a test forgets it
            db.execute("DELETE FROM omnispace_archive WHERE tenant_id = ?", (COLLEGE,))

    def add(self, make) -> None:
        with self.db.change(self.store, COLLEGE):
            make()

    def ticket(self, ticket_id: str, days_ago: float, status: str = "RESOLVED") -> None:
        at = self.at(-days_ago * DAY).isoformat()
        self.store.work_orders[ticket_id] = {
            "ticket_id": ticket_id, "tenant_id": COLLEGE, "space_id": "A101", "space_code": "A101", "description": f"Projector {ticket_id}",
            "status": status, "created_at": at, "resolved_at": at if status == "RESOLVED" else None}

    def visitor(self, pass_id: str, days_ago: float, status: str = "checked_out") -> None:
        self.store.gatepasses[pass_id] = {
            "pass_id": pass_id, "tenant_id": COLLEGE, "visitor_badge_ref": f"Guest {pass_id}", "host_label": "Dr Rao", "pass_type": "visitor",
            "status": status, "created_at": self.at(-days_ago * DAY).isoformat(), "valid_until": self.at(-days_ago * DAY).isoformat()}

    def tidy(self) -> int:
        return archive.move_old(self.db, self.store)

    def older(self, who=None, **params) -> dict:
        res = self.call("GET", OLDER, who or self.admin, **{"kind": "schedules", **params})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()


class TestMoving(ArchiveCase):
    def test_only_what_is_long_over_moves(self) -> None:
        def make() -> None:
            self.old = self.add_class("A101", -40 * DAY, -40 * DAY + 60)
            self.recent = self.add_class("A101", -5 * DAY, -5 * DAY + 60)
            self.coming = self.add_class("A101", 60, 120)
            for args in (("WO-old", 100), ("WO-new", 10), ("WO-open", 400, "OPEN")):
                self.ticket(*args)
            self.visitor("gp-old", 40)
            self.visitor("gp-new", 1)
        self.add(make)
        self.assertEqual(self.tidy(), 3)
        self.assertEqual(set(self.store.schedules) & {self.old, self.recent, self.coming}, {self.recent, self.coming})
        self.assertEqual({t for t in self.store.work_orders if t.startswith("WO-")}, {"WO-new", "WO-open"})
        self.assertEqual({p for p, r in self.store.gatepasses.items() if r["tenant_id"] == COLLEGE}, {"gp-new"})
        self.assertEqual([r["event_id"] for r in self.older()["records"]], [self.old])
        self.assertEqual(self.older()["records"][0]["room"], "A101")
        self.assertEqual(self.tidy(), 0)

    def test_nothing_is_lost_if_it_fails_half_way(self) -> None:
        self.add(lambda: self.ticket("WO-old", 100))
        write, self.db.write = self.db.write, None  # the records cannot be saved, so the archive must not keep a copy either
        try:
            with self.assertRaises(TypeError):
                self.tidy()
        finally:
            self.db.write = write
        self.assertIn("WO-old", self.store.work_orders)
        self.assertEqual(self.older(kind="work_orders")["total"], 0)

    def test_thousands_move_in_small_steps_and_other_changes_get_their_turn(self) -> None:
        self.add(lambda: [self.ticket(f"WO-{n}", 100) for n in range(2 * archive.BATCH + 5)])
        turns = []
        change = self.db.change
        self.db.change = lambda *a: turns.append(1) or change(*a)
        self.addCleanup(self.db.__dict__.pop, "change", None)
        self.assertEqual(self.tidy(), 2 * archive.BATCH + 5)
        self.assertEqual(len(turns), 3)


class TestFinding(ArchiveCase):
    def setUp(self) -> None:
        super().setUp()
        self.add(lambda: [self.add_class("A101" if n % 2 else "A102", (-40 - n) * DAY, (-40 - n) * DAY + 60, f"Physics {n}") for n in range(7)])
        self.tidy()

    def test_newest_first_page_by_page(self) -> None:
        first = self.older(limit=3)
        self.assertEqual(([r["course_or_dept_code"] for r in first["records"]], first["total"]), (["Physics 0", "Physics 1", "Physics 2"], 7))
        second = self.older(limit=3, before=first["next"])
        third = self.older(limit=3, before=second["next"])
        self.assertEqual([r["course_or_dept_code"] for r in second["records"] + third["records"]], [f"Physics {n}" for n in range(3, 7)])
        self.assertIsNone(third["next"])

    def test_searching(self) -> None:
        self.assertEqual([r["course_or_dept_code"] for r in self.older(search="physics 5")["records"]], ["Physics 5"])
        self.assertEqual(self.older(search="A102")["total"], 4)
        self.assertEqual(self.older(search="100%")["total"], 0)  # a % in the search is a %, not "anything"
        self.assertEqual(self.call("GET", OLDER, self.admin, kind="secrets").status_code, 400)

    def test_as_a_spreadsheet(self) -> None:
        def make() -> None:
            made = self.store.schedules.pop(self.add_class("A101", -90 * DAY, -90 * DAY + 60, '=HYPERLINK("http://x")'))
            self.store.schedules["ev-formula"] = {**made, "event_id": "ev-formula"}
        self.add(make)
        self.tidy()
        res = self.call("GET", f"{OLDER}.csv", self.admin, kind="schedules")
        rows = list(csv.DictReader(io.StringIO(res.text.removeprefix("\ufeff"))))
        self.assertEqual((len(rows), rows[0]["Class"], rows[0]["Room"]), (8, "Physics 0", "A102"))
        self.assertTrue(rows[-1]["Class"].startswith("'="), "a spreadsheet must not run it as a formula")
        self.assertIn("attachment", res.headers["content-disposition"])

    def test_staff_only_and_only_their_own(self) -> None:
        self.assertEqual(self.older(self.manager)["total"], 7)
        for who, expected in ((self.teacher, 403), (self.student, 403), (self.login("CENTRAL_ADMIN", "horizon-univ"), 403), (self.login("MASTER_OWNER"), 403)):
            for path in (OLDER, f"{OLDER}.csv"):
                self.assertEqual(self.call("GET", path, who, kind="schedules").status_code, expected)


class TestHowLongRecordsAreKept(ArchiveCase):
    def test_the_admin_decides_and_what_is_past_that_goes_for_good(self) -> None:
        self.add(lambda: [self.visitor("gp-100", 100), self.visitor("gp-170", 170)])
        self.tidy()
        self.assertEqual(self.older(kind="gatepasses")["total"], 2)
        self.assertEqual(self.call("GET", KEEP, self.admin).json()["keep_days"]["gatepasses"], 180)

        body = {"tenant_id": COLLEGE, "keep_days": {"gatepasses": 120}}
        self.assertEqual(self.call("PUT", KEEP, self.manager, body).status_code, 403)
        self.assertEqual(self.call("PUT", KEEP, self.admin, body).json()["keep_days"]["gatepasses"], 120)
        self.tidy()
        self.assertEqual([r["pass_id"] for r in self.older(kind="gatepasses")["records"]], ["gp-100"])

    def test_silly_values_are_refused(self) -> None:
        for keep in ({"gatepasses": 5}, {"gatepasses": 99999}, {"spaces": 100}):
            self.assertEqual(self.call("PUT", KEEP, self.admin, {"tenant_id": COLLEGE, "keep_days": keep}).status_code, 400, keep)


class TestAroundIt(ArchiveCase):
    def test_a_backup_holds_the_archive(self) -> None:
        import os
        from unittest.mock import patch

        from backend import backup

        self.add(lambda: self.ticket("WO-old", 100))
        self.tidy()
        with patch.dict(os.environ, {"BACKUP_KEY": "b" * 20 + "7Tz1" * 5}):
            document = backup.make(self.db, COLLEGE)
            with self.db.transaction_of(COLLEGE) as db:
                db.execute("DELETE FROM omnispace_archive WHERE tenant_id = ?", (COLLEGE,))
            backup.restore(self.db, document, replace=True)
        self.assertEqual([r["ticket_id"] for r in self.older(kind="work_orders")["records"]], ["WO-old"])

    def test_a_calendar_file_does_not_bring_old_classes_back(self) -> None:
        start, recent = utc_now() - timedelta(days=60), utc_now() - timedelta(days=3)
        ics = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + "".join(
            f"BEGIN:VEVENT\r\nUID:{uid}\r\nSUMMARY:{uid}\r\nLOCATION:A101\r\nDTSTART:{at:%Y%m%dT%H%M%SZ}\r\nDTEND:{at + timedelta(hours=1):%Y%m%dT%H%M%SZ}\r\nEND:VEVENT\r\n"
            for uid, at in (("old", start), ("recent", recent))) + "END:VCALENDAR\r\n"
        res = main_mod.calendar_connector.import_ics(COLLEGE, "CENTRAL_ADMIN", ics)
        self.assertEqual((res["imported"], [c["title"] for c in self.store.schedules.values() if c.get("ics_uid")]), (1, ["recent"]))
