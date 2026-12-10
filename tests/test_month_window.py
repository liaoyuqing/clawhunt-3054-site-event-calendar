"""AC1: `month` defaults to the current month and is limited to current -6 .. +12 (422 outside)."""

from __future__ import annotations

import pytest

from tests.conftest import CURRENT, MONTH, ORG, SITE, month_at

BASE = {"org_id": str(ORG), "site_id": str(SITE)}


def test_month_defaults_to_current_month(client):
    resp = client.get("/api/site/events", params=BASE)
    assert resp.status_code == 200
    assert resp.json()["month"] == MONTH
    assert MONTH == f"{CURRENT.year:04d}-{CURRENT.month:02d}"


@pytest.mark.parametrize("offset", [-6, 12])
def test_boundary_months_are_queryable(client, offset):
    resp = client.get("/api/site/events", params={**BASE, "month": month_at(offset)})
    assert resp.status_code == 200, resp.text
    assert resp.json()["month"] == month_at(offset)


@pytest.mark.parametrize("offset", [-7, 13, -12, 24, -1 - 6, 100])
def test_months_outside_window_return_422_list_view(client, offset):
    resp = client.get("/api/site/events", params={**BASE, "month": month_at(offset), "view": "list"})
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "month_out_of_range"


@pytest.mark.parametrize("offset", [-7, 13])
def test_months_outside_window_return_422_calendar_view(client, offset):
    resp = client.get("/api/site/events", params={**BASE, "month": month_at(offset)})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "month_out_of_range"


@pytest.mark.parametrize("bad", ["2024-13", "2024-00", "202401", "2024-1", "abc", "2024/01"])
def test_malformed_month_returns_422(client, bad):
    resp = client.get("/api/site/events", params={**BASE, "month": bad})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "invalid_month_format"


def test_resolve_month_accepts_boundaries_with_explicit_today():
    """The window is computed relative to the given day, not to the wall clock."""
    from datetime import date

    from app.main import resolve_month

    today = date(2030, 6, 15)
    assert resolve_month("2029-12", today) == "2029-12"  # -6
    assert resolve_month("2031-06", today) == "2031-06"  # +12
    assert resolve_month(None, today) == "2030-06"  # default
    for outside in ("2029-11", "2031-07"):
        with pytest.raises(Exception) as exc:
            resolve_month(outside, today)
        assert getattr(exc.value, "status_code", None) == 422


def test_year_boundary_rollover():
    from datetime import date

    from app.main import resolve_month

    today = date(2030, 1, 31)
    assert resolve_month("2029-07", today) == "2029-07"  # -6 crosses the year boundary
    assert resolve_month("2031-01", today) == "2031-01"  # +12


def test_month_filter_only_returns_that_month(client, seed):
    seed(month=MONTH, day=5)
    seed(month=month_at(-1), day=5)
    resp = client.get("/api/site/events", params={**BASE, "view": "list"})
    body = resp.json()
    assert body["page"]["total"] == 1
