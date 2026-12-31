"""
Storage on a real PostgreSQL with real server processes. Needs TEST_DATABASE_URL; every test makes
its own database on that server (named st_...) and removes it again.

    TEST_DATABASE_URL=postgresql://user:pw@127.0.0.1:5432/any PYTHONPATH=. pytest tests/test_storage_postgres.py -s

-s shows the measured times.
"""

import http.client
import json
import os
import secrets
import signal
import socket
import statistics
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import pytest

from backend import backup
from backend.auth import create_jwt
from backend.core import OmniSpaceStore, iso_now, utc_now
from backend.layout import PARTS, parts_that_differ
from backend.persistence import PersistenceManager
from tests.test_encryption_and_backup import OLD_CAMPUS, content, started
from tests.test_saving import old_text

SERVER = os.getenv("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not SERVER, reason="set TEST_DATABASE_URL to test against PostgreSQL")

ROOT = Path(__file__).resolve().parent.parent
HOME, OTHER = "horizon-univ", "apex-coaching"
SETTINGS = {
    "DEPLOY_MODE": "saas", "REQUIRE_AUTH": "true", "JWT_SECRET": "j" * 20 + "3hQ8" * 5, "CONNECTOR_API_KEY": "c0nn-7Hq2-9sKd-22Lm",
    "DATA_ENCRYPTION_SECRET": "d" * 20 + "5kW1" * 5, "BACKUP_KEY": "b" * 20 + "7Tz1" * 5, "RATE_LIMIT_ENABLED": "false",
    "OMNISPACE_TESTING": "", "OMNISPACE_DEV_MODE": "",
}
ADMIN = {"email": "admin@horizon.edu", "sub": "a", "name": "Admin", "tenant_id": HOME, "role": "CENTRAL_ADMIN", "provider": "test"}


@contextmanager
def on_server():
    import psycopg

    with psycopg.connect(SERVER, autocommit=True) as conn:
        yield conn


def drop_database(name: str) -> None:
    """The server may be tidying the database at that moment, and an ordinary role cannot interrupt that."""
    import psycopg

    for attempt in range(20):
        try:
            with on_server() as conn:
                conn.execute(f"DROP DATABASE {name} WITH (FORCE)")
            return
        except psycopg.errors.InsufficientPrivilege:
            if attempt == 19:
                raise
            time.sleep(1)


@pytest.fixture
def url():
    name = f"st_{secrets.token_hex(5)}"
    with on_server() as conn:
        conn.execute(f"CREATE DATABASE {name}")
    yield f"{SERVER.rpartition('/')[0]}/{name}"
    drop_database(name)


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)


def connect(url: str):
    import psycopg

    return psycopg.connect(url, autocommit=True)


class Site:
    """Real server processes on one database."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.processes: list = []

    def start(self, workers: int = 1, scheduler: bool = False, **env: str) -> int:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.main:app", "--port", str(port), "--workers", str(workers), "--log-level", "warning"],
            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, start_new_session=True,
            env={**os.environ, "DATABASE_URL": self.url, "ENABLE_EMBEDDED_SCHEDULER": str(scheduler).lower(), "PYTHONPATH": str(ROOT), **env},
        )
        self.processes.append(process)
        self.port = port
        deadline = time.time() + 90
        while time.time() < deadline:
            try:
                if self.call("GET", "/health/live", port=port)[0] == 200:
                    return port
            except OSError:
                assert process.poll() is None, "the server did not start"
                time.sleep(0.1)
        raise AssertionError("the server did not start in time")

    def stop(self) -> None:
        for process in self.processes:
            os.killpg(process.pid, signal.SIGTERM)
        for process in self.processes:
            process.wait(30)
        self.processes.clear()

    def call(self, method: str, path: str, body=None, port: int = 0, who: dict = ADMIN) -> tuple:
        """One request on a connection of its own, so the operating system picks any of the workers."""
        conn = http.client.HTTPConnection("127.0.0.1", port or self.port, timeout=60)
        try:
            return self._on(conn, method, path, body, who)
        finally:
            conn.close()

    def _on(self, conn: http.client.HTTPConnection, method: str, path: str, body=None, who: dict = ADMIN) -> tuple:
        token = create_jwt({**who, "token_type": "access"}, SETTINGS["JWT_SECRET"])
        conn.request(method, path, None if body is None else json.dumps(body), {"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
        res = conn.getresponse()
        raw = res.read()
        return res.status, json.loads(raw) if raw else None

    def state_and_worker(self) -> tuple:
        """What one worker shows, and which one it was: a connection stays with the worker that took it."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            (status, state), socket_then = self._on(conn, "GET", f"/api/v1/state?tenant_id={HOME}"), conn.sock
            assert status == 200, state
            ready = self._on(conn, "GET", "/health/ready")[1]
            assert conn.sock is socket_then is not None, "the server closed the connection, so this could be another worker"
            return state, ready["scheduler"]["worker_id"]
        finally:
            conn.close()

    def ok(self, *args, **kwargs):
        status, answer = self.call(*args, **kwargs)
        assert status == 200, answer
        return answer

    def state(self, **kwargs) -> dict:
        return self.ok("GET", f"/api/v1/state?tenant_id={HOME}", **kwargs)


