"""AC4: every timestamp in every response ends with +08:00."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest

from app.timeutil import BEIJING, iso_beijing
from tests.conftest import MONTH, ORG, SITE, month_at

BASE = {"org_id": str(ORG), "site_id": str(SITE), "month": MONTH}


def _walk(node):
    """Yield every (key, string) pair anywhere in a JSON document."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield key, value
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _time_strings(document) -> list[str]:
    return [value for key, value in _walk(document) if key in ("start_at", "end_at")]


def test_detail_times_end_with_plus_08(client, seed):
    row = seed(day=15, hour=9)
    body = client.get(f"/api/site/events/{row.id}").json()
    for key in ("start_at", "end_at"):
        assert body[key].endswith("+08:00"), body[key]
        assert re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}", body[key])


def test_calendar_times_end_with_plus_08(client, seed):
    seed(day=15, hour=9)
    seed(day=16, hour=21)
    body = client.get("/api/site/events", params=BASE).json()
    times = _time_strings(body)
    assert len(times) == 4
    assert all(t.endswith("+08:00") for t in times)


def test_list_times_end_with_plus_08(client, seed):
    seed(day=17, hour=9)
    body = client.get("/api/site/events", params={**BASE, "view": "list"}).json()
    times = _time_strings(body)
    assert len(times) == 2
    assert all(t.endswith("+08:00") for t in times)


def test_utc_stored_values_are_converted_to_beijing(client, seed, engine):
    """A row synced with UTC timestamps is still emitted as +08:00 (converted, not relabelled).

    PostgreSQL keeps the offset (timestamptz); SQLite returns naive wall-clock text, so the
    UTC round trip is asserted on PostgreSQL only and the SQLite decoding rule has its own test.
    """
    if engine.dialect.name != "postgresql":
        pytest.skip("SQLite stores naive datetimes; see test_naive_stored_values_are_read_as_beijing")
    start_utc = datetime(2032, 3, 1, 1, 30, tzinfo=timezone.utc)
    row = seed(month=month_at(12), start_at_override=start_utc, end_at_override=start_utc + timedelta(hours=1))
    body = client.get(f"/api/site/events/{row.id}").json()
    assert body["start_at"] == "2032-03-01T09:30:00+08:00"
    assert body["end_at"] == "2032-03-01T10:30:00+08:00"


def test_naive_stored_values_are_read_as_beijing(client, seed, engine):
    """SQLite returns naive datetimes; they are interpreted as Beijing wall-clock time.

    Only SQLite hands back naive values: PostgreSQL timestamptz always returns an aware value in the
    server session time zone, so on PostgreSQL this row is a real instant and the offset conversion
    is what test_utc_stored_values_are_converted_to_beijing already asserts.
    """
    if engine.dialect.name != "sqlite":
        pytest.skip("PostgreSQL timestamptz always returns an aware datetime")
    naive = datetime(2032, 3, 2, 18, 45)
    row = seed(month=month_at(12), start_at_override=naive, end_at_override=naive + timedelta(hours=2))
    body = client.get(f"/api/site/events/{row.id}").json()
    assert body["start_at"] == "2032-03-02T18:45:00+08:00"


def test_iso_beijing_helper():
    assert iso_beijing(datetime(2032, 3, 1, 1, 0, tzinfo=BEIJING)) == "2032-03-01T01:00:00+08:00"
    assert iso_beijing(None) is None