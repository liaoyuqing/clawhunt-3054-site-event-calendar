"""Alembic: upgrade creates the read model, downgrade removes it, metadata matches the migration."""

from __future__ import annotations

import uuid
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import Enum, inspect
from sqlalchemy.exc import DBAPIError

from app.db import Base
from app.models import SiteEventView  # noqa: F401  (registers the table)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _config(url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.cmd_opts = __import__("argparse").Namespace(x=[f"db_url={url}"])
    return cfg


def test_upgrade_downgrade_roundtrip(tmp_path):
    url = f"sqlite+pysqlite:///{(tmp_path / 'migrate.db').as_posix()}"
    cfg = _config(url)
    command.upgrade(cfg, "head")
    engine = sa.create_engine(url)
    inspector = inspect(engine)
    assert "site_event_view" in inspector.get_table_names()
    columns = {c["name"] for c in inspector.get_columns("site_event_view")}
    expected = {c.name for c in SiteEventView.__table__.columns}
    assert columns == expected
    assert len(columns) == 20
    indexes = {i["name"] for i in inspector.get_indexes("site_event_view")}
    assert {"ix_site_event_view_month", "ix_site_event_view_type"} <= indexes
    command.downgrade(cfg, "base")
    assert "site_event_view" not in inspect(engine).get_table_names()
    engine.dispose()


def test_migration_accepts_the_three_event_types(tmp_path):
    """The migrated table stores all three event types and still rejects anything else."""
    url = f"sqlite+pysqlite:///{(tmp_path / 'guard.db').as_posix()}"
    cfg = _config(url)
    command.upgrade(cfg, "head")
    engine = sa.create_engine(url)
    insert = sa.text(
        "INSERT INTO site_event_view (id, org_id, site_id, created_at, updated_at, event_id, "
        "title, start_at, end_at, venue_label, event_type, industry_tags, capacity_status, synced_at) "
        "VALUES (:id, 'o', 'o', :now, :now, :ev, 't', :now, :now, 'v', :et, '[]', 'open', :now)"
    )
    for index, event_type in enumerate(("public", "member_only", "closed_door")):
        with engine.begin() as conn:
            conn.execute(insert, {"id": uuid.uuid4().hex, "now": "2032-03-01 10:00:00",
                                  "ev": f"e{index}", "et": event_type})
    with engine.begin() as conn:
        with __import__("pytest").raises(DBAPIError):
            conn.execute(insert, {"id": uuid.uuid4().hex, "now": "2032-03-01 10:00:00",
                                  "ev": "e9", "et": "internal_board"})
    engine.dispose()


def test_migration_matches_orm_metadata(tmp_path):
    url = f"sqlite+pysqlite:///{(tmp_path / 'diff.db').as_posix()}"
    cfg = _config(url)
    command.upgrade(cfg, "head")
    engine = sa.create_engine(url)
    migrated = {c["name"]: c["type"] for c in inspect(engine).get_columns("site_event_view")}
    orm = {c.name: c.type for c in SiteEventView.__table__.columns}
    assert set(migrated) == set(orm)
    # Compare storage classes: the migration maps Enum -> VARCHAR(16) (rendered as VARCHAR on SQLite).
    families = {
        sa.Uuid: "uuid",
        sa.String: "string",
        sa.Text: "text",
        sa.JSON: "json",
        sa.DateTime: "datetime",
    }

    def family(column_type):
        # Reflected SQLite types are generic VARCHAR/CHAR; check the specific classes first.
        if isinstance(column_type, sa.Uuid):
            return "uuid"
        if isinstance(column_type, (sa.CHAR, sa.String)) and isinstance(column_type, sa.CHAR):
            return "uuid"  # Uuid() renders as CHAR(32) on SQLite
        for base, label in families.items():
            if isinstance(column_type, base):
                return label
        return type(column_type).__name__

    for name in orm:
        assert family(migrated[name]) == family(orm[name]), name
    engine.dispose()