"""Keep test data away from the developer's own database, and start every test with no accounts."""

import os
import tempfile

import pytest

os.environ.setdefault("OMNISPACE_TESTING", "true")
if not os.environ.get("OMNISPACE_SQLITE_PATH"):
    os.environ["OMNISPACE_SQLITE_PATH"] = os.path.join(tempfile.mkdtemp(prefix="omnispace-tests-"), "test.db")


@pytest.fixture(autouse=True)
def no_leftover_accounts():
    """A sample institution counts as real once somebody joins it, so accounts must not leak between tests."""
    from backend.deps import persistence

    conn = persistence._sqlite_connect()
    try:
        conn.execute("DELETE FROM omnispace_users;")
        conn.commit()
    finally:
        conn.close()
    yield
