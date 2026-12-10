"""GET /api/site/events/{id}: 11 fields, ended capacity status, 404 for unknown/closed-door ids.

Closed-door behaviour (stored, but 404 on the site) is covered in tests/test_closed_door_404.py.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.models import CapacityStatus, EventType
from app.timeutil import BEIJING
from tests.conftest import MONTH, ORG, SITE

DETAIL_FIELDS = [
    "id",
    "title",
    "start_at",
    "end_at",
    "venue_name",
    "event_type",
    "summary",
    "industry_tags",
    "capacity_status",
    "signup_note",
    "mini_program_code_url",
    "mini_program_link",
]


def test_detail_returns_11_business_fields_plus_link(client, seed):
    row = seed(day=10, title="产业对接会", hour=14)
    resp = client.get(f"/api/site/events/{row.id}")
    assert resp.status_code == 200
    body = resp.json()
    assert list(body) == DETAIL_FIELDS
    assert len(body) == 12  # required 11 fields + mini_program_link
    assert body["title"] == "产业对接会"
    assert body["venue_name"] == "临江厅"
    assert body["event_type"] == "public"
    assert body["industry_tags"] == ["ai"]
    assert body["signup_note"] == "小程序报名"
    assert body["mini_program_code_url"].startswith("https://")


def test_mini_program_link_is_null_when_module_provides_none(client, seed, monkeypatch):
    monkeypatch.delenv("MINI_PROGRAM_LINK_BASE", raising=False)
    row = seed(day=11)
    assert client.get(f"/api/site/events/{row.id}").json()["mini_program_link"] is None


def test_mini_program_link_uses_env_base(client, seed, monkeypatch):
    monkeypatch.setenv("MINI_PROGRAM_LINK_BASE", "https://mp.example.test")
    row = seed(day=11)
    body = client.get(f"/api/site/events/{row.id}").json()
    assert body["mini_program_link"] == f"https://mp.example.test/pages/events/detail?event_id={row.event_id}"


def test_finished_event_is_ended_whatever_the_synced_column_says(client, seed):
    now = datetime.now(tz=BEIJING)
    row = seed(
        day=1,
        capacity_status=CapacityStatus.open,
        start_at_override=now - timedelta(days=40),
        end_at_override=now - timedelta(days=40) + timedelta(hours=2),
    )
    body = client.get(f"/api/site/events/{row.id}").json()
    assert body["capacity_status"] == "ended"


def test_finished_event_is_ended_in_calendar_view(client, seed):
    now = datetime.now(tz=BEIJING)
    seed(
        day=2,
        capacity_status=CapacityStatus.full,
        start_at_override=now - timedelta(days=1),
        end_at_override=now - timedelta(hours=1),
    )
    params = {"org_id": str(ORG), "site_id": str(SITE), "month": MONTH}
    cal = client.get("/api/site/events", params=params).json()
    items = [i for group in cal["dates"].values() for i in group]
    assert [i["capacity_status"] for i in items] == ["ended"]


def test_upcoming_event_keeps_synced_capacity_status(client, seed):
    now = datetime.now(tz=BEIJING)
    row = seed(
        day=3,
        capacity_status=CapacityStatus.few_left,
        start_at_override=now + timedelta(days=2),
        end_at_override=now + timedelta(days=2, hours=2),
    )
    assert client.get(f"/api/site/events/{row.id}").json()["capacity_status"] == "few_left"


def test_event_ending_now_is_ended(client, seed):
    now = datetime.now(tz=BEIJING)
    row = seed(
        capacity_status=CapacityStatus.open,
        start_at_override=now - timedelta(hours=3),
        end_at_override=now - timedelta(seconds=1),
    )
    assert client.get(f"/api/site/events/{row.id}").json()["capacity_status"] == "ended"


def test_unknown_id_returns_404(client):
    resp = client.get(f"/api/site/events/{uuid.uuid4()}")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "event_not_found"


def test_malformed_id_returns_404(client):
    assert client.get("/api/site/events/not-a-uuid").status_code == 404


def test_soft_deleted_event_id_returns_404(client, seed):
    row = seed(day=5, deleted_at=datetime.now(tz=BEIJING))
    assert client.get(f"/api/site/events/{row.id}").status_code == 404


def test_member_only_event_detail(client, seed):
    row = seed(day=6, event_type=EventType.member_only)
    assert client.get(f"/api/site/events/{row.id}").json()["event_type"] == "member_only"


def test_finished_event_is_ended_in_calendar_list_and_detail(client, seed):
    """AC13: one finished event, three surfaces - calendar brief, list item and detail all say ended."""
    now = datetime.now(tz=BEIJING)
    row = seed(
        day=7,
        capacity_status=CapacityStatus.open,  # the synced column is stale on purpose
        start_at_override=now - timedelta(hours=6),
        end_at_override=now - timedelta(hours=1),
    )
    calendar = client.get("/api/site/events", params={"view": "calendar"}).json()
    listed = client.get("/api/site/events", params={"view": "list"}).json()
    detail = client.get(f"/api/site/events/{row.id}").json()
    in_calendar = [i for group in calendar["dates"].values() for i in group if i["id"] == str(row.id)]
    in_list = [i for i in listed["items"] if i["id"] == str(row.id)]
    assert [i["capacity_status"] for i in in_calendar] == ["ended"]
    assert [i["capacity_status"] for i in in_list] == ["ended"]
    assert detail["capacity_status"] == "ended"