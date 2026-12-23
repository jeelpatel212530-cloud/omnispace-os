"""Alembic migration environment shared by Neon (SaaS), BYOC, and On-Premise Postgres/TimescaleDB."""

from __future__ import annotations

import os
from logging.config import fileConfig

try:
    from alembic import context
    from sqlalchemy import engine_from_config, pool
except ImportError:  # pragma: no cover
    context = None
    engine_from_config = None
    pool = None


def run_migrations_offline() -> None:
    url = os.getenv("DATABASE_URL", "")
    context.configure(url=url, literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    cfg = context.config
    db_url = os.getenv("DATABASE_URL", "").strip()
    if db_url:
        cfg.set_main_option("sqlalchemy.url", db_url)
    connectable = engine_from_config(
        cfg.get_section(cfg.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()


if context is not None:
    if context.config.config_file_name is not None:
        fileConfig(context.config.config_file_name)
    if context.is_offline_mode():
        run_migrations_offline()
    else:
        run_migrations_online()
