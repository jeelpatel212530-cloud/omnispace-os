"""
PostgreSQL and SQLite behind one small interface, so every statement is written once.

SQL uses `?` for values and only what both databases understand. The tables are described in
db/schema.sql and nowhere else.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, Sequence

import psycopg
from psycopg_pool import ConnectionPool, PoolTimeout

SCHEMA = Path(__file__).resolve().parent.parent / "db" / "schema.sql"
POSTGRES_ONLY = "-- PostgreSQL only from here --"
LOCK_WAIT_SECONDS = 20
IDLE_SECONDS = 60


class DatabaseUnavailableError(RuntimeError):
    """The configured database could not serve a request."""


@contextmanager
def plain_errors() -> Iterator[None]:
    """Turn a driver's error into one sentence for the person waiting."""
    try:
        yield
    except (psycopg.Error, sqlite3.Error) as exc:
        if isinstance(exc, psycopg.errors.LockNotAvailable) or "database is locked" in str(exc):
            raise DatabaseUnavailableError("Other changes are still being saved. Please try again in a moment.") from exc
        raise DatabaseUnavailableError("The database is unavailable. Please try again.") from exc
    except PoolTimeout as exc:
        raise DatabaseUnavailableError("The database is busy or cannot be reached. Please try again.") from exc


class Session:
    """One open transaction."""

    def __init__(self, raw: Any, is_postgres: bool) -> None:
        self.raw = raw
        self.is_postgres = is_postgres

    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.is_postgres else sql

    def execute(self, sql: str, params: Sequence[Any] = ()) -> Any:
        return self.raw.execute(self._sql(sql), params)

    def many(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        self.raw.cursor().executemany(self._sql(sql), rows)

    def loads(self, value: Any) -> Any:
        """The content of a JSON column. PostgreSQL's driver has already read it."""
        return value if self.is_postgres or value is None else json.loads(value)

    def name_institution(self, tenant_id: str) -> None:
        """From here on, row-level security shows and accepts only this institution's rows. "" names nobody."""
        if self.is_postgres:
            self.execute("SELECT set_config('app.current_tenant_id', ?, true)", (tenant_id,))

    def lock(self, name: str) -> None:
        """Wait until nobody else holds this name, and hold it until the transaction ends."""
        if self.is_postgres:  # in SQLite a change already has the whole file to itself
            self.execute(
                "SELECT set_config('lock_timeout', ?, true), pg_advisory_xact_lock(hashtextextended(?, 0))",
                (f"{LOCK_WAIT_SECONDS}s", f"omnispace:{name}"),
            )


class Postgres:
    name = "neon_postgresql"

    def __init__(self, url: str, min_size: int, max_size: int, timeout: float) -> None:
        self.last_used = time.monotonic()
        self.pool = ConnectionPool(url, min_size=min_size, max_size=max_size, timeout=timeout, open=False)
        with plain_errors():
            try:
                self.pool.open(wait=True, timeout=timeout)
            except PoolTimeout:
                self.pool.close()
                raise

    def open(self, change: bool = False) -> Session:
        if time.monotonic() - self.last_used > IDLE_SECONDS:
            self.pool.check()  # a cloud database that fell asleep has dropped the open connections
        self.last_used = time.monotonic()
        return Session(self.pool.getconn(), True)

    def close(self, session: Session, commit: bool) -> None:
        try:
            if commit:
                session.raw.commit()
            else:
                session.raw.rollback()
        finally:
            self.pool.putconn(session.raw)

    def create_tables(self) -> None:
        """Run db/schema.sql, unless this exact version of it was run before. The version is kept as a comment."""
        sql = SCHEMA.read_text(encoding="utf-8")
        version = hashlib.sha256(sql.encode()).hexdigest()
        with transaction(self) as session:
            session.lock("schema")  # workers start together: one creates the tables while the others wait
            done = session.execute("SELECT obj_description(to_regclass('omnispace_versions'))").fetchone()[0]
            if done != version:
                session.raw.execute(sql)
                session.raw.execute(f"COMMENT ON TABLE omnispace_versions IS '{version}'")

    def forget_deleted(self) -> None:
        """PostgreSQL frees the space of old rows by itself, and uses it again. Emptying it at once would lock every table."""

    def role_check(self) -> Dict[str, Any]:
        with transaction(self) as session:
            role, is_super, bypasses = session.execute(
                "SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
            ).fetchone()
        return {"role": role, "rolsuper": is_super, "rolbypassrls": bypasses, "safe": not (is_super or bypasses)}


class SQLite:
    """One file, for local use and tests. A change locks the whole file; reads go on meanwhile."""

    name = "sqlite"

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def open(self, change: bool = False) -> Session:
        raw = sqlite3.connect(str(self.path), timeout=LOCK_WAIT_SECONDS, isolation_level=None, check_same_thread=False)
        raw.execute("PRAGMA synchronous=NORMAL")
        raw.execute("BEGIN IMMEDIATE" if change else "BEGIN")
        return Session(raw, False)

    def close(self, session: Session, commit: bool) -> None:
        try:
            if session.raw.in_transaction:
                session.raw.execute("COMMIT" if commit else "ROLLBACK")
        finally:
            session.raw.close()

    def create_tables(self) -> None:
        sql = SCHEMA.read_text(encoding="utf-8").split(POSTGRES_ONLY)[0]
        for ours, theirs in (
            ("BIGSERIAL PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT"), ("CREATE UNLOGGED TABLE", "CREATE TABLE"), ("JSONB", "TEXT"), ("TIMESTAMPTZ", "TEXT"),
        ):
            sql = sql.replace(ours, theirs)
        raw = sqlite3.connect(str(self.path), timeout=LOCK_WAIT_SECONDS)
        try:
            raw.execute("PRAGMA journal_mode=WAL")
            raw.executescript(sql)
            known = {row[1] for row in raw.execute("PRAGMA table_info(omnispace_users)")}
            for column, kind in (("show_role_publicly", "BOOLEAN NOT NULL DEFAULT TRUE"), ("account_id", "TEXT NOT NULL DEFAULT ''")):
                if column not in known:
                    raw.execute(f"ALTER TABLE omnispace_users ADD COLUMN {column} {kind}")
        finally:
            raw.close()

    def forget_deleted(self) -> None:
        """What was overwritten or deleted stays in the free parts of the file until they are used again. This leaves them out."""
        raw = sqlite3.connect(str(self.path), timeout=LOCK_WAIT_SECONDS, isolation_level=None)
        try:
            with contextlib.suppress(sqlite3.OperationalError):  # somebody is reading: it is only tidier, not needed
                raw.execute("VACUUM")
                raw.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            raw.close()

    def role_check(self) -> Dict[str, Any]:
        return {"rolsuper": False, "rolbypassrls": False, "safe": True, "note": "Row-level security needs PostgreSQL."}


@contextmanager
def transaction(database: Any, change: bool = False) -> Iterator[Session]:
    """Everything inside is saved together, or not at all."""
    with plain_errors():
        session = database.open(change)
        try:
            yield session
        except BaseException:
            database.close(session, commit=False)
            raise
        database.close(session, commit=True)
