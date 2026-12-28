"""Attendance, days of the staff and visitor passes cannot be read by somebody who only has the database."""

import json
from datetime import timedelta

import pytest

from backend import archive, backup, deps
from backend.core import OmniSpaceStore, iso_now, utc_now
from backend.layout import current_work
from backend.sealed_records import SEALED
from tests.campus_case import COLLEGE
from tests.test_attendance import AttendanceCase
from tests.test_encryption_and_backup import HOME, NEW_SECRET, SECRET, content, open_db, run, secrets_in_the_environment, started  # noqa: F401

LONG_AGO = "2026-01-05T09:00:00+00:00"


def visitor(n: str, name: str, **more) -> dict:
    return {
        "pass_id": n, "tenant_id": HOME, "visitor_badge_ref": name, "pass_type": "VISITOR", "host_label": "Dean", "destination_space_id": None, "gate_id": "G1",
        "status": "approved", "valid_from": iso_now(), "valid_until": (utc_now() + timedelta(hours=1)).isoformat(), "created_at": iso_now(), **more}


def saved(db, name: str = "gatepasses", tenant_id: str = HOME) -> str:
    """All of it as somebody sees it who opens the database file, or on PostgreSQL gets past the wall between institutions."""
    with db.steady_view() as session:
        session.name_institution(tenant_id)
        rows = session.execute("SELECT body FROM omnispace_records WHERE collection = ?", (name,)).fetchall()
        rows += session.execute("SELECT body FROM omnispace_archive WHERE collection = ?", (name,)).fetchall()
    return json.dumps([row[0] for row in rows])


def write_plain(db, name: str, record_id: str, record: dict) -> None:
    """As the app saved it until December 2026."""
    with db._db() as session:
        session.execute("INSERT INTO omnispace_records (tenant_id, collection, record_id, body, seq) VALUES (?, ?, ?, ?, 1)", (HOME, name, record_id, json.dumps(record)))


class TestThroughTheApp(AttendanceCase):
    def test_marks_corrections_and_staff_days_are_not_readable_in_the_database(self) -> None:
        self.ready()
        event = self.lesson()
        self.take(event, k1="P", k2="A", k3="P", k4="P")
        with deps.persistence.change(self.store, COLLEGE):
            deps.attendance._staff_punch(COLLEGE, self.teacher_email, utc_now(), "IN", "machine")
        for name in ("attendance_records", "attendance_totals", "staff_days"):
            text = saved(deps.persistence, name, COLLEGE)
            self.assertIn("sealed", text, name)
            for readable in ("21CS00", "marks", "DBMS", "came_at", "machine"):
                self.assertNotIn(readable, text, name)
        self.assertEqual(self.marks(event), {"1": "P", "2": "A", "3": "P", "4": "P"})


def test_a_visitor_is_not_readable_and_is_there_after_a_new_start(tmp_path) -> None:
    db = open_db(tmp_path)
    store, *_ = started(db)
    with db.change(store, HOME):
        store.gatepasses["gp-1"] = visitor("gp-1", "Zubeda Unlisted")
    assert "Zubeda" not in saved(db) and "Dean" not in saved(db)
    assert b"Zubeda" not in (tmp_path / "store.db").read_bytes()
    again, *_ = started(open_db(tmp_path))
    assert again.gatepasses["gp-1"]["visitor_badge_ref"] == "Zubeda Unlisted"
    with db.change(store, HOME):
        del store.gatepasses["gp-1"]
    db.refresh(again)
    assert "gp-1" not in store.gatepasses


def test_a_record_moved_to_another_place_or_changed_is_not_believed(tmp_path) -> None:
    db = open_db(tmp_path)
    store, *_ = started(db)
    with db.change(store, HOME):
        store.gatepasses["gp-1"] = visitor("gp-1", "One")
        store.gatepasses["gp-2"] = visitor("gp-2", "Two")
    with db._db() as session:
        session.execute(
            "UPDATE omnispace_records SET body = (SELECT body FROM omnispace_records WHERE record_id = 'gp-1' AND collection = 'gatepasses') "
            "WHERE record_id = 'gp-2' AND collection = 'gatepasses'")
    db = open_db(tmp_path)
    again, *_ = started(db)
    assert set(again.gatepasses) >= {"gp-1"} and "gp-2" not in again.gatepasses
    assert any("cannot be opened" in p for p in db.problems())


