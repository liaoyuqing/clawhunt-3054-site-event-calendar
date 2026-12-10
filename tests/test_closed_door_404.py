"""Closed-door events: stored in the read model, never exposed on the site. (AC3)

A closed-door event is synced into `site_event_view` (the storage enum has three values:
public / member_only / closed_door) but the public site must never surface it: it is filtered
out of the calendar and the list, its detail id answers the same 404 body as a missing id, and
`event_type=closed_door` is accepted as a filter yet matches nothing. `member_only` is
different - that is a members-only event the site does show.
"""

from __future__ import annotations

import uuid

from app.models import LISTED_EVENT_TYPES, EventType

DETAIL = "/api/site/events/{0}"


def test_closed_door_row_can_be_stored(db, seed):
    """The read model accepts a closed-door row (it is the query layer that hides it)."""
    row = seed(day=3, event_type="closed_door", title="闭门董事会")
    stored = db.get(type(row), row.id)
    assert stored is not None
    assert EventType(stored.event_type) is EventType.closed_door
    assert set(LISTED_EVENT_TYPES) == {EventType.public, EventType.member_only}


def test_closed_door_detail_is_404(client, seed):
    """The stored closed-door id answers 404 with exactly the same body as a never-existing id."""
    row = seed(day=4, event_type="closed_door", title="闭门董事会")
    closed = client.get(DETAIL.format(row.id))
    missing = client.get(DETAIL.format(uuid.uuid4()))
    assert closed.status_code == 404
    assert closed.json() == missing.json()
    assert closed.json()["error"]["code"] == "event_not_found"


def test_closed_door_absent_from_calendar_and_list(client, seed):
    """Calendar and list both drop the row, and it is not counted in either total."""
    seed(day=5, event_type="public", title="公开论坛")
    closed = seed(day=6, event_type="closed_door", title="闭门董事会")
    calendar = client.get("/api/site/events", params={"view": "calendar"}).json()
    listed = client.get("/api/site/events", params={"view": "list", "page_size": 30}).json()
    ids = [item["id"] for group in calendar["dates"].values() for item in group]
    assert str(closed.id) not in ids
    assert str(closed.id) not in [item["id"] for item in listed["items"]]
    assert calendar["total"] == 1
    assert listed["page"]["total"] == 1


def test_closed_door_filter_is_accepted_but_empty(client, seed):
    """`?event_type=closed_door` is a legal value that never lists a row (200, empty page)."""
    seed(day=7, event_type="public", title="公开论坛")
    seed(day=8, event_type="closed_door", title="闭门董事会")
    listed = client.get("/api/site/events", params={"view": "list", "event_type": "closed_door"})
    assert listed.status_code == 200, listed.text
    assert listed.json()["items"] == []
    assert listed.json()["page"]["total"] == 0
    calendar = client.get("/api/site/events", params={"view": "calendar", "event_type": "closed_door"})
    assert calendar.status_code == 200
    assert calendar.json()["dates"] == {}
    assert calendar.json()["total"] == 0


def test_public_plus_closed_door_lists_only_the_public_rows(client, seed):
    """`closed_door` is dropped from the whitelist; the rest of the pair still filters."""
    seed(day=9, event_type="public", title="公开一号")
    seed(day=10, event_type="public", title="公开二号")
    seed(day=11, event_type="closed_door", title="闭门董事会")
    resp = client.get("/api/site/events", params={"view": "list", "event_type": "public,closed_door"})
    assert resp.status_code == 200, resp.text
    assert [item["title"] for item in resp.json()["items"]] == ["公开一号", "公开二号"]
    assert resp.json()["page"]["total"] == 2


def test_unknown_event_type_is_still_422(client):
    """A value outside the three stored types is still a bad filter, not an empty page."""
    resp = client.get("/api/site/events", params={"event_type": "secret_gala"})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "invalid_parameter"


def test_member_only_detail_is_200(client, seed):
    """`member_only` is not closed-door: its detail is 200 with the 12 contract keys."""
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
