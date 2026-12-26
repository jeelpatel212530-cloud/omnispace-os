"""How data is saved: in rows, only what changed, all or nothing. Runs on a temporary SQLite file."""

import copy
import gzip
import json
import threading
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import backend.main as main_mod
from backend import layout
from backend.core import OmniSpaceStore, iso_now, utc_now
from backend.governance import GovernanceEngine
from backend.layout import LOGS, PLATFORM, differences, parts_that_differ
from backend.persistence import ChangedMeanwhile, PersistenceManager, Work
from backend.platform_access import PlatformAccess
from tests.test_access_control import api_routes, fill

HOME = "horizon-univ"
OTHER = "apex-coaching"
OLD_TEXT = Path(__file__).parent / "old_store_2026_12.json.gz"  # saved by the version before rows, from its test campus


def old_text() -> str:
    return gzip.decompress(OLD_TEXT.read_bytes()).decode()


@pytest.fixture
def db(tmp_path):
    return PersistenceManager(database_url="", sqlite_path=str(tmp_path / "store.db"))


@pytest.fixture
def store(db):
    store = OmniSpaceStore()
    GovernanceEngine(store)
    db.save_store(store)
    return store


def loaded(db) -> OmniSpaceStore:
    """What another worker, or this one after a restart, sees."""
    store = OmniSpaceStore()
    assert db.load_store(store)
    return store


def row_count(db) -> dict:
    with db._db() as session:
        return {t: session.execute(f"SELECT count(*) FROM omnispace_{t}").fetchone()[0] for t in ("records", "logs")}


# ------------------------------------------------------------------
# Only what changed
# ------------------------------------------------------------------
def test_everything_survives_a_restart(db, store) -> None:
    assert parts_that_differ(store.shared_data, loaded(db).shared_data) == []


def test_a_change_writes_only_the_records_it_touched(db, store) -> None:
    work = Work(db, store, hold=[HOME])
    token = layout.current_work.set(work)
    store.space_live_state["sp-sh201"]["is_occupied"] = True
    store.work_orders["wo-1"] = {"ticket_id": "wo-1", "tenant_id": HOME}
    store.emit_event(HOME, "CHECKED_IN", {"space_id": "sp-sh201"})
    changes = work.view.changes()
    work.finish()
    layout.current_work.reset(token)

    assert [row[:2] for row in changes.rows[HOME]] == [("space_live_state", "sp-sh201"), ("work_orders", "wo-1")]
    assert [name for name, _ in changes.entries[HOME]] == ["event_feed"]
    assert loaded(db).space_live_state["sp-sh201"]["is_occupied"] is True


def test_changes_deep_inside_a_record_are_found(db, store) -> None:
    with db.change(store, HOME):
        store.spaces["sp-lh204"]["rect"]["x"] = 999
        store.spaces["sp-lh204"]["tags"].append("whiteboard")
    after = loaded(db).spaces["sp-lh204"]
    assert after["rect"]["x"] == 999 and after["tags"][-1] == "whiteboard"


def test_deleted_records_stay_deleted_everywhere(db, store) -> None:
    other_worker = loaded(db)
    with db.change(store, HOME):
        del store.schedules["ev-cs301"]
    db.refresh(other_worker)
    assert "ev-cs301" not in other_worker.schedules
    assert "ev-cs301" not in loaded(db).schedules


def test_people_and_roles_are_kept_per_institution(store) -> None:
    before = store.shared_data["governance_state"]
    after = copy.deepcopy(before)
    after["org_members"][HOME].append({"member_id": "m-new", "email": "new@horizon.edu"})
    after["org_workspaces"][OTHER]["max_org_admins"] = 9
    after["master_admins"] = {"madm-1": {"email": "a@example.com"}}
    rows = differences({"governance_state": before}, {"governance_state": after}).rows
    assert [row[1] for row in rows[HOME]] == ["org_members/m-new"]
    assert [row[1] for row in rows[OTHER]] == ["org_workspaces"]
    assert [row[1:] for row in rows[PLATFORM]] == [("master_admins", after["master_admins"])]