def test_what_was_saved_before_is_encrypted_once_also_in_the_archive(tmp_path) -> None:
    db = open_db(tmp_path)
    store, *_ = started(db)
    write_plain(db, "gatepasses", "gp-1", visitor("gp-1", "Zubeda Unlisted"))
    with db._db() as session:
        session.execute(
            "INSERT INTO omnispace_archive (tenant_id, collection, record_id, body, over_since) VALUES (?, 'gatepasses', 'gp-0', ?, ?)",
            (HOME, json.dumps(visitor("gp-0", "Farid Unlisted", valid_until=LONG_AGO)), "2026-01-05T09:00:00Z"))
    store = OmniSpaceStore()
    db.load_store(store)
    assert store.gatepasses["gp-1"]["visitor_badge_ref"] == "Zubeda Unlisted"  # readable for the app before and after
    assert archive.find(db, HOME, "gatepasses", "farid")["total"] == 1

    assert db.seal_old_records() == 2
    assert db.seal_old_records() == 0
    assert "Unlisted" not in saved(db)
    assert b"Unlisted" not in (tmp_path / "store.db").read_bytes()
    store, *_ = started(open_db(tmp_path))
    assert store.gatepasses["gp-1"]["visitor_badge_ref"] == "Zubeda Unlisted"
    assert [r["pass_id"] for r in archive.find(db, HOME, "gatepasses", "FARID")["records"]] == ["gp-0"]


def test_old_visitors_are_found_page_by_page(tmp_path) -> None:
    db = open_db(tmp_path)
    store, *_ = started(db)
    with db.change(store, HOME):
        for n in range(7):
            store.gatepasses[f"gp-{n}"] = visitor(f"gp-{n}", f"Guest {'even' if n % 2 == 0 else 'odd'}", valid_until=(utc_now() - timedelta(days=60 - n)).isoformat())
    assert archive.move_old(db, store) >= 7 and "gp-1" not in store.gatepasses
    assert "Guest" not in saved(db)
    first = archive.find(db, HOME, "gatepasses", "Guest EVEN", limit=3)
    assert ([r["pass_id"] for r in first["records"]], first["total"]) == (["gp-6", "gp-4", "gp-2"], 4)
    rest = archive.find(db, HOME, "gatepasses", "Guest EVEN", before=first["next"], limit=3)
    assert ([r["pass_id"] for r in rest["records"]], rest["next"]) == (["gp-0"], None)


def test_with_another_secret_the_app_starts_says_so_and_loses_nothing(tmp_path, monkeypatch) -> None:
    db = open_db(tmp_path)
    store, *_ = started(db)
    with db.change(store, HOME):
        store.gatepasses["gp-1"] = visitor("gp-1", "Zubeda Unlisted")

    monkeypatch.setenv("DATA_ENCRYPTION_SECRET", NEW_SECRET)
    db = open_db(tmp_path)
    locked, vault, *_ = started(db)
    assert "gp-1" not in locked.gatepasses and vault.problems()
    with pytest.raises(ValueError, match="reencrypt"), db.change(locked, HOME):
        locked.gatepasses["gp-2"] = visitor("gp-2", "Nobody")
    assert current_work.get() is None

    done = run("reencrypt.py", db=tmp_path / "store.db", DATA_ENCRYPTION_SECRET=NEW_SECRET, OLD_SECRET=SECRET)
    assert done.returncode == 0, done.stderr
    db.refresh(locked)  # the worker that was running all along
    db.refresh(locked)
    assert locked.gatepasses["gp-1"]["visitor_badge_ref"] == "Zubeda Unlisted"


def test_a_backup_and_a_move_file_bring_it_all_back(tmp_path, monkeypatch) -> None:
    db = open_db(tmp_path)
    store, *_ = started(db)
    with db.change(store, HOME):
        store.gatepasses["gp-1"] = visitor("gp-1", "Zubeda Unlisted")
    before = content(db)
    whole = backup.make(db)
    move, key = backup.make_move_file(db, HOME)

    new = open_db(tmp_path, "new")
    backup.restore(new, whole)
    assert content(new) == before
    monkeypatch.setenv("DATA_ENCRYPTION_SECRET", NEW_SECRET)
    monkeypatch.setenv("MOVE_KEY", key)
    own = open_db(tmp_path, "own")
    backup.restore(own, move)
    for database, secret in ((new, SECRET), (own, NEW_SECRET)):
        monkeypatch.setenv("DATA_ENCRYPTION_SECRET", secret)
        there, *_ = started(database)
        assert there.gatepasses["gp-1"]["visitor_badge_ref"] == "Zubeda Unlisted"


def test_a_backup_from_before_is_put_back_as_it_was_and_encrypted_afterwards(tmp_path) -> None:
    db = open_db(tmp_path)
    started(db)
    write_plain(db, "gatepasses", "gp-1", visitor("gp-1", "Zubeda Unlisted"))
    file = backup.write_file(backup.make(db), tmp_path / "copies")
    done = run("restore.py", file, db=tmp_path / "new.db")
    assert done.returncode == 0 and "identical" in done.stdout, done.stderr
    new = open_db(tmp_path, "new")
    assert "Unlisted" not in saved(new)
    store, *_ = started(new)
    assert store.gatepasses["gp-1"]["visitor_badge_ref"] == "Zubeda Unlisted"


def test_what_is_encrypted() -> None:
    assert SEALED == {"gatepasses", "attendance_records", "attendance_totals", "attendance_requests", "staff_days"}
