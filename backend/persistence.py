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
from typing import Any, Dict, List, Optional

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
    "emergency_access_grants",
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
        self.save_tenant_vault_partitions(store)

    def ensure_tenant_isolated_db(self, tenant_id: str) -> Path:
        """Create a physically isolated per-tenant SQLite vault DB for local/on-prem isolation."""
        safe_tid = "".join(c if (c.isalnum() or c in ("-", "_")) else "_" for c in tenant_id)
        tenants_dir = self.sqlite_path.parent / "tenants"
        tenants_dir.mkdir(parents=True, exist_ok=True)
        db_path = tenants_dir / f"{safe_tid}.db"
        with sqlite3.connect(str(db_path)) as conn:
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
                with sqlite3.connect(str(db_path)) as conn:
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

    # ------------------------------------------------------------------
    # Durable User & Institutional RBAC Directory (Neon PG + SQLite)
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
        if self.backend == "neon_postgresql" and psycopg is not None:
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
                with psycopg.connect(self.database_url, autocommit=True) as conn:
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
                return
            except Exception as exc:
                self.last_error = f"Neon user upsert failed ({exc}); fell back to SQLite."
                self.backend = "sqlite"
                self._init_backend()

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
        with sqlite3.connect(str(self.sqlite_path)) as conn:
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
        if self.backend == "neon_postgresql" and psycopg is not None:
            try:
                with psycopg.connect(self.database_url, autocommit=True) as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT email, sub, name, picture, tenant_id, role, provider, last_login_at, show_role_publicly FROM omnispace_users WHERE email = %s;",
                            (norm,),
                        )
                        row = cur.fetchone()
                        return self._row_to_user(row) if row else None
            except Exception as exc:
                self.last_error = f"Neon user read failed ({exc}); fell back to SQLite."
                self.backend = "sqlite"
                self._init_backend()

        with sqlite3.connect(str(self.sqlite_path)) as conn:
            cur = conn.execute(
                "SELECT email, sub, name, picture, tenant_id, role, provider, last_login_at, show_role_publicly FROM omnispace_users WHERE email = ?;",
                (norm,),
            )
            row = cur.fetchone()
            return self._row_to_user(row) if row else None

    def list_users(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.backend == "neon_postgresql" and psycopg is not None:
            try:
                with psycopg.connect(self.database_url, autocommit=True) as conn:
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
                        return [self._row_to_user(r) for r in cur.fetchall()]
            except Exception as exc:
                self.last_error = f"Neon user list failed ({exc}); fell back to SQLite."
                self.backend = "sqlite"
                self._init_backend()

        with sqlite3.connect(str(self.sqlite_path)) as conn:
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

    def update_user_visibility(self, email: str, show_role_publicly: bool) -> Optional[Dict[str, Any]]:
        user = self.get_user(email)
        if not user:
            return None
        user["show_role_publicly"] = bool(show_role_publicly)
        self.upsert_user(user)
        return user

    # ------------------------------------------------------------------
    # Stage 6: Durable JWT Revocation List (Neon PG + SQLite)
    # ------------------------------------------------------------------
    def revoke_token(self, jti: str, exp: int, reason: str = "logout") -> None:
        if not jti:
            return
        if self.backend == "neon_postgresql" and psycopg is not None:
            try:
                with psycopg.connect(self.database_url, autocommit=True) as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO omnispace_revoked_tokens (jti, exp, reason, revoked_at)
                            VALUES (%s, %s, %s, NOW())
                            ON CONFLICT (jti) DO UPDATE SET reason = EXCLUDED.reason, revoked_at = NOW();
                            """,
                            (jti, int(exp), reason),
                        )
                return
            except Exception as exc:
                self.last_error = f"Neon revoke write failed ({exc}); fell back to SQLite."
                self.backend = "sqlite"
                self._init_backend()

        with sqlite3.connect(str(self.sqlite_path)) as conn:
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
        if self.backend == "neon_postgresql" and psycopg is not None:
            try:
                with psycopg.connect(self.database_url, autocommit=True) as conn:
                    with conn.cursor() as cur:
                        cur.execute("SELECT 1 FROM omnispace_revoked_tokens WHERE jti = %s;", (jti,))
                        return cur.fetchone() is not None
            except Exception as exc:
                self.last_error = f"Neon revoke check failed ({exc}); fell back to SQLite."
                self.backend = "sqlite"
                self._init_backend()

        with sqlite3.connect(str(self.sqlite_path)) as conn:
            cur = conn.execute("SELECT 1 FROM omnispace_revoked_tokens WHERE jti = ?;", (jti,))
            return cur.fetchone() is not None

    # ------------------------------------------------------------------
    # Stage 6: Durable DB Backup Snapshots (Survives Render Redeploys)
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

        if self.backend == "neon_postgresql" and psycopg is not None:
            try:
                with psycopg.connect(self.database_url, autocommit=True) as conn:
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
                return {"storage": "neon_postgresql", "size_bytes": size_bytes}
            except Exception as exc:
                self.last_error = f"Neon snapshot write failed ({exc}); fell back to SQLite."
                self.backend = "sqlite"
                self._init_backend()

        with sqlite3.connect(str(self.sqlite_path)) as conn:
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
        if self.backend == "neon_postgresql" and psycopg is not None:
            try:
                with psycopg.connect(self.database_url, autocommit=True) as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT envelope_json FROM omnispace_db_snapshots WHERE snapshot_id = %s;",
                            (snapshot_id,),
                        )
                        row = cur.fetchone()
                        if row:
                            raw = row[0]
                            return json.loads(raw) if isinstance(raw, str) else raw
                return None
            except Exception as exc:
                self.last_error = f"Neon snapshot read failed ({exc}); fell back to SQLite."
                self.backend = "sqlite"
                self._init_backend()

        with sqlite3.connect(str(self.sqlite_path)) as conn:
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
        if self.backend == "neon_postgresql" and psycopg is not None:
            try:
                with psycopg.connect(self.database_url, autocommit=True) as conn:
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
                self.last_error = f"Neon snapshot list failed ({exc}); fell back to SQLite."
                self.backend = "sqlite"
                self._init_backend()

        with sqlite3.connect(str(self.sqlite_path)) as conn:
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