def test_every_collection_of_the_store_is_saved(store) -> None:
    """A new one needs a line in backend/layout.py. Without it, it would live in one worker's memory only."""
    unsaved = [name for name, value in vars(store).items() if isinstance(value, (dict, list)) and not name.startswith("_")]
    assert unsaved == ["shared_data"]


def test_an_emptied_list_of_master_admins_is_not_filled_again(db, store) -> None:
    with db.change(store):
        store.governance_state["master_admins"].clear()
    after = loaded(db)
    GovernanceEngine(after)
    assert after.governance_state["master_admins"] == {}


# ------------------------------------------------------------------
# All or nothing
# ------------------------------------------------------------------
def test_a_change_that_fails_leaves_no_trace(db, store) -> None:
    before = copy.deepcopy(store.shared_data)
    with pytest.raises(ZeroDivisionError), db.change(store, HOME):
        store.spaces["sp-lh204"]["name"] = "Half done"
        store.occupancy_logs.append({"tenant_id": HOME})
        db.upsert_user({"email": "half@done.edu", "sub": "x", "name": "x", "last_login_at": iso_now()})
        _ = 1 / 0
    assert store.shared_data == before
    assert loaded(db).spaces["sp-lh204"]["name"] != "Half done"
    assert db.get_user("half@done.edu") is None


def test_nobody_sees_a_change_before_it_is_saved(db, store) -> None:
    seen = []
    with db.change(store, HOME):
        store.spaces["sp-lh204"]["name"] = "Not saved yet"
        seen.append(store.shared_data["spaces"]["sp-lh204"]["name"])
    assert seen != ["Not saved yet"] and store.spaces["sp-lh204"]["name"] == "Not saved yet"


def test_work_without_the_turn_notices_it_was_overtaken(db, store) -> None:
    slow = Work(db, store)  # for example an AI answer that takes ten seconds
    slow.view["spaces"]["sp-lh204"]["name"] = "From slow work"
    with db.change(store, HOME):
        store.schedules["ev-cs301"]["attendee_count"] = 1
    with pytest.raises(ChangedMeanwhile):
        slow.finish(strict=True)
    assert loaded(db).spaces["sp-lh204"]["name"] != "From slow work"


def test_work_that_only_adds_to_a_log_is_never_in_the_way(db, store) -> None:
    slow = Work(db, store)
    slow.view["copilot_audit"].insert(0, {"tenant_id": HOME, "prompt": "Which rooms are free?"})
    with db.change(store, HOME):
        store.schedules["ev-cs301"]["attendee_count"] = 1
    slow.finish(strict=True)
    assert loaded(db).copilot_audit[0]["prompt"] == "Which rooms are free?"


# ------------------------------------------------------------------
# Logs
# ------------------------------------------------------------------
def test_a_busy_institution_does_not_push_out_anothers_log(db, store) -> None:
    with db.change(store, OTHER):
        store.security_audit_log.insert(0, {"tenant_id": OTHER, "action": "the only entry"})
    for n in range(30):
        with db.change(store, HOME):
            store.security_audit_log.insert(0, {"tenant_id": HOME, "action": n})
            store.security_audit_log = store.security_audit_log[:5]  # some engines still shorten the common list
    for view in (store, loaded(db)):
        assert [e["action"] for e in view.security_audit_log if e["tenant_id"] == OTHER] == ["the only entry"]
        assert [e["action"] for e in view.security_audit_log if e["tenant_id"] == HOME] == list(range(29, -1, -1))


def test_old_log_entries_go_when_the_institution_has_enough_newer_ones(db, store) -> None:
    keep = LOGS["event_feed"].keep
    with db.change(store, HOME):
        for n in range(keep + 50):
            store.emit_event(HOME, "N", {"n": n})
    others = [e for e in store.event_feed if e["tenant_id"] != HOME]
    db.tidy(store)
    with db._db() as session:
        left = session.execute("SELECT count(*) FROM omnispace_logs WHERE collection = 'event_feed' AND tenant_id = ?", (HOME,)).fetchone()[0]
    assert left == keep
    after = loaded(db).event_feed
    assert next(e for e in after if e["tenant_id"] == HOME)["payload"]["n"] == keep + 49
    assert [e for e in after if e["tenant_id"] != HOME] == others


