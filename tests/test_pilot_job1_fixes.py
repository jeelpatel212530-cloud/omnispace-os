"""Regression tests for Pre-Pilot Audit Job 1 fixes: S2, L1, L7, D1, D3, D4, D10, K1, K5."""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path
from typing import Any, List, Tuple

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from backend.core import OmniSpaceStore, utc_now
from backend.engines import RBACEnforcer, TelemetryAndGhostRoomEngine
from backend.main import app, background_scheduler, lifespan
from backend.persistence import DatabaseUnavailableError, PersistenceManager
from backend.routers.health import persistence_reset
from backend.routers.spaces import BuildingModeReq, set_building_mode


REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_request(path: str = "/api/v1/persistence/reset", method: str = "POST") -> Request:
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [],
        "query_string": b"",
        "client": ("127.0.0.1", 12345),
    }
    return Request(scope)


# ------------------------------------------------------------------
# S2: Persistence reset locked to MASTER_OWNER + Reset/E2E buttons removed
# ------------------------------------------------------------------
def test_s2_persistence_reset_requires_master_owner() -> None:
    req = _make_request("/api/v1/persistence/reset", "POST")

    # Default (no role -> STANDARD_USER) and all non-MASTER_OWNER roles must be rejected
    for role in ("STANDARD_USER", "INSTRUCTOR", "FACILITY_MANAGER", "CENTRAL_ADMIN", "MASTER_ADMIN"):
        with pytest.raises(HTTPException) as exc_info:
            persistence_reset(req, role=role)
        assert exc_info.value.status_code == 403, f"Expected 403 for {role}, got {exc_info.value.status_code}"

    # MASTER_OWNER succeeds
    ok = persistence_reset(req, role="MASTER_OWNER")
    assert ok["status"] == "reset_complete"


