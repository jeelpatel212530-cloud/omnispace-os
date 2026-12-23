"""0001_initial_rls_and_normalized_tables

Unified, idempotent PostgreSQL + TimescaleDB + Row-Level Security schema migration
applied identically to Neon (SaaS), BYOC, and air-gapped On-Premise databases.

Revision ID: 0001_initial_rls_normalized
Revises:
Create Date: 2026-12-23
"""

from __future__ import annotations

from pathlib import Path

revision = "0001_initial_rls_normalized"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA_SQL_PATH = Path(__file__).resolve().parents[2] / "omnispace_neon_schema.sql"


def get_upgrade_sql() -> str:
    return SCHEMA_SQL_PATH.read_text(encoding="utf-8")


def upgrade() -> None:
    from alembic import op  # type: ignore

    op.execute(get_upgrade_sql())


def downgrade() -> None:
    from alembic import op  # type: ignore

    op.execute(
        """
        DROP TABLE IF EXISTS public.scheduler_leases CASCADE;
        DROP TABLE IF EXISTS public.idempotency_keys CASCADE;
        DROP TABLE IF EXISTS public.kiosk_checkins CASCADE;
        DROP TABLE IF EXISTS public.space_live_state CASCADE;
        DROP TABLE IF EXISTS identity.role_switch_state CASCADE;
        DROP TABLE IF EXISTS identity.kiosk_device_tokens CASCADE;
        """
    )
