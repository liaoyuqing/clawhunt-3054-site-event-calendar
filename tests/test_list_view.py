"""view=list: pagination with page_size default 10 and max 30 (31 -> 422)."""

from __future__ import annotations

from tests.conftest import MONTH, ORG, SITE

BASE = {"org_id": str(ORG), "site_id": str(SITE), "month": MONTH, "view": "list"}


def test_page_size_defaults_to_10(client, seed):
    for day in range(1, 13):
        seed(day=day, hour=8)
    body = client.get("/api/site/events", params=BASE).json()
    assert body["page"]["page_size"] == 10
    assert len(body["items"]) == 10
    assert body["page"]["total"] == 12
    assert body["page"]["total_pages"] == 2


def test_page_size_30_is_accepted(client, seed):
    for day in range(1, 8):
        seed(day=day, hour=8)
    body = client.get("/api/site/events", params={**BASE, "page_size": 30}).json()
    assert body["page"]["page_size"] == 30
    assert len(body["items"]) == 7


def test_page_size_31_is_rejected_with_422(client):
    resp = client.get("/api/site/events", params={**BASE, "page_size": 31})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "page_size_out_of_range"


def test_page_size_zero_is_rejected_with_422(client):
    resp = client.get("/api/site/events", params={**BASE, "page_size": 0})
    assert resp.status_code == 422


def test_page_zero_is_rejected_with_422(client):
    resp = client.get("/api/site/events", params={**BASE, "page": 0})
    assert resp.status_code == 422


def test_list_pages_are_disjoint_and_ordered(client, seed):
    for day in range(1, 26):
        seed(day=day, hour=9)
    first = client.get("/api/site/events", params={**BASE, "page_size": 10}).json()
    second = client.get("/api/site/events", params={**BASE, "page_size": 10, "page": 2}).json()
    third = client.get("/api/site/events", params={**BASE, "page_size": 10, "page": 3}).json()
    ids = [i["id"] for page in (first, second, third) for i in page["items"]]
    assert len(ids) == 25 == len(set(ids))
    starts = [i["start_at"] for page in (first, second, third) for i in page["items"]]
    assert starts == sorted(starts)
    assert len(third["items"]) == 5
    assert client.get("/api/site/events", params={**BASE, "page_size": 10, "page": 4}).json()["items"] == []


def test_event_type_can_be_selected_multiple_times(client, seed):
    from app.models import EventType

    seed(day=2, event_type=EventType.public, title="公开")
    seed(day=3, event_type=EventType.member_only, title="会员")
    both = client.get("/api/site/events", params={**BASE, "event_type": ["public", "member_only"]}).json()
    assert [i["title"] for i in both["items"]] == ["公开", "会员"]  # ordered by start time

    only_member = client.get("/api/site/events", params={**BASE, "event_type": "member_only"}).json()
    assert [i["title"] for i in only_member["items"]] == ["会员"]

    only_public = client.get("/api/site/events", params={**BASE, "event_type": "public"}).json()
    assert [i["title"] for i in only_public["items"]] == ["公开"]


def test_unknown_event_type_is_rejected(client):
    resp = client.get("/api/site/events", params={**BASE, "event_type": "closed_door"})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "invalid_parameter"


def test_industry_tag_filter(client, seed):
    seed(day=4, industry_tags=["ai", "biotech"], title="AI")
    seed(day=5, industry_tags=["fintech"], title="金融")
    body = client.get("/api/site/events", params={**BASE, "industry_tag": "ai"}).json()
    assert [i["title"] for i in body["items"]] == ["AI"]
    assert body["items"][0]["industry_tags"] == ["ai", "biotech"]
    empty = client.get("/api/site/events", params={**BASE, "industry_tag": "energy"}).json()
    assert empty["page"]["total"] == 0


def test_filters_combine(client, seed):
    from app.models import EventType

    seed(day=6, event_type=EventType.member_only, industry_tags=["ai"], title="命中")
    seed(day=6, event_type=EventType.public, industry_tags=["ai"], title="类型不符")
    seed(day=6, event_type=EventType.member_only, industry_tags=["energy"], title="标签不符")
    body = client.get(
        "/api/site/events",
        params={**BASE, "event_type": "member_only", "industry_tag": "ai"},
    ).json()
    assert [i["title"] for i in body["items"]] == ["命中"]


def test_list_view_shape_has_no_case_detail(client, seed):
    seed(day=7)
    item = client.get("/api/site/events", params=BASE).json()["items"][0]
    assert set(item) == {
        "id", "title", "start_at", "end_at", "venue_name",
        "event_type", "industry_tags", "capacity_status",
    }