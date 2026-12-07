"""
OmniSpace Double-Safety Persistence Layer (Neon PostgreSQL + Local SQLite Fallback).

- If DATABASE_URL is configured (e.g. free Neon PostgreSQL on Render), persists
  full multi-tenant state snapshots and audit history directly to PostgreSQL
  using psycopg3, surviving Render free-tier restarts and cold starts.
- If DATABASE_URL is unset or unreachable, seamlessly falls back to local SQLite
  (data/omnispace_local.db) with zero external dependencies.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional

try:
    import psycopg  # type: ignore
except ImportError:
    psycopg = None


STATE_KEYS = [
    "organizations",
    "campuses",
    "buildings",
    "floors",
    "zones",
    "spaces",
    "space_live_state",
    "occupancy_logs",
    "schedules",
    "override_events",
    "building_transit_matrix",
    "assets",
    "work_orders",
    "predictive_alerts",
    "guest_tokens",
    "overflow_pool",
    "audit_verifications",
    "event_feed",
    "copilot_audit",
    "triage_audit",
]


class PersistenceManager:
    """Handles durable storage to Neon PostgreSQL (primary) or SQLite (fallback)."""

    def __init__(self, database_url: Optional[str] = None, sqlite_path: Optional[str] = None) -> None:
        self.database_url = (database_url if database_url is not None else os.getenv("DATABASE_URL", "")).strip()
        default_sqlite = Path(__file__).resolve().parent.parent / "data" / "omnispace_local.db"
        env_sqlite = os.getenv("OMNISPACE_SQLITE_PATH", "").strip()
        resolved_sqlite = sqlite_path or (env_sqlite if env_sqlite else None)
        self.sqlite_path = Path(resolved_sqlite) if resolved_sqlite else default_sqlite
        self.backend = "sqlite"
        self.last_error: Optional[str] = None
        self.pg_schema_initialized = False
        self._init_backend()

    def _init_backend(self) -> None:
        if self.database_url and psycopg is not None:
            try:
                with psycopg.connect(self.database_url, autocommit=True) as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS omnispace_state_store (
                                state_key TEXT PRIMARY KEY,
                                payload JSONB NOT NULL,
                                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                            );
                            """
                        )
                        if os.getenv("AUTO_INIT_SQL", "false").lower() == "true":
                            self._apply_relational_schema(cur)
                self.backend = "neon_postgresql"
                self.last_error = None
                return
            except Exception as exc:
                self.last_error = f"PostgreSQL unavailable ({exc}); using SQLite fallback."

        # Local SQLite fallback (always available in Python stdlib)
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(str(self.sqlite_path)) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS omnispace_state_store (
                    state_key TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            conn.commit()
        self.backend = "sqlite"

    def _apply_relational_schema(self, cur: Any) -> None:
        """Optionally applies db/omnispace_neon_schema.sql (Neon-compatible PostgreSQL RLS DDL)."""
        schema_file = Path(__file__).resolve().parent.parent / "db" / "omnispace_neon_schema.sql"
        if schema_file.exists():
            cur.execute(schema_file.read_text(encoding="utf-8"))
            self.pg_schema_initialized = True

    def status(self) -> Dict[str, Any]:
        return {
            "backend": self.backend,
            "neon_configured": bool(self.database_url),
            "psycopg_installed": psycopg is not None,
            "sqlite_path": str(self.sqlite_path) if self.backend == "sqlite" else None,
            "pg_schema_initialized": self.pg_schema_initialized,
            "last_error": self.last_error,
        }

    def save_store(self, store: Any) -> None:
        snapshot = {k: getattr(store, k) for k in STATE_KEYS}
        serialized = json.dumps(snapshot)

        if self.backend == "neon_postgresql" and psycopg is not None:
            try:
                with psycopg.connect(self.database_url, autocommit=True) as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO omnispace_state_store (state_key, payload, updated_at)
                            VALUES ('primary_snapshot', %s::jsonb, NOW())
                            ON CONFLICT (state_key)
                            DO UPDATE SET payload = EXCLUDED.payload, updated_at = NOW();
                            """,
                            (serialized,),
                        )
                return
            except Exception as exc:
                self.last_error = f"Neon write failed ({exc}); fell back to SQLite."
                self.backend = "sqlite"
                self._init_backend()

        with sqlite3.connect(str(self.sqlite_path)) as conn:
            conn.execute(
                """
                INSERT INTO omnispace_state_store (state_key, payload, updated_at)
                VALUES ('primary_snapshot', ?, CURRENT_TIMESTAMP)
                ON CONFLICT(state_key)
                DO UPDATE SET payload = excluded.payload, updated_at = CURRENT_TIMESTAMP;
                """,
                (serialized,),
            )
            conn.commit()

    def load_store(self, store: Any) -> bool:
        raw: Optional[Any] = None

        if self.backend == "neon_postgresql" and psycopg is not None:
            try:
                with psycopg.connect(self.database_url, autocommit=True) as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT payload FROM omnispace_state_store WHERE state_key = 'primary_snapshot';"
                        )
                        row = cur.fetchone()
                        if row:
                            raw = row[0]
            except Exception as exc:
                self.last_error = f"Neon read failed ({exc}); falling back to SQLite."
                self.backend = "sqlite"
                self._init_backend()

        if raw is None and self.backend == "sqlite":
            with sqlite3.connect(str(self.sqlite_path)) as conn:
                cur = conn.execute(
                    "SELECT payload FROM omnispace_state_store WHERE state_key = 'primary_snapshot';"
                )
                row = cur.fetchone()
                if row:
                    raw = row[0]

        if raw is None:
            return False

        data = json.loads(raw) if isinstance(raw, str) else raw
        for k in STATE_KEYS:
            if k in data:
                setattr(store, k, data[k])
        return True

    def reset_store(self, store: Any) -> None:
        store.__init__()
        self.save_store(store)