def test_s2_header_buttons_removed_and_listener_guarded() -> None:
    index_html = (REPO_ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    assert 'id="btnResetDemo"' not in index_html
    assert 'id="btnOpenE2E"' not in index_html

    app_js = (REPO_ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
    assert "btnResetDemo" not in app_js


# ------------------------------------------------------------------
# L1: Ghost scan only evaluates currently-active schedules >= 15 min past start
# ------------------------------------------------------------------
def test_l1_ghost_scan_skips_future_and_past_and_early_classes() -> None:
    local_store = OmniSpaceStore()
    engine = TelemetryAndGhostRoomEngine(local_store, RBACEnforcer(local_store))
    now = utc_now()

    # Put bldg-east into ACTIVE_RELEASE so any bug would visibly cancel schedules
    local_store.buildings["bldg-east"]["operational_mode"] = "ACTIVE_RELEASE"
    local_store.space_live_state["sp-sh201"]["is_occupied"] = False
    local_store.space_live_state["sp-sh201"]["anon_device_count"] = 0
    local_store.space_live_state["sp-sh203"]["is_occupied"] = False
    local_store.space_live_state["sp-sh203"]["anon_device_count"] = 0
    local_store.space_live_state["sp-wh101"]["is_occupied"] = False
    local_store.space_live_state["sp-wh101"]["anon_device_count"] = 0

    # Future class (2 days away)
    local_store.schedules["ev-future"] = {
        "event_id": "ev-future",
        "tenant_id": "horizon-univ",
        "space_id": "sp-sh201",
        "course_or_dept_code": "FUTURE-101",
        "start_time": (now + timedelta(days=2)).isoformat(),
        "end_time": (now + timedelta(days=2, hours=2)).isoformat(),
        "priority_weight": 50,
        "status": "ACTIVE",
    }
    # Already-ended class (ended 1 hour ago)
    local_store.schedules["ev-ended"] = {
        "event_id": "ev-ended",
        "tenant_id": "horizon-univ",
        "space_id": "sp-sh203",
        "course_or_dept_code": "PAST-101",
        "start_time": (now - timedelta(hours=3)).isoformat(),
        "end_time": (now - timedelta(hours=1)).isoformat(),
        "priority_weight": 50,
        "status": "ACTIVE",
    }
    # Just-started class (only 5 minutes in, < 15 min grace window)
    local_store.schedules["ev-just-started"] = {
        "event_id": "ev-just-started",
        "tenant_id": "horizon-univ",
        "space_id": "sp-wh101",
        "course_or_dept_code": "EARLY-101",
        "start_time": (now - timedelta(minutes=5)).isoformat(),
        "end_time": (now + timedelta(minutes=55)).isoformat(),
        "priority_weight": 50,
        "status": "ACTIVE",
    }

    res = engine.run_ghost_room_evaluation("horizon-univ")
    flagged_events = {f["event"] for f in res["evaluated_ghosts"]}

    assert "FUTURE-101" not in flagged_events
    assert "PAST-101" not in flagged_events
    assert "EARLY-101" not in flagged_events
    assert local_store.schedules["ev-future"]["status"] == "ACTIVE"
    assert local_store.schedules["ev-ended"]["status"] == "ACTIVE"
    assert local_store.schedules["ev-just-started"]["status"] == "ACTIVE"

    # Seeded ev-econ210 starts 20 min ago and ends 70 min from now -> MUST be released
    assert "ECON-210 Seminar (Ghost Booking)" in flagged_events
    assert local_store.schedules["ev-econ210"]["status"] == "RELEASED_GHOST"


# ------------------------------------------------------------------
# L7: Invalid operational_mode rejected with 400 & never defaults to ACTIVE_RELEASE
# ------------------------------------------------------------------
def test_l7_invalid_building_mode_rejected_and_safe_noop() -> None:
    with pytest.raises(HTTPException) as exc_info:
        set_building_mode(
            "bldg-east",
            BuildingModeReq(tenant_id="horizon-univ", operational_mode="SHADOW_RECOMEND"),
        )
    assert exc_info.value.status_code == 400

    good = set_building_mode(
        "bldg-east",
        BuildingModeReq(tenant_id="horizon-univ", operational_mode="SHADOW_RECOMMEND"),
    )
    assert good["operational_mode"] == "SHADOW_RECOMMEND"

    # Even if corrupted in store, ghost evaluation must NOT auto-release
    local_store = OmniSpaceStore()
    local_store.buildings["bldg-east"]["operational_mode"] = "TYPO_MODE"
    engine = TelemetryAndGhostRoomEngine(local_store, RBACEnforcer(local_store))
    res = engine.run_ghost_room_evaluation("horizon-univ")
    assert res["evaluated_ghosts"] == []
    assert local_store.schedules["ev-econ210"]["status"] == "ACTIVE"


# ------------------------------------------------------------------
# D1 & D3: PostgreSQL organization FK seeding, error propagation & startup read failure
# ------------------------------------------------------------------
class _RecordingCursor:
    def __init__(self, fail_on_substring: str | None = None) -> None:
        self.executed: List[Tuple[str, Any]] = []
        self.fail_on_substring = fail_on_substring

    def execute(self, sql: str, params: Any = None) -> None:
        self.executed.append((sql, params))
        if self.fail_on_substring and self.fail_on_substring in sql:
            raise RuntimeError(f"simulated PG failure on {self.fail_on_substring}")

    def fetchone(self) -> Any:
        return None

    def __enter__(self) -> "_RecordingCursor":
        return self

    def __exit__(self, *args: Any) -> None:
        return None


class _RecordingConn:
    def __init__(self, cur: _RecordingCursor) -> None:
        self._cur = cur
        self.committed = False
        self.rolled_back = False

    def cursor(self) -> _RecordingCursor:
        return self._cur

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True


class _FakePGPool:
    def __init__(self, fail_on_substring: str | None = None) -> None:
        self.cursors: List[_RecordingCursor] = []
        self.fail_on_substring = fail_on_substring

    @contextlib.contextmanager
    def connection(self):
        cur = _RecordingCursor(fail_on_substring=self.fail_on_substring)
        self.cursors.append(cur)
        yield _RecordingConn(cur)


def test_d1_pg_writes_ensure_organization_and_do_not_swallow_errors(tmp_path: Path) -> None:
    pm = PersistenceManager(database_url="", sqlite_path=str(tmp_path / "d1.db"))
    pool = _FakePGPool()
    pm.backend = "neon_postgresql"
    pm.pg_pool = pool
    pm.pg_schema_initialized = True

    pm.upsert_space_live_state("horizon-univ", "sp-lh204", {"is_occupied": True, "anon_device_count": 5})
    pm.record_kiosk_checkin("horizon-univ", "sp-lh204", "QR_CHECK_IN", "key-1", {"ok": True})
    pm.append_occupancy_log("horizon-univ", "sp-lh204", 5, "QR_CHECK_IN")

    assert len(pool.cursors) == 3
    targets = ("public.space_live_state", "public.kiosk_checkins", "telemetry.occupancy_logs")
    for cur, target in zip(pool.cursors, targets):
        sqls = [sql for sql, _ in cur.executed]
        org_idx = next(i for i, s in enumerate(sqls) if "INSERT INTO identity.organizations" in s)
        target_idx = next(i for i, s in enumerate(sqls) if f"INSERT INTO {target}" in s)
        assert org_idx < target_idx, f"Expected identity.organizations upsert before {target}"
        assert cur.executed[org_idx][1][2] in ("SAAS", "BYOC", "ON_PREM"), "tier must satisfy the table's CHECK rule"

    # Verify PG errors are re-raised instead of silently swallowed
    for target in targets:
        pm.pg_pool = _FakePGPool(fail_on_substring=target)
        with pytest.raises(DatabaseUnavailableError):
            if target == "public.space_live_state":
                pm.upsert_space_live_state("horizon-univ", "sp-lh204", {"is_occupied": True})
            elif target == "public.kiosk_checkins":
                pm.record_kiosk_checkin("horizon-univ", "sp-lh204", "QR_CHECK_IN", "key-2", {"ok": True})
            else:
                pm.append_occupancy_log("horizon-univ", "sp-lh204", 3, "QR_CHECK_IN")
        assert pm.last_error is not None and target in pm.last_error


def test_d3_startup_pg_read_failure_raises_instead_of_demo_fallback(tmp_path: Path) -> None:
    pm = PersistenceManager(database_url="", sqlite_path=str(tmp_path / "d3.db"))
    pm.backend = "neon_postgresql"
    pm.pg_pool = _FakePGPool(fail_on_substring="SELECT payload FROM omnispace_state_store")

    with pytest.raises(DatabaseUnavailableError):
        pm.load_store(OmniSpaceStore())

    assert pm.backend == "neon_postgresql"
    assert pm.last_error and "PostgreSQL read failed" in pm.last_error


# ------------------------------------------------------------------
# D4: Background scheduler starts and stops cleanly via FastAPI lifespan
# ------------------------------------------------------------------
def test_d4_lifespan_starts_and_stops_background_scheduler(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(background_scheduler, "enabled", True)

    async def _run() -> None:
        async with lifespan(app):
            assert len(background_scheduler._tasks) == 3
            assert background_scheduler._stop_event is not None
        assert len(background_scheduler._tasks) == 0
        assert background_scheduler._stop_event is None

    asyncio.run(_run())


# ------------------------------------------------------------------
# D10: Store signing secret persists across restarts when JWT_SECRET is set
# ------------------------------------------------------------------
def test_d10_store_secret_key_deterministic_from_jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "campus-pilot-jwt-secret-99999999")
    s1 = OmniSpaceStore()
    s2 = OmniSpaceStore()
    assert s1.secret_key == s2.secret_key

    # Rotating QR token signed by s1 matches s2
    e1 = TelemetryAndGhostRoomEngine(s1, RBACEnforcer(s1))
    e2 = TelemetryAndGhostRoomEngine(s2, RBACEnforcer(s2))
    assert e1.generate_qr_token("horizon-univ", "sp-lh204")["rotating_qr_token"] == (
        e2.generate_qr_token("horizon-univ", "sp-lh204")["rotating_qr_token"]
    )


# ------------------------------------------------------------------
# K1 & K5: Kiosk token auth, backoff without infinite loop, and applied/deduplicated toast
# ------------------------------------------------------------------
def test_k1_and_k5_kiosk_js_auth_backoff_and_toast() -> None:
    kiosk_path = REPO_ROOT / "frontend" / "kiosk.js"
    js = kiosk_path.read_text(encoding="utf-8")

    # K1: setup link swapped for an HttpOnly cookie, 401/403 stop, and guarded finally
    assert '"X-Kiosk-Token": token' in js
    assert "history.replaceState" in js
    assert "localStorage.setItem(TOKEN" not in js, "page scripts must not keep the device token"
    assert "res.status === 401 || res.status === 403" in js
    assert "authBlocked = true" in js
    assert "scheduleSyncRetry()" in js
    assert "if (succeeded && (syncPending || loadQueue().length > 0))" in js

    # K5: Uses backend's applied / deduplicated keys instead of undefined processed_count
    assert "out.applied ?? out.processed_count ?? 0" in js
    assert "out.deduplicated ?? out.deduplicated_count ?? 0" in js

    # Syntax check with node if installed
    node_bin = shutil.which("node")
    if node_bin:
        proc = subprocess.run([node_bin, "--check", str(kiosk_path)], capture_output=True, text=True)
        assert proc.returncode == 0, f"node --check failed: {proc.stderr}"