@pytest.fixture
def site(url):
    db = PersistenceManager(database_url=url)
    db.upsert_user({**ADMIN, "last_login_at": iso_now()})
    site = Site(url)
    yield site
    site.stop()
    db.database.pool.close()


def at_once(count: int, call) -> list:
    with ThreadPoolExecutor(count) as pool:
        return list(pool.map(call, range(count)))


def ticket(n: int, description: str = "Fault") -> tuple:
    return "POST", "/api/v1/work-orders", {"tenant_id": HOME, "role": "CENTRAL_ADMIN", "space_id": "sp-lh204", "description": f"{description} {n}"}


# ------------------------------------------------------------------
# Several workers, one truth
# ------------------------------------------------------------------
def test_40_new_tickets_are_seen_by_every_worker_and_after_a_restart(site) -> None:
    site.start(workers=4)
    site.start(scheduler=True)
    site.port = site.start(workers=4)  # a second machine, also with four workers
    ids = {t["ticket_id"] for t in at_once(40, lambda n: site.ok(*ticket(n)))}
    assert len(ids) == 40

    def seen(_n: int) -> str:
        """The worker that answered, after it showed all of them."""
        state, worker = site.state_and_worker()
        assert ids <= {w["ticket_id"] for w in state["work_orders"]}, f"{worker} does not show every ticket"
        return worker

    # The operating system may give one worker everything for a while, so more is asked until a second one has answered too.
    workers, until = set(at_once(40, seen)), time.time() + 60
    while len(workers) < 2 and time.time() < until:
        workers |= set(at_once(40, seen))
    assert len(workers) > 1, "all reads were answered by one worker, so this proved nothing"

    site.stop()
    site.start(workers=4)
    at_once(10, seen)


def test_30_edits_at_once_none_is_lost(site) -> None:
    site.start(workers=4)
    path = f"/api/v1/org-workspace/{HOME}"
    base = {"tenant_id": HOME, "role": "CENTRAL_ADMIN"}

    def edit(n: int) -> str:
        if n % 2:  # all of these change one and the same record
            site.ok("POST", f"{path}/tasks", {**base, "title": f"Task {n}"})
            return ""
        return site.ok("POST", f"/api/v1/gatepasses/{HOME}", {**base, "visitor_label": f"Visitor {n}"})["pass_id"]

    made = at_once(60, edit)
    tasks = {t["title"] for t in site.ok("GET", f"{path}?tenant_id={HOME}&role=CENTRAL_ADMIN")["tasks"]}
    assert {f"Task {n}" for n in range(1, 60, 2)} <= tasks
    passes = {p["pass_id"] for p in site.ok("GET", f"/api/v1/gatepasses/{HOME}")["gatepasses"]}
    assert set(made) - {""} <= passes and len(set(made)) == 31


