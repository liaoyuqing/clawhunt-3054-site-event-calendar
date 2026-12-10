"""Closed-door events have no row in the read model, so their ids are plain 404s. (AC3)

The problem statement lists two orthogonal things: `event_type` is `public` / `member_only`
(`member_only` = a members-only event that the site does show), while a "closed-door" event
is a different, non-syndicated kind that never enters `site_event_view`. These tests pin that
down from both sides: closed-door values are rejected by the storage constraints, and every
`GET /api/site/events/{id}` for an id that has no live row answers 404 - while a `member_only`
row answers 200, proving `member_only` is not what "closed-door" means.
"""

from __future__ import annotations

import uuid
from datetime import datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.timeutil import BEIJING

DETAIL = "/api/site/events/{0}"


def _rows(engine) -> int:
    """Rows currently stored in the read model."""
    with engine.connect() as conn:
        return conn.execute(text("SELECT count(*) FROM site_event_view")).scalar()


def test_closed_door_event_type_cannot_be_stored(engine):
    """No storage path accepts a closed-door row, so no such id can ever exist in the view."""
    before = _rows(engine)
    # SQLite rejects through the table-level CHECK (IntegrityError); PostgreSQL keeps the same rule
    # in the native enum type and answers DataError "invalid input value for enum site_event_type".
    # Either way the database refuses the row, which is what keeps closed-door ids out of the view.
    with pytest.raises(DBAPIError) as excinfo:
        _insert_raw(engine, "closed_door", "open")
    if engine.dialect.name == "sqlite":
        assert isinstance(excinfo.value, IntegrityError)
        assert "site_event_type" in str(excinfo.value) or "CHECK" in str(excinfo.value)
    else:
        assert "site_event_type" in str(excinfo.value)
    # The rejected row never landed: the table size did not move.
    assert _rows(engine) == before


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


def test_never_existing_id_returns_404(client):
    """An id that was never synced (closed-door ids included) is a plain 404 with the error envelope."""
    resp = client.get(DETAIL.format(uuid.uuid4()))
    assert resp.status_code == 404
    assert resp.json() == {"error": {"code": "event_not_found", "message": "event not found"}}


def test_soft_deleted_event_returns_404(client, seed):
    """A row that lost its place in the view (soft delete) answers 404 and disappears from the list too."""
    row = seed(day=9, title="已下架活动", deleted_at=datetime.now(tz=BEIJING))
    resp = client.get(DETAIL.format(row.id))
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "event_not_found"
    listed = client.get("/api/site/events", params={"view": "list", "page_size": 30}).json()["items"]
    assert str(row.id) not in [item["id"] for item in listed]


def test_member_only_event_detail_is_200(client, seed):
    """`member_only` is a members-only event the site does show: its detail is 200, not 404."""
    row = seed(day=12, event_type="member_only", title="会员专享沙龙")
    resp = client.get(DETAIL.format(row.id))
    assert resp.status_code == 200
    body = resp.json()
    assert body["event_type"] == "member_only"
    assert set(body) == {
        "id", "title", "start_at", "end_at", "venue_name", "event_type", "summary",
        "industry_tags", "capacity_status", "signup_note", "mini_program_code_url", "mini_program_link",
    }
    assert body["start_at"].endswith("+08:00")