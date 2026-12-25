#!/usr/bin/env python3
"""
Create or update the database tables (db/schema.sql). The app does this itself at start-up; use this
when the app's database role is not allowed to create tables.

    DATABASE_URL=... python scripts/run_migrations.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.database import Postgres  # noqa: E402


def apply_migrations(database_url: str) -> dict:
    if not database_url:
        return {"status": "skipped_no_database_url"}
    Postgres(database_url, min_size=1, max_size=1, timeout=30).create_tables()
    return {"status": "migrated"}


if __name__ == "__main__":
    print(json.dumps(apply_migrations(os.getenv("DATABASE_URL", "").strip())))