def test_a_right_given_on_at_the_moment_it_is_withdrawn_and_a_head_who_is_removed(site) -> None:
    """Two machines with four workers each. Whoever comes first: afterwards nobody has more than the person in charge of them."""
    machines = [site.start(workers=4), site.start(workers=4)]
    org, base = f"/api/v1/governance/org/{HOME}", {"tenant_id": HOME}
    db = PersistenceManager(database_url=site.url)

    def person(email: str, role: str, by: dict = ADMIN) -> dict:
        added = site.ok("POST", f"{org}/members", {**base, "display_name": email.split("@")[0], "email": email, "member_role": role}, who=by)
        who = {"email": email, "sub": email, "name": email, "tenant_id": HOME, "role": role, "provider": "test"}
        db.upsert_user({**who, "last_login_at": iso_now()})
        return {**who, "member_id": added["member_id"]}

    def allow(who: dict, *rights: str, port: int = 0) -> int:
        return site.call("PUT", f"{org}/members/{who['member_id']}/custom-roles", {**base, "custom_role_ids": [], "individual_permissions": dict.fromkeys(rights, "ALLOW")}, port)[0]

    orders = set()
    for n in range(12):
        head = person(f"head{n}@horizon.edu", "INSTRUCTOR")
        assert allow(head, "make_roles", "manage_people", "manage_repairs") == 200
        helper = person(f"helper{n}@horizon.edu", "STANDARD_USER", head)
        role = site.ok("POST", f"{org}/custom-roles", {**base, "name": f"Helper {n}", "permissions": {"book_rooms": "ALLOW"}}, who=head)["role_id"]
        removed = n % 2
        calls = [
            (lambda: site.call("DELETE", f"{org}/members/{head['member_id']}?tenant_id={HOME}", port=machines[0])[0]) if removed else (lambda: allow(head, "make_roles", port=machines[0])),
            lambda: site.call("PATCH", f"{org}/custom-roles/{role}", {**base, "permissions": {"manage_repairs": "ALLOW"}}, machines[1], head)[0],
            lambda: site.call("PUT", f"{org}/members/{helper['member_id']}/custom-roles", {**base, "custom_role_ids": [role]}, machines[1], head)[0],
            lambda: site.call("POST", f"{org}/custom-roles", {**base, "name": f"Late {n}", "permissions": {"manage_repairs": "ALLOW"}}, machines[0], head)[0],
        ]
        with ThreadPoolExecutor(4) as pool:
            answers = [f.result() for f in [pool.submit(c) for c in (calls if n % 3 else calls[1:] + calls[:1])]]
        answers = answers if n % 3 else answers[3:] + answers[:3]
        assert answers[0] == 200 and set(answers[1:]) <= {200, 401, 403}, answers
        orders.add(tuple(answers[1:]))
        seen = site.ok("GET", f"{org}/custom-roles?tenant_id={HOME}")
        here = {m["email"] for m in seen["members"]}
        for r in seen["roles"]:
            assert not r["in_charge"] or r["in_charge"] in here, r
        status = site.call(*ticket(n), who=helper)[0]
        if removed:  # the role went to the admin with what still counted at that moment, and only then may it count
            given = next(r for r in seen["roles"] if r["role_id"] == role)
            assert (status == 200) == (given["permissions"]["manage_repairs"] == "ALLOW" and given["in_charge"] is None and answers[2] == 200), (answers, given)
        else:
            assert status == 403, answers  # the head has lost it, so it counts for nobody below, whoever was first
    print(f"\n{len(orders)} different orders: {sorted(orders)}")
    db.database.pool.close()


def test_the_scheduler_process_and_the_web_workers_see_each_others_changes(site) -> None:
    site.start(workers=2)
    late = site.ok("POST", f"/api/v1/sla/{HOME}/work-orders", {
        "tenant_id": HOME, "role": "CENTRAL_ADMIN", "space_id": "sp-lh204", "description": "AC", "backdate_minutes": 6000})
    web = site.port
    site.start(scheduler=True, SCHEDULER_SLA_INTERVAL_SECONDS="5")
    deadline = time.time() + 30
    level = 0
    while not level and time.time() < deadline:
        time.sleep(0.5)
        level = next(w for w in site.state(port=web)["work_orders"] if w["ticket_id"] == late["ticket_id"])["escalation_level"]
    assert level == 1
    ready = site.ok("GET", "/health/ready", port=web)
    assert ready["scheduler"]["enabled"] is False
    assert ready["scheduler"]["jobs"]["sla_watchdog"]["last_status"] == "ok"  # the last run, on whichever process


