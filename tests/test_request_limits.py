"""One limit per person for all workers together."""

from __future__ import annotations

import pytest

from backend.persistence import PersistenceManager
from backend.stage6_hardening import SlidingWindowRateLimiter
from tests.test_storage_postgres import HOME, SERVER, at_once, settings, site, url  # noqa: F401 - fixtures

NOW = 1_800_000_000.0


@pytest.fixture
def db(tmp_path):
    return PersistenceManager(database_url="", sqlite_path=str(tmp_path / "store.db"))


def workers(count: int, limit: int = 10) -> list:
    return [SlidingWindowRateLimiter(enabled=True, default_rpm=limit, auth_rpm=limit, write_rpm=limit) for _ in range(count)]


def ask(worker, who: str = "user:a@example.com", at: float = NOW) -> dict:
    return worker.check(who, "/api/v1/state", "GET", now=at)


def test_what_one_worker_let_through_counts_at_the_others(db) -> None:
    a, b, c = workers(3)
    assert [ask(a)["allowed"] for _ in range(6)] == [True] * 6
    a.share(db, "s", now=NOW + 1)
    assert ask(b, at=NOW + 1)["allowed"]  # it has not heard yet
    b.share(db, "s", now=NOW + 1)
    assert ask(b, at=NOW + 2)["remaining"] == 2
    assert [ask(b, at=NOW + 2)["allowed"] for _ in range(4)] == [True, True, False, False]
    assert 1 <= ask(b, at=NOW + 2)["reset_in"] <= 60
    ask(c, "user:other@example.com", NOW + 2)
    c.share(db, "s", now=NOW + 2)
    assert ask(c, "user:other@example.com", NOW + 2)["remaining"] == 8, "someone else has a limit of their own"


def test_a_minute_later_it_is_forgotten_everywhere(db) -> None:
    a, b = workers(2)
    for _ in range(10):
        ask(a)
    a.share(db, "s", now=NOW)
    ask(b)
    b.share(db, "s", now=NOW)
    assert not ask(b, at=NOW + 1)["allowed"]
    assert ask(b, at=NOW + 75)["allowed"]
    for worker in (a, b):
        worker.share(db, "s", now=NOW + 200)
        assert (worker._mine, worker._others) == ({}, {}), "or memory grows with everyone who ever came by"
    a.share(db, "s", now=NOW + 200)
    with db._db() as session:
        assert session.execute("SELECT COUNT(*) FROM omnispace_request_counts").fetchone()[0] == 0


def test_the_table_names_nobody(db) -> None:
    [worker] = workers(1)
    ask(worker)
    worker.share(db, "s", now=NOW)
    with db._db() as session:
        [(who,)] = session.execute("SELECT who FROM omnispace_request_counts").fetchall()
    assert "a@example.com" not in who and len(who) == 32


@pytest.mark.skipif(not SERVER, reason="set TEST_DATABASE_URL to test against PostgreSQL")
def test_four_real_workers_keep_one_limit(site) -> None:  # noqa: F811
    import time

    site.start(workers=4, RATE_LIMIT_ENABLED="true", RATE_LIMIT_DEFAULT_RPM="40")
    path = f"/api/v1/sla/{HOME}/policy"
    let_through = 0
    for _ in range(12):  # six seconds, 240 requests
        let_through += at_once(20, lambda _n: site.call("GET", path)[0]).count(200)
        time.sleep(0.5)
    print(f"\nlimit 40, four workers, 240 requests in 6 s: {let_through} let through")
    assert 40 <= let_through <= 100  # without sharing it is 160
