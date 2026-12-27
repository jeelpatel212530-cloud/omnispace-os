"""
Keep test data away from real data, and start every test with no accounts.

The app under test uses a temporary SQLite file, or with TEST_DATABASE_URL a new database on that
PostgreSQL server, which is removed again. The database named in TEST_DATABASE_URL is not touched.
"""

import os
import secrets
import shutil
import tempfile
import time
from pathlib import Path

import pytest

os.environ.setdefault("OMNISPACE_TESTING", "true")
if not os.environ.get("OMNISPACE_SQLITE_PATH") or os.environ.get("PYTEST_XDIST_WORKER"):  # with -n, every worker has its own
    os.environ["OMNISPACE_SQLITE_PATH"] = os.path.join(tempfile.mkdtemp(prefix="omnispace-tests-"), "test.db")

if not shutil.which("jsc") and shutil.which("node"):  # the voice script is tested in JavaScriptCore, or else in Node
    os.environ["PATH"] = f"{Path(__file__).parent / 'bin'}{os.pathsep}{os.environ['PATH']}"

SERVER = os.environ.get("TEST_DATABASE_URL", "")
APP_DATABASE = f"st_app_{secrets.token_hex(5)}"


def on_server(statement: str) -> None:
    import psycopg

    with psycopg.connect(SERVER, autocommit=True) as conn:
        conn.execute(statement)


os.environ["DATABASE_URL"] = ""  # never the developer's own
if SERVER:
    on_server(f"CREATE DATABASE {APP_DATABASE}")
    os.environ["DATABASE_URL"] = f"{SERVER.rpartition('/')[0]}/{APP_DATABASE}"


def pytest_unconfigure() -> None:
    import psycopg

    for attempt in range(10 if SERVER else 0):
        try:
            return on_server(f"DROP DATABASE IF EXISTS {APP_DATABASE} WITH (FORCE)")
        except psycopg.errors.InsufficientPrivilege:  # PostgreSQL is tidying up in it at this moment
            if attempt == 9:
                raise
            time.sleep(1)


@pytest.fixture(autouse=True)
def no_leftover_accounts():
    """A sample institution counts as real once somebody joins it, so accounts, keys and preferences must not leak between tests."""
    from backend.deps import persistence

    with persistence._db() as db:
        db.execute("DELETE FROM omnispace_users")
        db.execute("DELETE FROM omnispace_role_switch_state")
        db.execute("DELETE FROM omnispace_kiosk_tokens")
    yield
