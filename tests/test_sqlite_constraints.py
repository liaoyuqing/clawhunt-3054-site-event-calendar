"""The SQLite profile enforces the enum columns at the database level, not only in Python.

`app/models.py` declares both enums with `create_constraint=True`, so `Base.metadata.create_all()`
emits table-level CHECK constraints on SQLite (PostgreSQL gets native enum types instead). The
Alembic migration additionally creates CHECK constraints in its SQLite branch. These tests read
the real DDL and then try to write a forbidden value through a raw connection, bypassing the ORM
validation entirely.
"""

from __future__ import annotations

import uuid
from datetime import datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.timeutil import BEIJING

EVENT_TYPE_CHECK = "CHECK (event_type IN ('public', 'member_only'))"
CAPACITY_CHECK = "CHECK (capacity_status IN ('open', 'few_left', 'full', 'ended'))"


def _ddl(engine) -> str:
    """DDL of the read-model table as stored by SQLite."""
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name='site_event_view'")
        ).scalar_one()


def _insert_raw(engine, event_type: str, capacity: str) -> None:
    """Raw INSERT that skips the ORM (and therefore its Python-side validation)."""
    now = datetime.now(tz=BEIJING).isoformat()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO site_event_view (id, org_id, site_id, created_at, created_by, updated_at, "
                "deleted_at, event_id, title, start_at, end_at, venue_label, event_type, summary, "
                "industry_tags, capacity_status, signup_note, mini_program_code_url, mini_program_path, "
                "synced_at) VALUES (:id, :org, :site, :now, NULL, :now, NULL, :ev, 'x', :now, :now, 'v', "
                ":et, NULL, '[]', :cs, NULL, NULL, NULL, :now)"
            ),
            {
                "id": uuid.uuid4().hex, "org": uuid.uuid4().hex, "site": uuid.uuid4().hex,
                "now": now, "ev": "raw-" + uuid.uuid4().hex[:8], "et": event_type, "cs": capacity,
            },
        )


def test_ddl_contains_enum_check_constraints(engine):
    """create_all() emits both table-level CHECK constraints in the SQLite DDL."""
    if engine.dialect.name != 'sqlite':
        pytest.skip('SQLite-only DDL check; PostgreSQL uses native enum types')
    ddl = _ddl(engine)
    assert EVENT_TYPE_CHECK in ddl
    assert CAPACITY_CHECK in ddl


def test_closed_door_event_type_is_rejected_by_the_database(engine):
    """A closed-door type is not storable: the CHECK constraint raises IntegrityError."""
    if engine.dialect.name != 'sqlite':
        pytest.skip('SQLite-only constraint check')
    with pytest.raises(IntegrityError) as excinfo:
        _insert_raw(engine, 'closed_door', 'open')
    assert 'site_event_type' in str(excinfo.value) or 'CHECK' in str(excinfo.value)


def test_unknown_capacity_status_is_rejected_by_the_database(engine):
    """Capacity status is equally constrained at the storage level."""
    if engine.dialect.name != 'sqlite':
        pytest.skip('SQLite-only constraint check')
    with pytest.raises(IntegrityError) as excinfo:
        _insert_raw(engine, 'public', 'almost_full')
    assert 'site_event_capacity' in str(excinfo.value) or 'CHECK' in str(excinfo.value)


def test_valid_raw_row_is_accepted(engine):
    """Control case: a legal row passes, so the failures above are really the constraints."""
    if engine.dialect.name != 'sqlite':
        pytest.skip('SQLite-only constraint check')
    _insert_raw(engine, 'member_only', 'few_left')
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM site_event_view")).scalar() == 1


def test_alembic_migration_adds_the_same_checks_on_sqlite(engine):
    """The migration's SQLite branch creates the CHECK constraints itself (not only create_all())."""
    if engine.dialect.name != 'sqlite':
        pytest.skip('SQLite-only migration check')
    from pathlib import Path

    migration = (
        Path(__file__).resolve().parent.parent / "alembic" / "versions" / "20261210_0001_create_site_event_view.py"
    ).read_text(encoding="utf-8")
    assert "sa.CheckConstraint(\"event_type IN ('public', 'member_only')\"" in migration
    assert "capacity_status IN ('open', 'few_left', 'full', 'ended')" in migration