def test_a_live_screen_on_one_worker_hears_of_a_change_on_another(site) -> None:
    worker_a, worker_b = site.start(), site.start()
    conn = http.client.HTTPConnection("127.0.0.1", worker_a, timeout=15)
    token = create_jwt({**ADMIN, "token_type": "access"}, SETTINGS["JWT_SECRET"])
    conn.request("GET", f"/api/v1/stream/{HOME}", headers={"Authorization": f"Bearer {token}"})
    stream = conn.getresponse()
    connected, heard = threading.Event(), threading.Event()

    def listen() -> None:
        for line in stream:
            if b"STREAM_CONNECTED" in line:
                connected.set()
            if b"WORK_ORDER_CREATED" in line:
                heard.set()
                return

    threading.Thread(target=listen, daemon=True).start()
    assert connected.wait(10)
    began = time.time()
    site.ok(*ticket(1), port=worker_b)
    in_time = heard.wait(10)
    conn.sock.close() if conn.sock else stream.close()
    assert in_time
    print(f"\nlive update on another worker: after {time.time() - began:.2f} s")


def test_many_institutions_changing_at_once_do_not_block_each_other(url) -> None:
    """More at once than there are connections: changes and reads must still get theirs."""
    db = PersistenceManager(database_url=url, pool_min_size=1, pool_max_size=4, pool_timeout=5)
    store = OmniSpaceStore()
    db.save_store(store)

    def work(n: int) -> None:
        if n % 3 == 0:
            db.refresh(store)
            db.get_user("nobody@example.com")
            return
        with db.change(store, f"institution-{n % 20}"):
            store.campuses[f"camp-{n}"] = {"campus_id": f"camp-{n}", "tenant_id": f"institution-{n % 20}"}
            time.sleep(0.01)

    at_once(120, work)
    after = OmniSpaceStore()
    db.load_store(after)
    assert sum(key.startswith("camp-") and key[5:].isdigit() for key in after.campuses) == 80


