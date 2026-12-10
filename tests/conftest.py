"""Shared fixtures: a disposable schema per test run, seeded read-model rows and an HTTP client."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.main import create_app
from app.models import CapacityStatus, EventType, SiteEventView
from app.timeutil import BEIJING

# contract_month keeps the -6..+12 window meaningful whenever the suite runs
# (the current month shifts over time, so fixtures are never pinned to a date literal).
CURRENT = datetime.now(tz=BEIJING)
MONTH = f"{CURRENT.year:04d}-{CURRENT.month:02d}"


def month_at(offset: int) -> str:
    """YYYY-MM for the month `offset` months away from the current month."""
    index = CURRENT.year * 12 + (CURRENT.month - 1) + offset
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


ORG = uuid.UUID("3f1c9b1e-0000-4000-8000-000000000001")
SITE = uuid.UUID("3f1c9b1e-0000-4000-8000-000000000002")
OTHER_SITE = uuid.UUID("3f1c9b1e-0000-4000-8000-000000000003")
OTHER_ORG = uuid.UUID("3f1c9b1e-0000-4000-8000-000000000004")


@pytest.fixture(scope="session")
def engine():
    url = os.environ.get("SITE_EVENT_TEST_DATABASE_URL", "sqlite+pysqlite:///:memory:")
    # A static file keeps the in-memory SQLite database alive across connections.
    if url.startswith("sqlite") and ":memory:" in url:
        url = "sqlite+pysqlite:///file:site_event_tests?mode=memory&cache=shared&uri=true"
    if url.startswith("sqlite"):
        kwargs = {"connect_args": {"check_same_thread": False}}
    else:
        # Keep a search_path passed as a connection option on every pooled connection.
        from urllib.parse import parse_qs, urlsplit

        query = parse_qs(urlsplit(url).query)
        kwargs = {"pool_pre_ping": True}
        if "options" in query:
            kwargs["connect_args"] = {"options": query["options"][0]}
    eng = create_engine(url, **kwargs)
    if eng.dialect.name == "postgresql":
        # One schema per pytest process, so two test runs can share one database without
        # dropping each other's tables half way through. The name is fixed when
        # SITE_EVENT_TEST_SCHEMA is set; otherwise it is unique per process and removed at the end.
        schema = os.environ.get("SITE_EVENT_TEST_SCHEMA") or (
            "site_event_test_" + (os.environ.get("PYTEST_XDIST_WORKER") or uuid.uuid4().hex[:8])
        )
        with eng.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        scoped = dict(kwargs)
        scoped["connect_args"] = {**kwargs.get("connect_args", {}), "options": f"-csearch_path={schema}"}
        eng = create_engine(url.split("?")[0], **scoped)
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)
    if eng.dialect.name == "postgresql" and not os.environ.get("SITE_EVENT_TEST_SCHEMA"):
        with eng.begin() as conn:  # connect_args keeps the per-process search_path on this connection
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
    eng.dispose()




def _row(**kw) -> SiteEventView:
    now = datetime.now(tz=BEIJING)
    year, month = (int(p) for p in kw["month"].split("-"))
    defaults = dict(
        org_id=ORG,
        site_id=SITE,
        created_at=now,
        updated_at=now,
        synced_at=now,
        venue_label="临江厅",
        summary="示例摘要",
        industry_tags=["ai"],
        capacity_status=CapacityStatus.open,
        signup_note="小程序报名",
        mini_program_code_url="https://cdn.example.test/qr/demo.png",
    )
    defaults.update(kw)
    start = kw.get("start_at_override") or datetime(
        year, month, kw.get("day", 1), kw.get("hour", 10), kw.get("minute", 0), tzinfo=BEIJING
    )
    defaults["start_at"] = start
    defaults["end_at"] = kw.get("end_at_override") or start + timedelta(hours=kw.get("hours", 2))
    for key in ("month", "hour", "minute", "hours", "day", "start_at_override", "end_at_override"):
        defaults.pop(key, None)
    defaults.setdefault("event_id", "evt-" + uuid.uuid4().hex[:8])
    defaults.setdefault("title", "活动" + uuid.uuid4().hex[:4])
    defaults.setdefault("event_type", EventType.public)
    return SiteEventView(**defaults)



@pytest.fixture(scope="session")
def session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


@pytest.fixture()
def db(session_factory):
    """Clean slate for every test: wipe site_event_view before and after."""
    session = session_factory()
    session.query(SiteEventView).delete()
    session.commit()
    try:
        yield session
    finally:
        session.rollback()
        session.query(SiteEventView).delete()
        session.commit()
        session.close()


@pytest.fixture()
def client(engine, session_factory, db):
    """HTTP client whose deployment is pinned to the ORG / SITE tenant (as production would be)."""
    app = create_app(engine=engine, session_factory=session_factory)
    app.state.tenant = (str(ORG), str(SITE))
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def make_client(engine, session_factory, db):
    """Build an extra client for a specific deployment configuration (env-style tenant tuple)."""

    def _make(tenant, single_tenant_reads: bool = False):
        app = create_app(engine=engine, session_factory=session_factory)
        app.state.tenant = tenant
        app.state.single_tenant_reads = single_tenant_reads
        return TestClient(app)

    return _make


@pytest.fixture()
def seed(db):
    """Insert one event and return it; `seed(**overrides)` customises columns."""

    def _seed(**kw):
        kw.setdefault("month", MONTH)
        row = _row(**kw)
        db.add(row)
        db.commit()
        return row

    return _seed