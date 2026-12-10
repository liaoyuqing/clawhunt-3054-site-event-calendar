"""AC5b: `event_type` accepts the repeated form and the standard comma separated form.

Both spellings mean the same thing (`?event_type=a&event_type=b` and `?event_type=a,b`); a value that
is not a stored type - `foo`, an empty value, or a space separated pair - stays a plain 422
`invalid_parameter`, because silently dropping an unknown filter would widen the result set.
`closed_door` is a stored type, so it is accepted and matches nothing (see test_closed_door_404.py).
"""

from __future__ import annotations

from app.models import EventType
from tests.conftest import MONTH, ORG, SITE

BASE = {"org_id": str(ORG), "site_id": str(SITE), "month": MONTH, "view": "list"}


def _seed_two(db, seed):
    seed(day=2, event_type=EventType.public, title="公开场")
    seed(day=3, event_type=EventType.member_only, title="会员场")


def test_event_type_repeated_param_returns_both(client, seed):
    """`?event_type=public&event_type=member_only` returns both events, start-time ascending."""
    _seed_two(None, seed)
    resp = client.get("/api/site/events", params={**BASE, "event_type": ["public", "member_only"]})
    assert resp.status_code == 200, resp.text
    titles = [item["title"] for item in resp.json()["items"]]
    assert titles == ["公开场", "会员场"]
    assert resp.json()["page"]["total"] == 2


def test_event_type_comma_param_returns_both(client, seed):
    """`?event_type=public,member_only` (raw, unencoded comma) is split and returns both."""
    _seed_two(None, seed)
    resp = client.get("/api/site/events?org_id=" + str(ORG) + "&site_id=" + str(SITE)
                      + "&month=" + MONTH + "&view=list&event_type=public,member_only")
    assert resp.status_code == 200, resp.text
    assert [item["title"] for item in resp.json()["items"]] == ["公开场", "会员场"]
    assert resp.json()["page"]["total"] == 2


def test_event_type_comma_and_repeat_match_the_same_rows(client, seed):
    """Comma form and repeated form are interchangeable, in either element order."""
    _seed_two(None, seed)
    comma = client.get("/api/site/events", params={**BASE, "event_type": "member_only,public"})
    repeat = client.get("/api/site/events", params={**BASE, "event_type": ["public", "member_only"]})
    assert comma.status_code == repeat.status_code == 200
    assert comma.json()["items"] == repeat.json()["items"]


def test_event_type_comma_with_unknown_member_is_422(client, seed):
    """`?event_type=public,foo` fails as a whole: the unknown member is not dropped."""
    _seed_two(None, seed)
    resp = client.get("/api/site/events", params={**BASE, "event_type": "public,foo"})
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "invalid_parameter"


def test_event_type_empty_value_is_422(client, seed):
    """`?event_type=` (and a trailing comma) is an empty member, hence 422."""
    _seed_two(None, seed)
    for raw in ("", "public,", ",member_only"):
        resp = client.get("/api/site/events", params={**BASE, "event_type": raw})
        assert resp.status_code == 422, (raw, resp.text)
        assert resp.json()["error"]["code"] == "invalid_parameter"


def test_event_type_space_is_422(client, seed):
    """`?event_type=public member_only` is one unknown value, not a silent pair."""
    _seed_two(None, seed)
    resp = client.get("/api/site/events", params={**BASE, "event_type": "public member_only"})
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "invalid_parameter"


def test_event_type_single_value_still_works(client, seed):
    """A single value behaves like a plain scalar filter."""
    _seed_two(None, seed)
    resp = client.get("/api/site/events", params={**BASE, "event_type": "member_only"})
    assert resp.status_code == 200
    assert [item["title"] for item in resp.json()["items"]] == ["会员场"]
