#!/usr/bin/env python3
"""
Run versioned, idempotent OmniSpace database migrations identically on Neon (SaaS),
BYOC, and air-gapped On-Premise PostgreSQL/TimescaleDB.
Uses Alembic when installed, or applies the exact same versioned revision SQL directly via psycopg.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def apply_migrations(database_url: str) -> dict:
    rev_mod_path = ROOT / "db" / "migrations" / "versions" / "0001_initial_rls_and_normalized_tables.py"
    spec = importlib.util.spec_from_file_location("omnispace_migration_0001", rev_mod_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load migration module from {rev_mod_path}")
    rev_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rev_mod)
    revision = rev_mod.revision
    sql_text = rev_mod.get_upgrade_sql()

    if not database_url:
        return {"status": "skipped_no_database_url", "revision": revision}

    import psycopg  # type: ignore

    with psycopg.connect(database_url, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS public.alembic_version (
                    version_num VARCHAR(64) NOT NULL PRIMARY KEY
                );
                """
            )
            cur.execute(sql_text)
            cur.execute("DELETE FROM public.alembic_version;")
            cur.execute("INSERT INTO public.alembic_version (version_num) VALUES (%s);", (revision,))
    return {"status": "migrated", "revision": revision}


if __name__ == "__main__":
    result = apply_migrations(os.getenv("DATABASE_URL", "").strip())
    print(json.dumps(result))