# ------------------------------------------------------------------
# Campus size
# ------------------------------------------------------------------
def campus() -> str:
    """1,500 rooms, 20,000 classes and 180,000 sensor readings in the format before rows."""
    old = json.loads(old_text())
    room, live, now = old["spaces"]["sp-sh201"], old["space_live_state"]["sp-sh201"], utc_now().replace(minute=0, second=0, microsecond=0)
    for n in range(1500):
        key = f"sp-c{n:04d}"
        old["spaces"][key] = {**room, "space_id": key, "code": f"C-{n:04d}"}
        old["space_live_state"][key] = {**live, "space_id": key}
    for n in range(20_000):
        start = now + timedelta(days=n % 14 + 1, hours=n // 14 % 9)
        old["schedules"][f"ev-c{n}"] = {
            "event_id": f"ev-c{n}", "tenant_id": HOME, "space_id": f"sp-c{n % 1500:04d}", "course_or_dept_code": f"CS-{n % 400}",
            "cohort_id": f"B{n % 80}", "start_time": start.isoformat(), "end_time": (start + timedelta(minutes=50)).isoformat(),
            "priority_weight": 50, "buffer_mins": 10, "status": "ACTIVE", "attendee_count": 50,
        }
    reading = old["occupancy_logs"][0]
    old["occupancy_logs"] += [{**reading, "space_id": f"sp-c{n % 1500:04d}", "anon_device_count": n % 60} for n in range(180_000)]
    return json.dumps(old)


def test_campus_size_a_check_in_writes_a_handful_of_rows(url, site) -> None:
    with connect(url) as conn:
        conn.execute("INSERT INTO omnispace_state_store (state_key, payload) VALUES ('primary_snapshot', %s)", (campus(),))
    began = time.time()
    site.start()
    print(f"\nfirst start, moving a campus into rows: {time.time() - began:.1f} s")
    check_in = {"tenant_id": HOME, "role": "CENTRAL_ADMIN", "action": "CHECK_IN"}

    def timed(count: int, call) -> list:
        call(0)
        took = []
        for n in range(1, count + 1):
            began = time.perf_counter()
            call(n)
            took.append((time.perf_counter() - began) * 1000)
        return took

    with connect(url) as conn:
        def written() -> tuple:
            conn.execute("SELECT set_config('app.current_tenant_id', %s, false)", (HOME,))
            seq = conn.execute("SELECT seq FROM omnispace_versions WHERE tenant_id = %s", (HOME,)).fetchone()[0]
            rows, size = conn.execute(
                "SELECT count(*), sum(length(body::text)) FROM (SELECT body FROM omnispace_records WHERE seq = %s "
                "UNION ALL SELECT body FROM omnispace_logs WHERE seq = %s) saved", (seq, seq)
            ).fetchone()
            return rows, size

        times = timed(20, lambda n: site.ok("POST", "/api/v1/telemetry/qr-action", {**check_in, "space_id": f"sp-c{n:04d}"}))
        rows, size = written()
    reads = timed(50, lambda _n: site.ok("GET", f"/api/v1/sla/{HOME}/policy"))
    print(f"check-in: median {statistics.median(times):.0f} ms, slowest {max(times):.0f} ms, {rows} rows, {size} bytes")
    print(f"small read, start to finish: median {statistics.median(reads):.1f} ms, slowest {max(reads):.1f} ms")
    assert rows <= 5
    assert statistics.median(times) < 150
    # The whole read, sign-in check included, so what storage adds to it is less still.
    assert statistics.median(reads) < 10


# ------------------------------------------------------------------
# Walls between institutions
# ------------------------------------------------------------------
def test_hand_written_sql_cannot_cross_institutions(url) -> None:
    import psycopg

    db = PersistenceManager(database_url=url)
    db.save_store(OmniSpaceStore())
    db.upsert_user({**ADMIN, "last_login_at": iso_now()})
    db.upsert_user({**ADMIN, "email": "admin@apex.in", "tenant_id": OTHER, "last_login_at": iso_now()})
    assert db.rls_role_audit["safe"] and db.problems() == []
    with connect(url) as conn:
        conn.execute("INSERT INTO omnispace_state_store (state_key, payload) VALUES ('primary_snapshot', '{}')")
        for table in ("omnispace_records", "omnispace_logs", "omnispace_occupancy_hours"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0, "nothing is visible before an institution is named"
        conn.execute("SELECT set_config('app.current_tenant_id', %s, false)", (OTHER,))
        for table in ("omnispace_records", "omnispace_logs", "omnispace_users"):
            assert conn.execute(f"SELECT DISTINCT tenant_id FROM {table}").fetchall() in ([(OTHER,)], [])
            assert conn.execute(f"SELECT count(*) FROM {table} WHERE tenant_id = %s", (HOME,)).fetchone()[0] == 0
            assert conn.execute(f"UPDATE {table} SET tenant_id = tenant_id WHERE tenant_id = %s", (HOME,)).rowcount == 0
            assert conn.execute(f"DELETE FROM {table} WHERE tenant_id = %s", (HOME,)).rowcount == 0
        assert conn.execute("SELECT count(*) FROM omnispace_state_store").fetchone()[0] == 0
        for sql in (
            "INSERT INTO omnispace_records (tenant_id, collection, record_id, body, seq) VALUES (%s, 'spaces', 'x', '{}', 1)",
            "INSERT INTO omnispace_logs (tenant_id, collection, body, seq) VALUES (%s, 'event_feed', '{}', 1)",
            "UPDATE omnispace_records SET tenant_id = %s",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql, (HOME,))
    after = OmniSpaceStore()
    db.load_store(after)
    assert after.spaces["sp-lh204"]["tenant_id"] == HOME


# ------------------------------------------------------------------
# Old data
# ------------------------------------------------------------------
def test_two_workers_starting_together_move_the_old_text_once(url) -> None:
    text = old_text()
    PersistenceManager(database_url=url).database.pool.close()
    with connect(url) as conn:
        conn.execute("INSERT INTO omnispace_state_store (state_key, payload) VALUES ('primary_snapshot', %s)", (text,))
        before = conn.execute("SELECT payload::text, updated_at FROM omnispace_state_store").fetchone()

    def start(_n: int) -> OmniSpaceStore:
        store = OmniSpaceStore()
        PersistenceManager(database_url=url).load_store(store)
        return store

    old = json.loads(text)
    for store in [*at_once(4, start), start(0)]:
        assert parts_that_differ({**{name: old.get(name, PARTS[name].empty()) for name in store.shared_data}, "occupancy_logs": []}, store.shared_data) == []
    with connect(url) as conn:
        assert conn.execute("SELECT max(seq) FROM omnispace_versions").fetchone()[0] == 1  # written exactly once
        assert conn.execute("SELECT payload::text, updated_at FROM omnispace_state_store").fetchone() == before


# ------------------------------------------------------------------
# When saving fails
# ------------------------------------------------------------------
def test_a_change_that_cannot_be_saved_is_an_error_and_never_appears(url, site) -> None:
    db = PersistenceManager(database_url=url)
    db.upsert_user({**ADMIN, "email": "meera@horizon.edu", "role": "INSTRUCTOR", "last_login_at": iso_now()})
    site.start(workers=4)
    member = site.ok("POST", f"/api/v1/governance/org/{HOME}/members", {
        "tenant_id": HOME, "role": "CENTRAL_ADMIN", "display_name": "Meera", "email": "meera@horizon.edu", "member_role": "INSTRUCTOR"})
    member_id = member.get("member_id") or member["member"]["member_id"]
    with connect(url) as conn:
        conn.execute("""
            CREATE FUNCTION refuse() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'disk full'; END $$;
            CREATE TRIGGER refuse BEFORE INSERT OR UPDATE ON omnispace_records FOR EACH ROW
            WHEN (NEW.collection IN ('work_orders', 'governance_state')) EXECUTE FUNCTION refuse();
        """)
        status, answer = site.call(*ticket(1, "Never saved"))
        assert status == 503 and answer["detail"].startswith("Your change could not be saved.")
        status, _ = site.call("PATCH", f"/api/v1/governance/org/{HOME}/members/{member_id}", {
            "tenant_id": HOME, "role": "CENTRAL_ADMIN", "member_role": "CENTRAL_ADMIN"})
        assert status == 503
        conn.execute("DROP TRIGGER refuse ON omnispace_records")
    assert db.get_user("meera@horizon.edu")["role"] == "INSTRUCTOR"  # the account was not changed either
    site.ok(*ticket(2, "Saved"))
    for state in at_once(20, lambda _n: site.state()):
        described = " ".join(w["description"] for w in state["work_orders"])
        assert "Saved 2" in described and "Never saved" not in described


def test_the_first_request_after_the_database_slept_works(url, monkeypatch) -> None:
    db = PersistenceManager(database_url=url)
    db.save_store(OmniSpaceStore())
    with on_server() as conn:
        conn.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s", (url.rpartition("/")[2],))
    monkeypatch.setattr("backend.database.IDLE_SECONDS", 0)
    store = OmniSpaceStore()
    assert db.load_store(store)
    with db.change(store, HOME):
        store.spaces["sp-lh204"]["name"] = "Awake"


# ------------------------------------------------------------------
# Backup
# ------------------------------------------------------------------
def test_back_up_wipe_and_restore_while_workers_run(url, site, tmp_path) -> None:
    db = PersistenceManager(database_url=url)
    with connect(url) as conn:
        conn.execute("INSERT INTO omnispace_state_store (state_key, payload) VALUES ('primary_snapshot', %s)", (old_text(),))
    site.start(workers=2)
    site.ok(*ticket(1, "Before the backup"))
    before, home, campus_before = content(db), content(db, HOME), content(db, OLD_CAMPUS)
    file = backup.write_file(backup.make(db), tmp_path)

    def restore(*args: str) -> None:
        done = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "restore.py"), str(file), *args], capture_output=True, text=True,
            env={**os.environ, "DATABASE_URL": url}, check=False,
        )
        assert done.returncode == 0, done.stderr

    with connect(url) as conn:  # everything is lost
        for tenant in (HOME, OTHER, OLD_CAMPUS, "*"):
            conn.execute("SELECT set_config('app.current_tenant_id', %s, false)", (tenant,))
            conn.execute("DELETE FROM omnispace_records")
            conn.execute("DELETE FROM omnispace_logs")
            conn.execute("DELETE FROM omnispace_occupancy_hours")
    assert before["tables"]["omnispace_occupancy_hours"] and home["tables"]["omnispace_occupancy_hours"]
    restore("--replace")
    assert content(db) == before
    assert "Before the backup 1" in [w["description"] for w in site.state()["work_orders"]]

    site.ok(*ticket(2, "After the backup"))
    changed = content(db, HOME)
    assert changed != home
    restore("--replace", "--institution", OLD_CAMPUS)
    assert (content(db, HOME), content(db, OLD_CAMPUS)) == (changed, campus_before)
    site.stop()
    _, vault, workspace, _ = started(db)
    assert vault.problems() == [] and workspace.get_workspace_bundle("CENTRAL_ADMIN", OLD_CAMPUS, OLD_CAMPUS)["tasks"]
