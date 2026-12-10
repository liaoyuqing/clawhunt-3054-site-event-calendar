"""AC5b: `event_type` multi-select uses repeated query parameters, nothing else.

FastAPI binds `list[...]` query parameters to the repeated form (`?event_type=a&event_type=b`)
by default; the comma and space forms are rejected rather than silently parsed, and these
tests pin all three behaviours down so a reviewer can read them as machine lines.
"""

from __future__ import annotations

from app.models import EventType
from tests.conftest import MONTH, ORG, SITE

BASE = {"org_id": str(ORG), "site_id": str(SITE), "month": MONTH, "view": "list"}


def _seed_two(db, seed):
    seed(day=2, event_type=EventType.public, title="公开场")
    seed(day=3, event_type=EventType.member_only, title="会员场")


def test_event_type_repeated_param_returns_both(client, seed):
    """`?event_type=public&event_type=member_only` (the only supported form) returns both events."""
    _seed_two(None, seed)
    resp = client.get("/api/site/events", params={**BASE, "event_type": ["public", "member_only"]})
    assert resp.status_code == 200, resp.text
    titles = [item["title"] for item in resp.json()["items"]]
    assert titles == ["公开场", "会员场"]  # start-time ascending
    assert resp.json()["page"]["total"] == 2


def test_event_type_comma_is_422(client, seed):
    """`?event_type=public,member_only` is not split; it is one unknown value and gets 422."""
    _seed_two(None, seed)
    resp = client.get("/api/site/events", params={**BASE, "event_type": "public,member_only"})
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "invalid_parameter"


def test_event_type_space_is_422(client, seed):
    """`?event_type=public%20member_only` is likewise a single unknown value."""
    _seed_two(None, seed)
    resp = client.get("/api/site/events", params={**BASE, "event_type": "public member_only"})
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "invalid_parameter"


def test_event_type_single_value_still_works(client, seed):
    """A single repeated occurrence behaves like a plain scalar filter."""
    _seed_two(None, seed)
    resp = client.get("/api/site/events", params={**BASE, "event_type": "member_only"})
    assert resp.status_code == 200
    assert [item["title"] for item in resp.json()["items"]] == ["会员场"]