def days_ago(days: float) -> str:
    return (utc_now() - timedelta(days=days)).isoformat()


def test_security_logs_stay_for_more_than_a_year_however_many_there_are(db, store) -> None:
    with patch.object(LOGS["security_audit_log"], "keep", 10), db.change(store, HOME):
        store.security_audit_log.clear()
        for days in (500, 450, 399, 200, 1):
            for n in range(8):
                store.security_audit_log.insert(0, {"tenant_id": HOME, "action": f"{days}/{n}", "timestamp": days_ago(days)})
    with patch.object(LOGS["security_audit_log"], "keep", 10):
        db.tidy(store)
        db.tidy(store)  # nothing more goes the second time
    with db._db() as session:
        left = [json.loads(row[0])["action"].partition("/")[0] for row in session.execute(
            "SELECT body FROM omnispace_logs WHERE collection = 'security_audit_log' AND tenant_id = ? ORDER BY id", (HOME,)).fetchall()]
    assert left == ["399"] * 8 + ["200"] * 8 + ["1"] * 8


def test_who_looked_and_who_changed_rights_stays_for_more_than_a_year(db, store) -> None:
    access, people = PlatformAccess(store, db), GovernanceEngine(store)
    for n in range(520):
        access._log(HOME, "USED", "owner@example.com", f"Area {n}")
        people._log_org_permission_change(HOME, "CENTRAL_ADMIN", "MEMBER_ADDED", f"Person {n}")
    logs = (store.platform_access_log, people._ensure_state()["org_permission_history"][HOME], people._ensure_state()["org_private_activity"][HOME])
    for log in logs:
        assert len([e for e in log if e.get("tenant_id", HOME) == HOME]) >= 520
        for entry in log[-300:]:
            entry["at" if "at" in entry else "timestamp"] = days_ago(500)
    access._log(HOME, "USED", "owner@example.com", "One more")
    people._log_org_permission_change(HOME, "CENTRAL_ADMIN", "MEMBER_ADDED", "One more")
    for log in (store.platform_access_log, people._ensure_state()["org_permission_history"][HOME], people._ensure_state()["org_private_activity"][HOME]):
        assert len(log) < 520  # what is older than that goes, as far as there is enough that is newer


# ------------------------------------------------------------------
# Data saved by the version before rows
# ------------------------------------------------------------------
def test_the_old_single_text_moves_into_rows_once_without_loss(db) -> None:
    text = old_text()
    with db._db() as session:
        session.execute("INSERT INTO omnispace_state_store (state_key, payload) VALUES ('primary_snapshot', ?)", (text,))
    old = json.loads(text)
    store = loaded(db)
    in_memory = {name: old.get(name, layout.PARTS[name].empty()) for name in store.shared_data if name != "occupancy_logs"}
    assert parts_that_differ({**in_memory, "occupancy_logs": []}, store.shared_data) == []
    with db._db() as session:  # sensor readings are only in the database: all of them, and added up per hour
        saved = [json.loads(body) for body, in session.execute("SELECT body FROM omnispace_logs WHERE collection = 'occupancy_logs' ORDER BY id")]
        assert session.execute("SELECT SUM(readings) FROM omnispace_occupancy_hours").fetchone()[0] == len(saved)
    assert sorted(map(str, saved)) == sorted(map(str, old["occupancy_logs"])) and saved
    assert set(old) - set(store.shared_data) == {"db_snapshots"}  # an index of copies in the same database, not data

    with db.change(store, HOME):
        store.spaces["sp-lh204"]["name"] = "Renamed after the move"
    rows = row_count(db)
    assert loaded(db).spaces["sp-lh204"]["name"] == "Renamed after the move"  # a second start does not move it again
    assert row_count(db) == rows
    with db._db() as session:
        assert session.execute("SELECT payload FROM omnispace_state_store").fetchone()[0] == text


