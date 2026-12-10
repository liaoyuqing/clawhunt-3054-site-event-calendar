"""Alembic environment: URL and metadata come from the application, never from alembic.ini."""

from __future__ import annotations

import argparse
import sys
from logging.config import fileConfig
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from alembic import context
from sqlalchemy import create_engine, pool
from sqlalchemy.engine import make_url

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import database_url  # noqa: E402
from app.db import Base  # noqa: E402
from app import models  # noqa: E402,F401  (registers site_event_view on Base.metadata)

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _x_argument(name: str) -> str | None:
    """Read `alembic -x name=value` without depending on the CLI context during tests."""
    opts = getattr(config, "cmd_opts", None)
    if opts is None:
        return None
    for item in getattr(opts, "x", None) or []:
        key, _, value = item.partition("=")
        if key == name:
            return value
    return None


def _url() -> str:
    """Prefer -x db_url=..., then SITE_EVENT_DATABASE_URL, then the local SQLite default."""
    return _x_argument("db_url") or database_url()


def _engine(url: str):
    """Build the engine, keeping a search_path passed as a connection option on every connection."""
    parsed = make_url(url)
    options = parse_qs(urlsplit(str(parsed)).query).get("options", [])
    kwargs: dict = {"poolclass": pool.NullPool}
    if options:
        kwargs["connect_args"] = {"options": options[0]}
    return create_engine(parsed, **kwargs)


def run_migrations_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = _engine(_url())
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()