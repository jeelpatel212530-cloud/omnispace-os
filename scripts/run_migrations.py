#!/usr/bin/env python3
"""
Run versioned, idempotent OmniSpace database migrations identically on Neon (SaaS),
BYOC, and air-gapped On-Premise PostgreSQL/TimescaleDB.
Uses Alembic when installed, or applies the exact same versioned revision SQL directly via psycopg.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from db.migrations.versions import __file__ as _v_init  # noqa: F401


def apply_migrations(database_url: str) -> dict:
    rev_mod_path = ROOT / "db" / "migrations" / "versions" / "0001_initial_rls_and_normalized_tables.py"
    namespace: dict = {}
    exec(rev_mod_path.read_text(encoding="utf-8"), {"__file__": str(rev_mod_path)}, namespace)
    revision = namespace["revision"]
    sql_text = namespace["get_upgrade_sql"]()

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