# ------------------------------------------------------------------
# Through the web
# ------------------------------------------------------------------
class TestRequests(unittest.TestCase):
    def setUp(self) -> None:
        self.db, self.store = main_mod.persistence, main_mod.store
        main_mod.rate_limiter.enabled = False
        self.addCleanup(setattr, main_mod.rate_limiter, "enabled", True)
        self.db.reset_store(self.store)
        self.addCleanup(self.db.reset_store, self.store)
        self.client = TestClient(main_mod.app, raise_server_exceptions=False)

    def test_a_refused_request_saves_its_audit_entry_and_nothing_else(self) -> None:
        res = self.client.get(f"/api/v1/org-profile/{HOME}?tenant_id={OTHER}&role=CENTRAL_ADMIN")
        self.assertEqual(res.status_code, 403, res.text)
        entry = loaded(self.db).security_audit_log[0]
        self.assertEqual((entry["tenant_id"], entry["outcome"]), (HOME, "DENIED_CROSS_TENANT"))

    def test_what_a_read_fills_in_on_first_use_is_saved(self) -> None:
        self.assertNotIn(HOME, self.store.sla_policies)
        policy = self.client.get(f"/api/v1/sla/{HOME}/policy").json()
        self.assertEqual(loaded(self.db).sla_policies[HOME]["updated_at"], policy["updated_at"])

    def test_a_read_leaves_the_shared_data_as_it_is_in_the_database(self) -> None:
        """A read that changes a big collection in place would be seen by this worker only. None may."""
        with self.db.change(self.store, HOME):
            main_mod.gatepass_engine.create_gatepass(HOME, "CENTRAL_ADMIN", "V", valid_until_iso="2026-01-01T00:00:00Z", auto_approve=True)
        asked = 0
        for method, path in api_routes():
            if method != "GET" or "stream" in path:
                continue
            self.client.get(fill(path, HOME), params={"tenant_id": HOME, "role": "CENTRAL_ADMIN", "disclaimer_accepted": "true"})
            asked += 1
            with self.subTest(path=path):
                self.assertEqual(parts_that_differ(self.store.shared_data, loaded(self.db).shared_data), [])
        self.assertGreater(asked, 40)

    def test_the_readiness_page_reports_a_role_that_ignores_the_walls(self) -> None:
        with patch.object(self.db, "rls_role_audit", {"role": "postgres", "safe": False}):
            page = self.client.get("/health/ready")
        self.assertEqual((page.status_code, page.json()["ready"], page.json()["status"]), (200, True, "degraded"))
        self.assertIn("ignores the walls between institutions", " ".join(page.json()["problems"]))

    def test_the_platform_teams_reads_are_counted_and_saved(self) -> None:
        from backend.auth import create_jwt

        am = main_mod.auth_manager
        saved = am.require_auth, am.master_owner_email
        am.require_auth, am.master_owner_email = True, "owner@example.com"
        self.addCleanup(lambda: (setattr(am, "require_auth", saved[0]), setattr(am, "master_owner_email", saved[1])))
        for email, role in (("owner@example.com", "MASTER_OWNER"), ("asha@horizon.edu", "CENTRAL_ADMIN")):
            self.db.upsert_user({"email": email, "sub": email, "name": email, "tenant_id": HOME, "role": role, "last_login_at": iso_now()})
        with self.db.change(self.store, HOME):
            main_mod.platform_access.allow(HOME, "asha@horizon.edu", "OWNER", hours=1, can_change=False)
        token = create_jwt({"email": "owner@example.com", "role": "MASTER_OWNER", "tenant_id": HOME}, am.jwt_secret)
        for _ in range(3):
            res = self.client.get("/api/v1/state", params={"tenant_id": HOME}, headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(res.status_code, 200, res.text)
        uses = [(e["who"], e["times"]) for e in loaded(self.db).platform_access_log if e["event"] == "USED"]
        self.assertEqual(uses, [("owner@example.com", 3)])

    def test_a_slow_answer_runs_again_with_the_turn_if_it_was_overtaken(self) -> None:
        runs = []

        def chat(tenant_id: str, _role: str, _prompt: str, **_more: object) -> dict:
            runs.append(self.store.schedules["ev-cs301"]["attendee_count"])
            if len(runs) == 1:  # while the AI is thinking, somebody else changes the timetable
                someone = threading.Thread(target=self._someone_else_changes_a_class)
                someone.start()
                someone.join()
            self.store.schedules["ev-cs301"]["status"] = "RELEASED"
            return {"response": "Released."}

        with patch.object(main_mod.copilot_agent, "chat", chat):
            res = self.client.post("/api/v1/copilot/chat", json={"tenant_id": HOME, "role": "CENTRAL_ADMIN", "prompt": "Release LH-204"})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(runs, [120, 7])
        after = loaded(self.db).schedules["ev-cs301"]
        self.assertEqual((after["status"], after["attendee_count"]), ("RELEASED", 7))

    def test_a_change_is_not_refused_because_of_what_it_fills_in_elsewhere(self) -> None:
        """Any request may set up what a new institution still lacks. Two doing so at once is nobody's fault."""
        if self.db.backend == "sqlite":
            self.skipTest("a SQLite file lets in one change at a time")
        runs = []
        create = main_mod.org_workspace_engine.create_task

        def create_task(*args, **kwargs) -> dict:
            runs.append(1)
            if len(runs) == 1:
                someone = threading.Thread(target=self._someone_else_sets_up_the_other_institution)
                someone.start()
                someone.join()
            self.store.org_profiles[OTHER] = {"encrypted": False}
            return create(*args, **kwargs)

        with patch.object(main_mod.org_workspace_engine, "create_task", create_task):
            res = self.client.post(f"/api/v1/org-workspace/{HOME}/tasks", json={"tenant_id": HOME, "role": "CENTRAL_ADMIN", "title": "T"})
        self.assertEqual((res.status_code, len(runs)), (200, 2), res.text)

    def _someone_else_sets_up_the_other_institution(self) -> None:
        other_worker = loaded(self.db)
        with self.db.change(other_worker, OTHER):
            other_worker.org_profiles[OTHER] = {"encrypted": False, "by": "someone else"}

    def _someone_else_changes_a_class(self) -> None:
        other_worker = loaded(self.db)
        with self.db.change(other_worker, HOME):
            other_worker.schedules["ev-cs301"]["attendee_count"] = 7

    def test_a_message_is_sent_after_saving_and_nobody_waits_for_it(self) -> None:
        sending, release = threading.Event(), threading.Event()

        def slow_webhook(_config: dict, _envelope: dict) -> dict:
            sending.set()
            release.wait(10)
            return {"channel": "webhook", "status": "DELIVERED"}

        with self.db.change(self.store, HOME):
            self.store.notification_configs[HOME] = {
                "enabled": True, "enabled_events": ["GATEPASS_REQUESTED"], "webhook": {"enabled": True, "url": "https://example.org"},
                "email": {}, "whatsapp": {}}
        body = {"tenant_id": HOME, "role": "CENTRAL_ADMIN", "visitor_label": "V"}
        with patch.object(main_mod.notification_dispatcher, "_send_webhook", slow_webhook):
            for _ in range(2):  # the second would wait if the first still held the institution's turn
                self.assertEqual(self.client.post(f"/api/v1/gatepasses/{HOME}", json=body).status_code, 200)
            self.assertTrue(sending.wait(5))
            release.set()
            deadline = time.time() + 5
            while len(loaded(self.db).notification_dispatch_log) < 2 and time.time() < deadline:
                time.sleep(0.05)
        self.assertEqual(len(loaded(self.db).notification_dispatch_log), 2)

    def test_live_screens_hear_of_a_change_only_after_it_is_saved(self) -> None:
        heard = []
        self.store.register_event_listener(heard.append)
        self.addCleanup(self.store._event_listeners.remove, heard.append)
        with self.assertRaises(ZeroDivisionError), self.db.change(self.store, HOME):
            self.store.emit_event(HOME, "NEVER_HAPPENED", {})
            _ = 1 / 0
        with self.db.change(self.store, HOME):
            self.store.emit_event(HOME, "HAPPENED", {})
            self.assertEqual(heard, [])
        self.assertEqual([e["event_type"] for e in heard], ["HAPPENED"])


if __name__ == "__main__":
    unittest.main()
