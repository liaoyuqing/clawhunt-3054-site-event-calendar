"""AC2: view=calendar groups by date and orders each day by start time."""

from __future__ import annotations

from tests.conftest import MONTH, ORG, SITE

BASE = {"org_id": str(ORG), "site_id": str(SITE), "month": MONTH}


def test_calendar_groups_same_day_and_sorts_by_start_time(client, seed):
    seed(day=12, hour=19, title="午后论坛")
    seed(day=12, hour=9, title="晨间对接")
    seed(day=12, hour=14, title="午间沙龙")
    seed(day=20, hour=10, title="月末路演")

    body = client.get("/api/site/events", params={**BASE, "view": "calendar"}).json()

    keys = list(body["dates"].keys())
    day_key = f"{MONTH}-12"
    assert keys == [f"{MONTH}-12", f"{MONTH}-20"]
    titles = [item["title"] for item in body["dates"][day_key]]
    assert titles == ["晨间对接", "午间沙龙", "午后论坛"]
    starts = [item["start_at"] for item in body["dates"][day_key]]
    assert starts == sorted(starts)
    assert body["total"] == 4
    assert body["view"] == "calendar"


def test_calendar_date_keys_are_beijing_dates(client, seed):
    seed(day=3, hour=23, title="深夜场")  # 23:00 +08:00 stays on day 3
    body = client.get("/api/site/events", params=BASE).json()
    assert list(body["dates"]) == [f"{MONTH}-03"]
    assert body["dates"][f"{MONTH}-03"][0]["start_at"].endswith("+08:00")


def test_calendar_empty_month_returns_empty_map(client):
    body = client.get("/api/site/events", params=BASE).json()
    assert body["dates"] == {}
    assert body["total"] == 0


def test_calendar_ignores_pagination(client, seed):
    for day in range(1, 16):
        seed(day=day, hour=10)
    body = client.get("/api/site/events", params={**BASE, "page": 2, "page_size": 5}).json()
    assert body["total"] == 15
    assert sum(len(v) for v in body["dates"].values()) == 15


def test_calendar_excludes_soft_deleted_and_other_sites(client, seed):
    from datetime import datetime

    from app.timeutil import BEIJING
    from tests.conftest import OTHER_SITE

    seed(day=8, title="有效")
    seed(day=8, title="已删除", deleted_at=datetime.now(tz=BEIJING))
    seed(day=8, title="邻站", site_id=OTHER_SITE)
    body = client.get("/api/site/events", params=BASE).json()
    titles = [item["title"] for items in body["dates"].values() for item in items]
    assert titles == ["有效"]


def test_calendar_same_start_time_is_stable(client, seed):
    seed(day=9, hour=10, title="甲")
    seed(day=9, hour=10, title="乙")
    first = client.get("/api/site/events", params=BASE).json()["dates"]
    again = client.get("/api/site/events", params=BASE).json()["dates"]
    assert [i["id"] for i in first[f"{MONTH}-09"]] == [i["id"] for i in again[f"{MONTH}-09"]]
