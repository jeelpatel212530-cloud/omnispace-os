"""One row per record, append-only logs and row-level security.

The tables are described in db/schema.sql, which can be run any number of times; the app runs the same
file at start-up.

Revision ID: 0002_rows
"""

from __future__ import annotations

from pathlib import Path

revision = "0002_rows"
down_revision = "0001_initial_rls_normalized"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from alembic import op

    # The driver's own cursor, because the file has several statements and % signs.
    op.get_bind().connection.cursor().execute((Path(__file__).resolve().parents[2] / "schema.sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    raise NotImplementedError("Going back would delete data. Restore a backup instead (scripts/restore.py).")
