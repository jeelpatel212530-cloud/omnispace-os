"""
OmniSpace Hardened Persistence Layer (Steps 1, 2 & 3).

- Replaces per-mutation PostgreSQL connections with psycopg_pool.ConnectionPool
  (explicit min_size, max_size, and acquire timeout), with a thread-safe pooled fallback.
- Enforces PostgreSQL Row-Level Security (RLS) at the transaction layer via
  `SET LOCAL app.current_tenant_id` (`set_config(..., true)`) and verifies the DB role
  does not hold SUPERUSER or BYPASSRLS privileges.
- Migrates high-churn collections (space_live_state, kiosk_checkins, occupancy_logs,
  kiosk_device_tokens, role_switch_state, idempotency_keys, scheduler_leases) into
  normalized tables with cross-worker distributed locks (Redis / Postgres advisory lock / fcntl).
- Preserves seamless local SQLite fallback (WAL mode) for zero-dependency dev & tests.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import queue
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

try:
    import psycopg  # type: ignore
except ImportError:
    psycopg = None

try:
    from psycopg_pool import ConnectionPool  # type: ignore
except ImportError:
    ConnectionPool = None

try:
    import redis as redis_lib  # type: ignore
except ImportError:
    redis_lib = None


STATE_KEYS = [
    "organizations",
    "campuses",
    "buildings",
    "floors",
    "zones",
    "spaces",
    "ap_mappings",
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
    "governance_state",
    "tenant_vaults",
    "storage_connections",
    "personal_vaults",
    "org_workspaces_data",
    "org_profiles",
    "disciplines",
    "centers_of_excellence",
    "campus_areas",
    "spatial_training_pairs",
    "spatial_opt_in",
    "platform_access",
    "platform_access_log",
    "security_audit_log",
    "org_vertical_profiles",
    "gatepasses",
    "gate_parking_telemetry",
    "shift_rosters",
    "sla_policies",
    "sla_audit_log",
    "sustainability_logs",
    "kiosk_sync_ids",
    "notification_configs",
    "notification_dispatch_log",
    "voice_configs",
    "voice_audit_log",
    "db_snapshots",
]


def _advisory_lock_key(name: str) -> int:
    digest = hashlib.sha256(name.encode("utf-8")).digest()
    val = int.from_bytes(digest[:8], "big", signed=False)
    # Fit signed 64-bit PostgreSQL bigint
    return val & 0x7FFFFFFFFFFFFFFF


class _FallbackPGPool:
    """Thread-safe bounded connection pool fallback when psycopg_pool is not installed."""

    def __init__(self, conninfo: str, min_size: int = 2, max_size: int = 16, timeout: float = 10.0) -> None:
        self.conninfo = conninfo
        self.min_size = max(1, int(min_size))
        self.max_size = max(self.min_size, int(max_size))
        self.timeout = max(0.5, float(timeout))
        self._sem = threading.BoundedSemaphore(self.max_size)
        self._idle: queue.LifoQueue[Any] = queue.LifoQueue(maxsize=self.max_size)

    @contextlib.contextmanager
    def connection(self) -> Iterator[Any]:
        acquired = self._sem.acquire(timeout=self.timeout)
        if not acquired:
            raise TimeoutError(f"Timed out after {self.timeout}s waiting for PostgreSQL pool connection.")
        conn = None
        try:
            try:
                conn = self._idle.get_nowait()
                if getattr(conn, "closed", False):
                    conn = None
            except queue.Empty:
                conn = None
            if conn is None:
                conn = psycopg.connect(self.conninfo, autocommit=False)
            yield conn
            if not getattr(conn, "closed", False):
                try:
                    self._idle.put_nowait(conn)
                except queue.Full:
                    conn.close()
        except Exception:
            if conn is not None and not getattr(conn, "closed", False):
                try:
                    conn.rollback()
                except Exception:
                    pass
                try:
                    conn.close()
                except Exception:
                    pass
            raise
        finally:
            self._sem.release()

    def close(self) -> None:
        while True:
            try:
                conn = self._idle.get_nowait()
                conn.close()
            except queue.Empty:
                break
            except Exception:
                break


class DatabaseUnavailableError(RuntimeError):
    """The configured PostgreSQL database could not serve a request."""


class PersistenceManager:
    """Handles pooled PostgreSQL (primary) + Redis (optional) + SQLite (fallback) durable storage."""

    def __init__(
        self,
        database_url: Optional[str] = None,
        sqlite_path: Optional[str] = None,
        *,
        redis_url: Optional[str] = None,
        pool_min_size: Optional[int] = None,
        pool_max_size: Optional[int] = None,
        pool_timeout: Optional[float] = None,
    ) -> None:
        self.database_url = (database_url if database_url is not None else os.getenv("DATABASE_URL", "")).strip()
        self.redis_url = (redis_url if redis_url is not None else os.getenv("REDIS_URL", "")).strip()
        self.pool_min_size = int(pool_min_size if pool_min_size is not None else os.getenv("DB_POOL_MIN_SIZE", "2"))
        self.pool_max_size = int(pool_max_size if pool_max_size is not None else os.getenv("DB_POOL_MAX_SIZE", "16"))
        self.pool_timeout = float(pool_timeout if pool_timeout is not None else os.getenv("DB_POOL_TIMEOUT_SECONDS", "10.0"))

        default_sqlite = Path(__file__).resolve().parent.parent / "data" / "omnispace_local.db"
        env_sqlite = os.getenv("OMNISPACE_SQLITE_PATH", "").strip()
        resolved_sqlite = sqlite_path or (env_sqlite if env_sqlite else None)
        self.sqlite_path = Path(resolved_sqlite) if resolved_sqlite else default_sqlite
        self._lock_file_path = self.sqlite_path.parent / f".{self.sqlite_path.name}.lock"

        self.backend = "sqlite"
        # Once PostgreSQL is configured, a private SQLite copy would silently split the data
        # between workers, so falling back to it has to be requested explicitly.
        self.allow_sqlite_fallback = os.getenv("ALLOW_SQLITE_FALLBACK", "").strip().lower() == "true"
        self.last_error: Optional[str] = None
        self.pg_schema_initialized = False
        self.pg_pool: Any = None
        self.pool_impl: str = "sqlite_wal"
        self.rls_role_audit: Dict[str, Any] = {"checked": False, "safe": True}
        self._redis_client: Any = None
        self._sqlite_write_lock = threading.RLock()

        self._init_redis()
        self._init_backend()

    @property
    def fell_back_to_sqlite(self) -> bool:
        return bool(self.database_url) and self.backend == "sqlite"

    def _handle_pg_failure(self, operation: str, exc: Exception) -> None:
        """Report a failed PostgreSQL operation, or switch to SQLite if that was explicitly allowed."""
        self.last_error = f"PostgreSQL {operation} failed ({exc})."
        if not self.allow_sqlite_fallback:
            raise DatabaseUnavailableError(f"The database is unavailable ({operation} failed). Please try again.") from exc
        self.backend = "sqlite"
        self._init_backend()

    def _init_redis(self) -> None:
        if self.redis_url and redis_lib is not None:
            try:
                client = redis_lib.Redis.from_url(
                    self.redis_url,
                    socket_connect_timeout=2,
                    socket_timeout=2,
                    decode_responses=True,
                )
                client.ping()
                self._redis_client = client
            except Exception:
                self._redis_client = None

    def _sqlite_connect(self) -> sqlite3.Connection:
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.sqlite_path), timeout=max(5.0, self.pool_timeout))
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=10000;")
        return conn

    def _init_backend(self) -> None:
        if self.database_url and psycopg is not None:
            try:
                if ConnectionPool is not None:
                    self.pg_pool = ConnectionPool(
                        conninfo=self.database_url,
                        min_size=self.pool_min_size,
                        max_size=self.pool_max_size,
                        timeout=self.pool_timeout,
                        open=True,
                    )
                    self.pool_impl = "psycopg_pool"
                else:
                    self.pg_pool = _FallbackPGPool(
                        conninfo=self.database_url,
                        min_size=self.pool_min_size,
                        max_size=self.pool_max_size,
                        timeout=self.pool_timeout,
                    )
                    self.pool_impl = "bounded_pg_pool"

                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        # Workers start together: let one create the tables while the others wait.
                        cur.execute("SELECT pg_advisory_xact_lock(hashtext('omnispace:schema'));")
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS omnispace_state_store (
                                state_key TEXT PRIMARY KEY,
                                payload JSONB NOT NULL,
                                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                            );
                            """
                        )
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS omnispace_users (
                                email TEXT PRIMARY KEY,
                                sub TEXT NOT NULL,
                                name TEXT NOT NULL,
                                picture TEXT NOT NULL DEFAULT '',
                                tenant_id TEXT NOT NULL DEFAULT 'horizon-univ',
                                role TEXT NOT NULL DEFAULT 'STANDARD_USER',
                                provider TEXT NOT NULL DEFAULT 'google_oidc',
                                last_login_at TEXT NOT NULL,
                                show_role_publicly BOOLEAN NOT NULL DEFAULT TRUE
                            );
                            """
                        )
                        cur.execute(
                            "ALTER TABLE omnispace_users ADD COLUMN IF NOT EXISTS show_role_publicly BOOLEAN NOT NULL DEFAULT TRUE;"
                        )
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS omnispace_revoked_tokens (
                                jti TEXT PRIMARY KEY,
                                exp BIGINT NOT NULL,
                                reason TEXT NOT NULL DEFAULT 'logout',
                                revoked_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                            );
                            """
                        )
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS omnispace_db_snapshots (
                                snapshot_id TEXT PRIMARY KEY,
                                label TEXT NOT NULL,
                                sha256 TEXT NOT NULL,
                                size_bytes BIGINT NOT NULL,
                                tenant_count INTEGER NOT NULL DEFAULT 0,
                                space_count INTEGER NOT NULL DEFAULT 0,
                                envelope_json JSONB NOT NULL,
                                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                            );
                            """
                        )
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS omnispace_role_switch_state (
                                email TEXT PRIMARY KEY,
                                enabled BOOLEAN NOT NULL DEFAULT FALSE,
                                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                            );
                            """
                        )
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS omnispace_kiosk_tokens (
                                token_id TEXT PRIMARY KEY,
                                tenant_id TEXT NOT NULL,
                                space_id TEXT NOT NULL,
                                zone_id TEXT NOT NULL DEFAULT '',
                                token_hash TEXT NOT NULL,
                                label TEXT NOT NULL DEFAULT 'Room Kiosk',
                                revoked BOOLEAN NOT NULL DEFAULT FALSE,
                                revoked_reason TEXT NOT NULL DEFAULT '',
                                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                                expires_at TIMESTAMPTZ NOT NULL
                            );
                            """
                        )
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS omnispace_idempotency_keys (
                                tenant_id TEXT NOT NULL,
                                idempotency_key TEXT NOT NULL,
                                route TEXT NOT NULL DEFAULT '',
                                response_json JSONB NOT NULL,
                                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                                PRIMARY KEY (tenant_id, idempotency_key)
                            );
                            """
                        )
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS omnispace_scheduler_leases (
                                job_name TEXT PRIMARY KEY,
                                holder_id TEXT NOT NULL,
                                acquired_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                                expires_at TIMESTAMPTZ NOT NULL,
                                last_run_at TIMESTAMPTZ,
                                last_status TEXT NOT NULL DEFAULT 'idle'
                            );
                            """
                        )
                        if os.getenv("AUTO_INIT_SQL", "false").lower() == "true":
                            self._apply_relational_schema(cur)
                        self.rls_role_audit = self._inspect_pg_role_safety(cur)
                    conn.commit()
                self.backend = "neon_postgresql"
                self.last_error = None
                return
            except Exception as exc:
                self.last_error = f"PostgreSQL unavailable ({exc})."
                if self.pg_pool is not None:
                    try:
                        self.pg_pool.close()
                    except Exception:
                        pass
                    self.pg_pool = None
                if not self.allow_sqlite_fallback:
                    raise DatabaseUnavailableError(
                        "PostgreSQL is configured but could not be reached at startup. "
                        "Check DATABASE_URL, or set ALLOW_SQLITE_FALLBACK=true for local testing only."
                    ) from exc

        # Local SQLite fallback (always available in Python stdlib, WAL mode)
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        with self._sqlite_connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS omnispace_state_store (
                    state_key TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS omnispace_users (
                    email TEXT PRIMARY KEY,
                    sub TEXT NOT NULL,
                    name TEXT NOT NULL,
                    picture TEXT NOT NULL DEFAULT '',
                    tenant_id TEXT NOT NULL DEFAULT 'horizon-univ',
                    role TEXT NOT NULL DEFAULT 'STANDARD_USER',
                    provider TEXT NOT NULL DEFAULT 'google_oidc',
                    last_login_at TEXT NOT NULL,
                    show_role_publicly INTEGER NOT NULL DEFAULT 1
                );
                """
            )
            cols = {r[1] for r in conn.execute("PRAGMA table_info(omnispace_users);").fetchall()}
            if "show_role_publicly" not in cols:
                conn.execute("ALTER TABLE omnispace_users ADD COLUMN show_role_publicly INTEGER NOT NULL DEFAULT 1;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS omnispace_revoked_tokens (
                    jti TEXT PRIMARY KEY,
                    exp INTEGER NOT NULL,
                    reason TEXT NOT NULL DEFAULT 'logout',
                    revoked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS omnispace_db_snapshots (
                    snapshot_id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    tenant_count INTEGER NOT NULL DEFAULT 0,
                    space_count INTEGER NOT NULL DEFAULT 0,
                    envelope_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            # Step 1 & 2 normalized tables in SQLite mirror
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS omnispace_role_switch_state (
                    email TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS omnispace_kiosk_tokens (
                    token_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    space_id TEXT NOT NULL,
                    zone_id TEXT NOT NULL DEFAULT '',
                    token_hash TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT 'Room Kiosk',
                    revoked INTEGER NOT NULL DEFAULT 0,
                    revoked_reason TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    expires_at TEXT NOT NULL
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS omnispace_space_live_state (
                    tenant_id TEXT NOT NULL,
                    space_id TEXT NOT NULL,
                    is_occupied INTEGER NOT NULL DEFAULT 0,
                    anon_device_count INTEGER NOT NULL DEFAULT 0,
                    state_source TEXT NOT NULL DEFAULT 'SCHEDULE',
                    ghost_candidate INTEGER NOT NULL DEFAULT 0,
                    occupied_until TEXT,
                    last_telemetry_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (tenant_id, space_id)
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS omnispace_kiosk_checkins (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id TEXT NOT NULL,
                    space_id TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    client_timestamp TEXT,
                    result_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (tenant_id, idempotency_key)
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS omnispace_occupancy_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    space_id TEXT NOT NULL,
                    anon_device_count INTEGER NOT NULL DEFAULT 0,
                    event_type TEXT NOT NULL
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS omnispace_idempotency_keys (
                    tenant_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    route TEXT NOT NULL DEFAULT '',
                    response_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (tenant_id, idempotency_key)
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS omnispace_scheduler_leases (
                    job_name TEXT PRIMARY KEY,
                    holder_id TEXT NOT NULL,
                    acquired_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    last_run_at TEXT,
                    last_status TEXT NOT NULL DEFAULT 'idle'
                );
                """
            )
            conn.commit()
        self.backend = "sqlite"
        self.pool_impl = "sqlite_wal"

    def _apply_relational_schema(self, cur: Any) -> None:
        """Applies db/omnispace_neon_schema.sql (unified PostgreSQL + TimescaleDB + RLS DDL)."""
        schema_file = Path(__file__).resolve().parent.parent / "db" / "omnispace_neon_schema.sql"
        if schema_file.exists():
            cur.execute(schema_file.read_text(encoding="utf-8"))
            self.pg_schema_initialized = True

    def _inspect_pg_role_safety(self, cur: Any) -> Dict[str, Any]:
        """Verify application DB role does not hold SUPERUSER or BYPASSRLS."""
        try:
            cur.execute(
                "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user;"
            )
            row = cur.fetchone()
            if not row:
                return {"checked": True, "safe": False, "reason": "role_not_found"}
            role_name, is_super, bypass_rls = str(row[0]), bool(row[1]), bool(row[2])
            return {
                "checked": True,
                "role": role_name,
                "rolsuper": is_super,
                "rolbypassrls": bypass_rls,
                "safe": (not is_super) and (not bypass_rls),
            }
        except Exception as exc:
            return {"checked": False, "safe": False, "error": str(exc)}

    def verify_rls_role_safety(self) -> Dict[str, Any]:
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            with self.pg_pool.connection() as conn:
                with conn.cursor() as cur:
                    self.rls_role_audit = self._inspect_pg_role_safety(cur)
                conn.commit()
            return self.rls_role_audit
        return {
            "checked": True,
            "backend": "sqlite",
            "rolsuper": False,
            "rolbypassrls": False,
            "safe": True,
            "note": "PostgreSQL RLS role check applies when connected to Postgres/Neon.",
        }

    @contextlib.contextmanager
    def tenant_transaction(self, tenant_id: str) -> Iterator[Any]:
        """
        Step 1: Enforce PostgreSQL Row-Level Security (RLS) at the transaction layer.
        Executes `SET LOCAL app.current_tenant_id` (via set_config(..., true)) inside
        every database transaction so queries cannot leak cross-tenant rows even if
        an application WHERE clause is omitted.
        """
        clean_tid = str(tenant_id or "").strip()
        if not clean_tid:
            raise ValueError("tenant_id is required to open a tenant-scoped transaction.")
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            with self.pg_pool.connection() as conn:
                try:
                    with conn.cursor() as cur:
                        cur.execute("SELECT set_config('app.current_tenant_id', %s, true);", (clean_tid,))
                        if self.pg_schema_initialized:
                            self._ensure_pg_organization(cur, clean_tid)
                        yield cur
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
            return
        with self._sqlite_connect() as conn:
            yield conn.cursor()
            conn.commit()

    @contextlib.contextmanager
    def distributed_lock(self, lock_name: str, ttl_seconds: int = 15) -> Iterator[bool]:
        """
        Step 2: Cross-worker distributed lock (never relies on in-process asyncio.Lock).
        Uses Redis SET NX EX if Redis is configured, PostgreSQL advisory lock on Postgres,
        or cross-process fcntl.flock on SQLite.
        """
        if self._redis_client is not None:
            key = f"omnispace:lock:{lock_name}"
            token = f"{os.getpid()}:{time.time_ns()}"
            deadline = time.monotonic() + min(self.pool_timeout, 10.0)
            acquired = False
            while time.monotonic() < deadline:
                if self._redis_client.set(key, token, nx=True, ex=ttl_seconds):
                    acquired = True
                    break
                time.sleep(0.02)
            try:
                yield acquired
            finally:
                if acquired:
                    try:
                        if self._redis_client.get(key) == token:
                            self._redis_client.delete(key)
                    except Exception:
                        pass
            return

        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            lock_id = _advisory_lock_key(lock_name)
            with self.pg_pool.connection() as conn:
                try:
                    with conn.cursor() as cur:
                        cur.execute("SELECT pg_advisory_xact_lock(%s);", (lock_id,))
                    yield True
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
            return

        # Cross-process advisory lock for local SQLite
        self._lock_file_path.parent.mkdir(parents=True, exist_ok=True)
        with self._sqlite_write_lock:
            with open(self._lock_file_path, "a+", encoding="utf-8") as lf:
                fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
                try:
                    yield True
                finally:
                    fcntl.flock(lf.fileno(), fcntl.LOCK_UN)

    def ping(self) -> Dict[str, Any]:
        """Step 6: Generic DB ping latency + Redis reachability for /health/ready."""
        t0 = time.perf_counter()
        db_ok = False
        db_error = None
        try:
            if self.backend == "neon_postgresql" and self.pg_pool is not None:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute("SELECT 1;")
                        cur.fetchone()
                    conn.commit()
                db_ok = True
            else:
                with self._sqlite_connect() as conn:
                    conn.execute("SELECT 1;").fetchone()
                db_ok = True
        except Exception as exc:
            db_error = str(exc)
        db_ping_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        redis_status = "not_configured"
        if self.redis_url:
            if self._redis_client is not None:
                try:
                    self._redis_client.ping()
                    redis_status = "healthy"
                except Exception:
                    redis_status = "unreachable"
            else:
                redis_status = "unreachable"

        return {
            "db_ok": db_ok,
            "db_backend": self.backend,
            "db_ping_ms": db_ping_ms,
            "db_error": db_error,
            "pool_impl": self.pool_impl,
            "pool_min_size": self.pool_min_size,
            "pool_max_size": self.pool_max_size,
            "pool_timeout_seconds": self.pool_timeout,
            "redis": redis_status,
            "rls_role_safe": bool(self.rls_role_audit.get("safe", True)),
        }

    def status(self) -> Dict[str, Any]:
        return {
            "backend": self.backend,
            "neon_configured": bool(self.database_url),
            "psycopg_installed": psycopg is not None,
            "pool_impl": self.pool_impl,
            "pool_min_size": self.pool_min_size,
            "pool_max_size": self.pool_max_size,
            "pool_timeout_seconds": self.pool_timeout,
            "redis_connected": self._redis_client is not None,
            "rls_role_audit": self.rls_role_audit,
            "sqlite_path": str(self.sqlite_path) if self.backend == "sqlite" else None,
            "pg_schema_initialized": self.pg_schema_initialized,
            "last_error": self.last_error,
        }

    # ------------------------------------------------------------------
    # Step 2: Normalized High-Churn Table Operations
    # ------------------------------------------------------------------
    def _ensure_pg_organization(
        self, cur: Any, tenant_id: str, org_meta: Optional[Dict[str, Any]] = None
    ) -> None:
        """Other tables refer to this row, so it must exist before the first write for an organisation."""
        meta = org_meta or {}
        tier = str(meta.get("deployment_tier") or "SAAS").upper()
        cur.execute(
            """
            INSERT INTO identity.organizations
                (tenant_id, name, deployment_tier, license_key_hash, wifi_polling_enabled, ai_copilot_mode)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id) DO NOTHING;
            """,
            (
                tenant_id,
                str(meta.get("name") or tenant_id),
                tier if tier in ("SAAS", "BYOC", "ON_PREM") else "SAAS",
                str(meta.get("license_key_hash") or ""),
                bool(meta.get("wifi_polling_enabled", False)),
                str(meta.get("ai_copilot_mode") or "LOCAL_BUILT_IN"),
            ),
        )

    def upsert_space_live_state(self, tenant_id: str, space_id: str, live: Dict[str, Any]) -> None:
        is_occ = bool(live.get("is_occupied", False))
        count = int(live.get("anon_device_count", 0))
        src = str(live.get("state_source", "SCHEDULE"))
        ghost = bool(live.get("ghost_candidate", False))
        occ_until = live.get("occupied_until")
        last_tel = str(live.get("last_telemetry_at") or datetime.now(timezone.utc).isoformat())

        if self.backend == "neon_postgresql" and self.pg_pool is not None and self.pg_schema_initialized:
            try:
                with self.tenant_transaction(tenant_id) as cur:
                    cur.execute(
                        """
                        INSERT INTO public.space_live_state
                            (tenant_id, space_id, is_occupied, anon_device_count, state_source,
                             ghost_candidate, occupied_until, last_telemetry_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
                        ON CONFLICT (tenant_id, space_id) DO UPDATE SET
                            is_occupied = EXCLUDED.is_occupied,
                            anon_device_count = EXCLUDED.anon_device_count,
                            state_source = EXCLUDED.state_source,
                            ghost_candidate = EXCLUDED.ghost_candidate,
                            occupied_until = EXCLUDED.occupied_until,
                            last_telemetry_at = EXCLUDED.last_telemetry_at,
                            updated_at = NOW();
                        """,
                        (tenant_id, space_id, is_occ, count, src, ghost, occ_until, last_tel),
                    )
                return
            except Exception as exc:
                self._handle_pg_failure("write", exc)

        with self._sqlite_write_lock:
            with self._sqlite_connect() as conn:
                conn.execute(
                    """
                    INSERT INTO omnispace_space_live_state
                        (tenant_id, space_id, is_occupied, anon_device_count, state_source,
                         ghost_candidate, occupied_until, last_telemetry_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(tenant_id, space_id) DO UPDATE SET
                        is_occupied = excluded.is_occupied,
                        anon_device_count = excluded.anon_device_count,
                        state_source = excluded.state_source,
                        ghost_candidate = excluded.ghost_candidate,
                        occupied_until = excluded.occupied_until,
                        last_telemetry_at = excluded.last_telemetry_at,
                        updated_at = CURRENT_TIMESTAMP;
                    """,
                    (tenant_id, space_id, 1 if is_occ else 0, count, src, 1 if ghost else 0, occ_until, last_tel),
                )
                conn.commit()

    def record_kiosk_checkin(
        self,
        tenant_id: str,
        space_id: str,
        action_type: str,
        idempotency_key: str,
        result: Dict[str, Any],
        client_timestamp: Optional[str] = None,
    ) -> None:
        serialized = json.dumps(result)
        if self.backend == "neon_postgresql" and self.pg_pool is not None and self.pg_schema_initialized:
            try:
                with self.tenant_transaction(tenant_id) as cur:
                    cur.execute(
                        """
                        INSERT INTO public.kiosk_checkins
                            (tenant_id, space_id, action_type, idempotency_key, client_timestamp, result_json)
                        VALUES (%s, %s, %s, %s, %s, %s::jsonb)
                        ON CONFLICT (tenant_id, idempotency_key) DO NOTHING;
                        """,
                        (tenant_id, space_id, action_type, idempotency_key, client_timestamp, serialized),
                    )
                return
            except Exception as exc:
                self._handle_pg_failure("write", exc)

        with self._sqlite_write_lock:
            with self._sqlite_connect() as conn:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO omnispace_kiosk_checkins
                        (tenant_id, space_id, action_type, idempotency_key, client_timestamp, result_json)
                    VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (tenant_id, space_id, action_type, idempotency_key, client_timestamp, serialized),
                )
                conn.commit()

    def list_kiosk_checkins(self, tenant_id: str, space_id: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        with self._sqlite_connect() as conn:
            if space_id:
                rows = conn.execute(
                    """
                    SELECT space_id, action_type, idempotency_key, client_timestamp, result_json, created_at
                    FROM omnispace_kiosk_checkins
                    WHERE tenant_id = ? AND space_id = ?
                    ORDER BY id DESC LIMIT ?;
                    """,
                    (tenant_id, space_id, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT space_id, action_type, idempotency_key, client_timestamp, result_json, created_at
                    FROM omnispace_kiosk_checkins
                    WHERE tenant_id = ?
                    ORDER BY id DESC LIMIT ?;
                    """,
                    (tenant_id, int(limit)),
                ).fetchall()
        return [
            {
                "space_id": r[0],
                "action_type": r[1],
                "idempotency_key": r[2],
                "client_timestamp": r[3],
                "result": json.loads(r[4]) if isinstance(r[4], str) else r[4],
                "created_at": r[5],
            }
            for r in rows
        ]

    def append_occupancy_log(
        self,
        tenant_id: str,
        space_id: str,
        anon_device_count: int,
        event_type: str,
        timestamp: Optional[str] = None,
    ) -> None:
        ts = timestamp or datetime.now(timezone.utc).isoformat()
        if self.backend == "neon_postgresql" and self.pg_pool is not None and self.pg_schema_initialized:
            try:
                with self.tenant_transaction(tenant_id) as cur:
                    cur.execute(
                        """
                        INSERT INTO telemetry.occupancy_logs (timestamp, tenant_id, space_id, anon_device_count, event_type)
                        VALUES (%s::timestamptz, %s, %s, %s, %s);
                        """,
                        (ts, tenant_id, space_id, int(anon_device_count), event_type),
                    )
                return
            except Exception as exc:
                self._handle_pg_failure("write", exc)

        with self._sqlite_write_lock:
            with self._sqlite_connect() as conn:
                conn.execute(
                    """
                    INSERT INTO omnispace_occupancy_logs (timestamp, tenant_id, space_id, anon_device_count, event_type)
                    VALUES (?, ?, ?, ?, ?);
                    """,
                    (ts, tenant_id, space_id, int(anon_device_count), event_type),
                )
                conn.commit()

    # ------------------------------------------------------------------
    # Step 1: Persistent Role-Switch State (Redis / Postgres / SQLite)
    # ------------------------------------------------------------------
    def get_role_switch_enabled(self, email: str) -> bool:
        norm = str(email or "").strip().lower()
        if not norm:
            return False
        if self._redis_client is not None:
            try:
                val = self._redis_client.get(f"omnispace:role_switch:{norm}")
                if val is not None:
                    return val == "1"
            except Exception:
                pass
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute("SELECT enabled FROM omnispace_role_switch_state WHERE email = %s;", (norm,))
                        row = cur.fetchone()
                    conn.commit()
                    return bool(row[0]) if row else False
            except Exception as exc:
                self._handle_pg_failure("write", exc)
        with self._sqlite_connect() as conn:
            row = conn.execute(
                "SELECT enabled FROM omnispace_role_switch_state WHERE email = ?;", (norm,)
            ).fetchone()
            return bool(row[0]) if row else False

    def set_role_switch_enabled(self, email: str, enabled: bool) -> None:
        norm = str(email or "").strip().lower()
        if not norm:
            return
        if self._redis_client is not None:
            try:
                self._redis_client.set(f"omnispace:role_switch:{norm}", "1" if enabled else "0")
            except Exception:
                pass
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO omnispace_role_switch_state (email, enabled, updated_at)
                            VALUES (%s, %s, NOW())
                            ON CONFLICT (email) DO UPDATE SET enabled = EXCLUDED.enabled, updated_at = NOW();
                            """,
                            (norm, bool(enabled)),
                        )
                    conn.commit()
                return
            except Exception as exc:
                self._handle_pg_failure("write", exc)
        with self._sqlite_write_lock:
            with self._sqlite_connect() as conn:
                conn.execute(
                    """
                    INSERT INTO omnispace_role_switch_state (email, enabled, updated_at)
                    VALUES (?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(email) DO UPDATE SET enabled = excluded.enabled, updated_at = CURRENT_TIMESTAMP;
                    """,
                    (norm, 1 if enabled else 0),
                )
                conn.commit()

    def clear_role_switch_state(self) -> None:
        if self._redis_client is not None:
            try:
                for key in self._redis_client.scan_iter("omnispace:role_switch:*"):
                    self._redis_client.delete(key)
            except Exception:
                pass
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute("DELETE FROM omnispace_role_switch_state;")
                    conn.commit()
                return
            except Exception as exc:
                self._handle_pg_failure("write", exc)
        with self._sqlite_write_lock:
            with self._sqlite_connect() as conn:
                conn.execute("DELETE FROM omnispace_role_switch_state;")
                conn.commit()

    # ------------------------------------------------------------------
    # Step 1: Scoped & Revocable Kiosk Device Tokens
    # ------------------------------------------------------------------
    def store_kiosk_token(self, record: Dict[str, Any]) -> None:
        if self._redis_client is not None:
            try:
                self._redis_client.set(f"omnispace:kiosk_token:{record['token_id']}", json.dumps(record))
            except Exception:
                pass
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO omnispace_kiosk_tokens
                                (token_id, tenant_id, space_id, zone_id, token_hash, label, revoked, revoked_reason, expires_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::timestamptz)
                            ON CONFLICT (token_id) DO UPDATE SET
                                revoked = EXCLUDED.revoked,
                                revoked_reason = EXCLUDED.revoked_reason;
                            """,
                            (
                                record["token_id"],
                                record["tenant_id"],
                                record["space_id"],
                                record.get("zone_id", ""),
                                record["token_hash"],
                                record.get("label", "Room Kiosk"),
                                bool(record.get("revoked", False)),
                                record.get("revoked_reason", ""),
                                record["expires_at"],
                            ),
                        )
                    conn.commit()
                return
            except Exception as exc:
                self._handle_pg_failure("write", exc)
        with self._sqlite_write_lock:
            with self._sqlite_connect() as conn:
                conn.execute(
                    """
                    INSERT INTO omnispace_kiosk_tokens
                        (token_id, tenant_id, space_id, zone_id, token_hash, label, revoked, revoked_reason, expires_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(token_id) DO UPDATE SET
                        revoked = excluded.revoked,
                        revoked_reason = excluded.revoked_reason;
                    """,
                    (
                        record["token_id"],
                        record["tenant_id"],
                        record["space_id"],
                        record.get("zone_id", ""),
                        record["token_hash"],
                        record.get("label", "Room Kiosk"),
                        1 if record.get("revoked", False) else 0,
                        record.get("revoked_reason", ""),
                        record["expires_at"],
                    ),
                )
                conn.commit()

    def get_kiosk_token(self, token_id: str) -> Optional[Dict[str, Any]]:
        if not token_id:
            return None
        if self._redis_client is not None:
            try:
                cached = self._redis_client.get(f"omnispace:kiosk_token:{token_id}")
                if cached:
                    return json.loads(cached)
            except Exception:
                pass
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            SELECT token_id, tenant_id, space_id, zone_id, token_hash, label, revoked, revoked_reason, expires_at
                            FROM omnispace_kiosk_tokens WHERE token_id = %s;
                            """,
                            (token_id,),
                        )
                        r = cur.fetchone()
                    conn.commit()
                    if r:
                        return {
                            "token_id": r[0],
                            "tenant_id": r[1],
                            "space_id": r[2],
                            "zone_id": r[3],
                            "token_hash": r[4],
                            "label": r[5],
                            "revoked": bool(r[6]),
                            "revoked_reason": r[7],
                            "expires_at": r[8].isoformat() if hasattr(r[8], "isoformat") else str(r[8]),
                        }
                return None
            except Exception as exc:
                self._handle_pg_failure("write", exc)
        with self._sqlite_connect() as conn:
            r = conn.execute(
                """
                SELECT token_id, tenant_id, space_id, zone_id, token_hash, label, revoked, revoked_reason, expires_at
                FROM omnispace_kiosk_tokens WHERE token_id = ?;
                """,
                (token_id,),
            ).fetchone()
            if r:
                return {
                    "token_id": r[0],
                    "tenant_id": r[1],
                    "space_id": r[2],
                    "zone_id": r[3],
                    "token_hash": r[4],
                    "label": r[5],
                    "revoked": bool(r[6]),
                    "revoked_reason": r[7],
                    "expires_at": str(r[8]),
                }
        return None

    def revoke_kiosk_token(self, token_id: str, reason: str = "manual_revoke") -> bool:
        existing = self.get_kiosk_token(token_id)
        if not existing:
            return False
        existing["revoked"] = True
        existing["revoked_reason"] = reason
        self.store_kiosk_token(existing)
        return True

    def list_kiosk_tokens(self, tenant_id: str) -> List[Dict[str, Any]]:
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            SELECT token_id, tenant_id, space_id, zone_id, label, revoked, revoked_reason, expires_at
                            FROM omnispace_kiosk_tokens WHERE tenant_id = %s ORDER BY created_at DESC;
                            """,
                            (tenant_id,),
                        )
                        rows = cur.fetchall()
                    conn.commit()
                return [
                    {
                        "token_id": r[0],
                        "tenant_id": r[1],
                        "space_id": r[2],
                        "zone_id": r[3],
                        "label": r[4],
                        "revoked": bool(r[5]),
                        "revoked_reason": r[6],
                        "expires_at": r[7].isoformat() if hasattr(r[7], "isoformat") else str(r[7]),
                    }
                    for r in rows
                ]
            except Exception as exc:
                self._handle_pg_failure("write", exc)
        with self._sqlite_connect() as conn:
            rows = conn.execute(
                """
                SELECT token_id, tenant_id, space_id, zone_id, label, revoked, revoked_reason, expires_at
                FROM omnispace_kiosk_tokens WHERE tenant_id = ? ORDER BY created_at DESC;
                """,
                (tenant_id,),
            ).fetchall()
        return [
            {
                "token_id": r[0],
                "tenant_id": r[1],
                "space_id": r[2],
                "zone_id": r[3],
                "label": r[4],
                "revoked": bool(r[5]),
                "revoked_reason": r[6],
                "expires_at": str(r[7]),
            }
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Step 2 & 4: Durable Idempotency Keys
    # ------------------------------------------------------------------
    def get_idempotency_result(self, tenant_id: str, idempotency_key: str) -> Optional[Dict[str, Any]]:
        if not idempotency_key:
            return None
        if self._redis_client is not None:
            try:
                cached = self._redis_client.get(f"omnispace:idemp:{tenant_id}:{idempotency_key}")
                if cached:
                    return json.loads(cached)
            except Exception:
                pass
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT response_json FROM omnispace_idempotency_keys WHERE tenant_id = %s AND idempotency_key = %s;",
                            (tenant_id, idempotency_key),
                        )
                        row = cur.fetchone()
                    conn.commit()
                    if row:
                        return json.loads(row[0]) if isinstance(row[0], str) else row[0]
                return None
            except Exception as exc:
                self._handle_pg_failure("write", exc)
        with self._sqlite_connect() as conn:
            row = conn.execute(
                "SELECT response_json FROM omnispace_idempotency_keys WHERE tenant_id = ? AND idempotency_key = ?;",
                (tenant_id, idempotency_key),
            ).fetchone()
            if row:
                return json.loads(row[0]) if isinstance(row[0], str) else row[0]
        return None

    def store_idempotency_result(
        self, tenant_id: str, idempotency_key: str, response_payload: Dict[str, Any], route: str = ""
    ) -> None:
        if not idempotency_key:
            return
        serialized = json.dumps(response_payload)
        if self._redis_client is not None:
            try:
                self._redis_client.set(
                    f"omnispace:idemp:{tenant_id}:{idempotency_key}", serialized, ex=86400 * 7
                )
            except Exception:
                pass
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO omnispace_idempotency_keys (tenant_id, idempotency_key, route, response_json)
                            VALUES (%s, %s, %s, %s::jsonb)
                            ON CONFLICT (tenant_id, idempotency_key) DO NOTHING;
                            """,
                            (tenant_id, idempotency_key, route, serialized),
                        )
                    conn.commit()
                return
            except Exception as exc:
                self._handle_pg_failure("write", exc)
        with self._sqlite_write_lock:
            with self._sqlite_connect() as conn:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO omnispace_idempotency_keys
                        (tenant_id, idempotency_key, route, response_json)
                    VALUES (?, ?, ?, ?);
                    """,
                    (tenant_id, idempotency_key, route, serialized),
                )
                conn.commit()

    # ------------------------------------------------------------------
    # Step 3: Distributed Scheduler Leases (Multi-Worker Deduplication)
    # ------------------------------------------------------------------
    def try_acquire_scheduler_lease(self, job_name: str, holder_id: str, ttl_seconds: int) -> bool:
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        exp_iso = (now + timedelta(seconds=max(1, int(ttl_seconds)))).isoformat()

        if self._redis_client is not None:
            try:
                return bool(
                    self._redis_client.set(
                        f"omnispace:sched_lease:{job_name}", holder_id, nx=True, ex=max(1, int(ttl_seconds))
                    )
                )
            except Exception:
                pass

        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO omnispace_scheduler_leases (job_name, holder_id, acquired_at, expires_at)
                            VALUES (%s, %s, NOW(), %s::timestamptz)
                            ON CONFLICT (job_name) DO UPDATE
                                SET holder_id = EXCLUDED.holder_id,
                                    acquired_at = NOW(),
                                    expires_at = EXCLUDED.expires_at
                                WHERE omnispace_scheduler_leases.expires_at <= NOW()
                            RETURNING holder_id;
                            """,
                            (job_name, holder_id, exp_iso),
                        )
                        row = cur.fetchone()
                    conn.commit()
                    return bool(row and row[0] == holder_id)
            except Exception as exc:
                self._handle_pg_failure("write", exc)

        with self.distributed_lock(f"sched_lease:{job_name}", ttl_seconds=5):
            with self._sqlite_connect() as conn:
                row = conn.execute(
                    "SELECT holder_id, expires_at FROM omnispace_scheduler_leases WHERE job_name = ?;",
                    (job_name,),
                ).fetchone()
                if row and str(row[1]) > now_iso:
                    return False
                conn.execute(
                    """
                    INSERT INTO omnispace_scheduler_leases (job_name, holder_id, acquired_at, expires_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(job_name) DO UPDATE SET
                        holder_id = excluded.holder_id,
                        acquired_at = excluded.acquired_at,
                        expires_at = excluded.expires_at;
                    """,
                    (job_name, holder_id, now_iso, exp_iso),
                )
                conn.commit()
                return True

    def record_scheduler_run(self, job_name: str, status: str = "ok") -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            UPDATE omnispace_scheduler_leases
                            SET last_run_at = %s::timestamptz, last_status = %s
                            WHERE job_name = %s;
                            """,
                            (now_iso, status, job_name),
                        )
                    conn.commit()
                return
            except Exception as exc:
                self._handle_pg_failure("write", exc)
        with self._sqlite_write_lock:
            with self._sqlite_connect() as conn:
                conn.execute(
                    """
                    UPDATE omnispace_scheduler_leases
                    SET last_run_at = ?, last_status = ?
                    WHERE job_name = ?;
                    """,
                    (now_iso, status, job_name),
                )
                conn.commit()

    # ------------------------------------------------------------------
    # Store Snapshot Persistence (Protected by Distributed Lock + Pool)
    # ------------------------------------------------------------------
    def save_store(self, store: Any) -> None:
        snapshot = {k: getattr(store, k) for k in STATE_KEYS}
        serialized = json.dumps(snapshot)

        with self.distributed_lock("omnispace:save_store"):
            if self.backend == "neon_postgresql" and self.pg_pool is not None:
                try:
                    with self.pg_pool.connection() as conn:
                        with conn.cursor() as cur:
                            if self.pg_schema_initialized:
                                for tid, org_meta in getattr(store, "organizations", {}).items():
                                    self._ensure_pg_organization(cur, tid, org_meta)
                            cur.execute(
                                """
                                INSERT INTO omnispace_state_store (state_key, payload, updated_at)
                                VALUES ('primary_snapshot', %s::jsonb, NOW())
                                ON CONFLICT (state_key)
                                DO UPDATE SET payload = EXCLUDED.payload, updated_at = NOW();
                                """,
                                (serialized,),
                            )
                        conn.commit()
                    return
                except Exception as exc:
                    self._handle_pg_failure("write", exc)

            with self._sqlite_connect() as conn:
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
            self.save_tenant_vault_partitions(store)

    def ensure_tenant_isolated_db(self, tenant_id: str) -> Path:
        """Create a physically isolated per-tenant SQLite vault DB for local/on-prem isolation."""
        safe_tid = "".join(c if (c.isalnum() or c in ("-", "_")) else "_" for c in tenant_id)
        tenants_dir = self.sqlite_path.parent / "tenants"
        tenants_dir.mkdir(parents=True, exist_ok=True)
        db_path = tenants_dir / f"{safe_tid}.db"
        with sqlite3.connect(str(db_path), timeout=10.0) as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tenant_encrypted_vault (
                    partition_key TEXT PRIMARY KEY,
                    ciphertext_payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            conn.commit()
        return db_path

    def save_tenant_vault_partitions(self, store: Any) -> None:
        """Mirror each organization's encrypted vault data into its own isolated per-tenant DB."""
        for tid in list(getattr(store, "organizations", {}).keys()):
            try:
                db_path = self.ensure_tenant_isolated_db(tid)
                bundle = {
                    "tenant_vault": getattr(store, "tenant_vaults", {}).get(tid),
                    "org_workspace_encrypted": getattr(store, "org_workspaces_data", {}).get(tid),
                    "org_profile_encrypted": getattr(store, "org_profiles", {}).get(tid),
                    "storage_connections": getattr(store, "storage_connections", {}).get(tid, []),
                }
                with sqlite3.connect(str(db_path), timeout=10.0) as conn:
                    conn.execute(
                        """
                        INSERT INTO tenant_encrypted_vault (partition_key, ciphertext_payload, updated_at)
                        VALUES ('vault_snapshot', ?, CURRENT_TIMESTAMP)
                        ON CONFLICT(partition_key)
                        DO UPDATE SET ciphertext_payload = excluded.ciphertext_payload, updated_at = CURRENT_TIMESTAMP;
                        """,
                        (json.dumps(bundle),),
                    )
                    conn.commit()
            except Exception:
                continue

    def load_store(self, store: Any) -> bool:
        raw: Optional[Any] = None

        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT payload FROM omnispace_state_store WHERE state_key = 'primary_snapshot';"
                        )
                        row = cur.fetchone()
                        if row:
                            raw = row[0]
                    conn.commit()
            except Exception as exc:
                self._handle_pg_failure("read", exc)

        if raw is None and self.backend == "sqlite":
            with self._sqlite_connect() as conn:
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

    # ------------------------------------------------------------------
    # Durable User & Institutional RBAC Directory (Pooled PG + SQLite)
    # ------------------------------------------------------------------
    def _row_to_user(self, row: Any) -> Dict[str, Any]:
        return {
            "email": row[0],
            "sub": row[1],
            "name": row[2],
            "picture": row[3],
            "tenant_id": row[4],
            "role": row[5],
            "provider": row[6],
            "last_login_at": row[7],
            "show_role_publicly": bool(row[8]) if len(row) > 8 else True,
        }

    def upsert_user(self, user: Dict[str, Any]) -> None:
        show_pub = bool(user.get("show_role_publicly", True))
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                params_pg = (
                    user["email"].strip().lower(),
                    user["sub"],
                    user["name"],
                    user.get("picture", ""),
                    user.get("tenant_id", "horizon-univ"),
                    user.get("role", "STANDARD_USER"),
                    user.get("provider", "google_oidc"),
                    user["last_login_at"],
                    show_pub,
                )
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO omnispace_users (email, sub, name, picture, tenant_id, role, provider, last_login_at, show_role_publicly)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                            ON CONFLICT (email)
                            DO UPDATE SET
                                sub = EXCLUDED.sub,
                                name = EXCLUDED.name,
                                picture = EXCLUDED.picture,
                                tenant_id = EXCLUDED.tenant_id,
                                role = EXCLUDED.role,
                                provider = EXCLUDED.provider,
                                last_login_at = EXCLUDED.last_login_at,
                                show_role_publicly = EXCLUDED.show_role_publicly;
                            """,
                            params_pg,
                        )
                    conn.commit()
                return
            except Exception as exc:
                self._handle_pg_failure("user upsert", exc)

        params_sq = (
            user["email"].strip().lower(),
            user["sub"],
            user["name"],
            user.get("picture", ""),
            user.get("tenant_id", "horizon-univ"),
            user.get("role", "STANDARD_USER"),
            user.get("provider", "google_oidc"),
            user["last_login_at"],
            1 if show_pub else 0,
        )
        with self._sqlite_write_lock:
            with self._sqlite_connect() as conn:
                conn.execute(
                    """
                    INSERT INTO omnispace_users (email, sub, name, picture, tenant_id, role, provider, last_login_at, show_role_publicly)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(email)
                    DO UPDATE SET
                        sub = excluded.sub,
                        name = excluded.name,
                        picture = excluded.picture,
                        tenant_id = excluded.tenant_id,
                        role = excluded.role,
                        provider = excluded.provider,
                        last_login_at = excluded.last_login_at,
                        show_role_publicly = excluded.show_role_publicly;
                    """,
                    params_sq,
                )
                conn.commit()

    def get_user(self, email: str) -> Optional[Dict[str, Any]]:
        norm = email.strip().lower()
        if not norm:
            return None
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT email, sub, name, picture, tenant_id, role, provider, last_login_at, show_role_publicly FROM omnispace_users WHERE email = %s;",
                            (norm,),
                        )
                        row = cur.fetchone()
                    conn.commit()
                    return self._row_to_user(row) if row else None
            except Exception as exc:
                self._handle_pg_failure("user read", exc)

        with self._sqlite_connect() as conn:
            cur = conn.execute(
                "SELECT email, sub, name, picture, tenant_id, role, provider, last_login_at, show_role_publicly FROM omnispace_users WHERE email = ?;",
                (norm,),
            )
            row = cur.fetchone()
            return self._row_to_user(row) if row else None

    def list_users(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        if tenant_id:
                            cur.execute(
                                "SELECT email, sub, name, picture, tenant_id, role, provider, last_login_at, show_role_publicly FROM omnispace_users WHERE tenant_id = %s ORDER BY last_login_at DESC;",
                                (tenant_id,),
                            )
                        else:
                            cur.execute(
                                "SELECT email, sub, name, picture, tenant_id, role, provider, last_login_at, show_role_publicly FROM omnispace_users ORDER BY last_login_at DESC;"
                            )
                        rows = cur.fetchall()
                    conn.commit()
                return [self._row_to_user(r) for r in rows]
            except Exception as exc:
                self._handle_pg_failure("user list", exc)

        with self._sqlite_connect() as conn:
            if tenant_id:
                cur = conn.execute(
                    "SELECT email, sub, name, picture, tenant_id, role, provider, last_login_at, show_role_publicly FROM omnispace_users WHERE tenant_id = ? ORDER BY last_login_at DESC;",
                    (tenant_id,),
                )
            else:
                cur = conn.execute(
                    "SELECT email, sub, name, picture, tenant_id, role, provider, last_login_at, show_role_publicly FROM omnispace_users ORDER BY last_login_at DESC;"
                )
            return [self._row_to_user(r) for r in cur.fetchall()]

    def update_user_role(self, email: str, role: str, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        user = self.get_user(email)
        if not user:
            return None
        user["role"] = role
        if tenant_id:
            user["tenant_id"] = tenant_id
        self.upsert_user(user)
        return user

    def delete_user(self, email: str) -> None:
        """End a person's access. Their sessions stop working at their next request."""
        norm = email.strip().lower()
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute("DELETE FROM omnispace_users WHERE email = %s;", (norm,))
                    conn.commit()
                return
            except Exception as exc:
                self._handle_pg_failure("user removal", exc)
        with self._sqlite_write_lock, self._sqlite_connect() as conn:
            conn.execute("DELETE FROM omnispace_users WHERE email = ?;", (norm,))
            conn.commit()

    def update_user_visibility(self, email: str, show_role_publicly: bool) -> Optional[Dict[str, Any]]:
        user = self.get_user(email)
        if not user:
            return None
        user["show_role_publicly"] = bool(show_role_publicly)
        self.upsert_user(user)
        return user

    # ------------------------------------------------------------------
    # Stage 6: Durable JWT Revocation List (Pooled PG + SQLite)
    # ------------------------------------------------------------------
    def revoke_token(self, jti: str, exp: int, reason: str = "logout") -> None:
        if not jti:
            return
        if self._redis_client is not None:
            try:
                ttl = max(60, int(exp) - int(time.time()))
                self._redis_client.set(f"omnispace:revoked:{jti}", reason, ex=ttl)
            except Exception:
                pass
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO omnispace_revoked_tokens (jti, exp, reason, revoked_at)
                            VALUES (%s, %s, %s, NOW())
                            ON CONFLICT (jti) DO UPDATE SET reason = EXCLUDED.reason, revoked_at = NOW();
                            """,
                            (jti, int(exp), reason),
                        )
                    conn.commit()
                return
            except Exception as exc:
                self._handle_pg_failure("revoke write", exc)

        with self._sqlite_write_lock:
            with self._sqlite_connect() as conn:
                conn.execute(
                    """
                    INSERT INTO omnispace_revoked_tokens (jti, exp, reason, revoked_at)
                    VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(jti) DO UPDATE SET reason = excluded.reason, revoked_at = CURRENT_TIMESTAMP;
                    """,
                    (jti, int(exp), reason),
                )
                conn.commit()

    def is_token_revoked(self, jti: str) -> bool:
        if not jti:
            return False
        if self._redis_client is not None:
            try:
                if self._redis_client.exists(f"omnispace:revoked:{jti}"):
                    return True
            except Exception:
                pass
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute("SELECT 1 FROM omnispace_revoked_tokens WHERE jti = %s;", (jti,))
                        found = cur.fetchone() is not None
                    conn.commit()
                    return found
            except Exception as exc:
                self._handle_pg_failure("revoke check", exc)

        with self._sqlite_connect() as conn:
            cur = conn.execute("SELECT 1 FROM omnispace_revoked_tokens WHERE jti = ?;", (jti,))
            return cur.fetchone() is not None

    # ------------------------------------------------------------------
    # Stage 6: Durable DB Backup Snapshots (Pooled PG + SQLite)
    # ------------------------------------------------------------------
    def save_db_snapshot(self, envelope: Dict[str, Any]) -> Dict[str, Any]:
        snap_id = str(envelope["snapshot_id"])
        label = str(envelope.get("label", "scheduled"))
        sha256 = str(envelope.get("sha256", ""))
        tenant_count = int(envelope.get("tenant_count", 0))
        space_count = int(envelope.get("space_count", 0))
        created_at = str(envelope.get("created_at", ""))
        serialized = json.dumps(envelope)
        size_bytes = len(serialized.encode("utf-8"))

        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO omnispace_db_snapshots
                                (snapshot_id, label, sha256, size_bytes, tenant_count, space_count, envelope_json, created_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::timestamptz)
                            ON CONFLICT (snapshot_id) DO UPDATE SET
                                label = EXCLUDED.label,
                                sha256 = EXCLUDED.sha256,
                                size_bytes = EXCLUDED.size_bytes,
                                tenant_count = EXCLUDED.tenant_count,
                                space_count = EXCLUDED.space_count,
                                envelope_json = EXCLUDED.envelope_json;
                            """,
                            (snap_id, label, sha256, size_bytes, tenant_count, space_count, serialized, created_at),
                        )
                        cur.execute(
                            """
                            DELETE FROM omnispace_db_snapshots
                            WHERE snapshot_id NOT IN (
                                SELECT snapshot_id FROM omnispace_db_snapshots
                                ORDER BY created_at DESC LIMIT 50
                            );
                            """
                        )
                    conn.commit()
                return {"storage": "neon_postgresql", "size_bytes": size_bytes}
            except Exception as exc:
                self._handle_pg_failure("snapshot write", exc)

        with self._sqlite_write_lock:
            with self._sqlite_connect() as conn:
                conn.execute(
                    """
                    INSERT INTO omnispace_db_snapshots
                        (snapshot_id, label, sha256, size_bytes, tenant_count, space_count, envelope_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(snapshot_id) DO UPDATE SET
                        label = excluded.label,
                        sha256 = excluded.sha256,
                        size_bytes = excluded.size_bytes,
                        tenant_count = excluded.tenant_count,
                        space_count = excluded.space_count,
                        envelope_json = excluded.envelope_json;
                    """,
                    (snap_id, label, sha256, size_bytes, tenant_count, space_count, serialized, created_at),
                )
                conn.execute(
                    """
                    DELETE FROM omnispace_db_snapshots
                    WHERE snapshot_id NOT IN (
                        SELECT snapshot_id FROM omnispace_db_snapshots
                        ORDER BY created_at DESC LIMIT 50
                    );
                    """
                )
                conn.commit()
        return {"storage": "sqlite", "size_bytes": size_bytes}

    def load_db_snapshot(self, snapshot_id: str) -> Optional[Dict[str, Any]]:
        if not snapshot_id:
            return None
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT envelope_json FROM omnispace_db_snapshots WHERE snapshot_id = %s;",
                            (snapshot_id,),
                        )
                        row = cur.fetchone()
                    conn.commit()
                    if row:
                        raw = row[0]
                        return json.loads(raw) if isinstance(raw, str) else raw
                return None
            except Exception as exc:
                self._handle_pg_failure("snapshot read", exc)

        with self._sqlite_connect() as conn:
            cur = conn.execute(
                "SELECT envelope_json FROM omnispace_db_snapshots WHERE snapshot_id = ?;",
                (snapshot_id,),
            )
            row = cur.fetchone()
            if row:
                return json.loads(row[0]) if isinstance(row[0], str) else row[0]
        return None

    def list_db_snapshots(self, limit: int = 50) -> List[Dict[str, Any]]:
        rows: List[Any] = []
        if self.backend == "neon_postgresql" and self.pg_pool is not None:
            try:
                with self.pg_pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            SELECT snapshot_id, label, sha256, size_bytes, tenant_count, space_count, created_at
                            FROM omnispace_db_snapshots
                            ORDER BY created_at DESC
                            LIMIT %s;
                            """,
                            (int(limit),),
                        )
                        rows = cur.fetchall()
                    conn.commit()
                return [
                    {
                        "snapshot_id": r[0],
                        "label": r[1],
                        "sha256": r[2],
                        "size_bytes": int(r[3]),
                        "tenant_count": int(r[4]),
                        "space_count": int(r[5]),
                        "created_at": r[6].isoformat() if hasattr(r[6], "isoformat") else str(r[6]),
                        "persistence_backend": "neon_postgresql",
                        "durable_in_db": True,
                    }
                    for r in rows
                ]
            except Exception as exc:
                self._handle_pg_failure("snapshot list", exc)

        with self._sqlite_connect() as conn:
            cur = conn.execute(
                """
                SELECT snapshot_id, label, sha256, size_bytes, tenant_count, space_count, created_at
                FROM omnispace_db_snapshots
                ORDER BY created_at DESC
                LIMIT ?;
                """,
                (int(limit),),
            )
            rows = cur.fetchall()
        return [
            {
                "snapshot_id": r[0],
                "label": r[1],
                "sha256": r[2],
                "size_bytes": int(r[3]),
                "tenant_count": int(r[4]),
                "space_count": int(r[5]),
                "created_at": str(r[6]),
                "persistence_backend": "sqlite",
                "durable_in_db": True,
            }
            for r in rows
        ]
