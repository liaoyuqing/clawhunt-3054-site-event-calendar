"""Unit level checks of the query rules (window arithmetic, ordering, status override)."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

from app.models import CapacityStatus
from app.schemas import sort_key
from app.service import capacity_status_of, default_month, group_by_date
from app.timeutil import BEIJING


def test_default_month_uses_beijing_clock():
    assert default_month(date(2032, 3, 31)) == "2032-03"
    assert default_month(date(2032, 1, 1)) == "2032-01"


def test_group_by_date_sorts_within_a_day():
    ids = [uuid.uuid4() for _ in range(3)]
    rows = [
        type("R", (), {"id": ids[0], "start_at": datetime(2032, 3, 5, 18, tzinfo=BEIJING)})(),
        type("R", (), {"id": ids[1], "start_at": datetime(2032, 3, 5, 9, tzinfo=BEIJING)})(),
        type("R", (), {"id": ids[2], "start_at": datetime(2032, 3, 4, 20, tzinfo=BEIJING)})(),
    ]
    groups = group_by_date(rows)
    assert list(groups) == ["2032-03-04", "2032-03-05"]
    assert groups["2032-03-05"] == [rows[1], rows[0]]
    assert sort_key(rows[0])[0].tzinfo is not None


def test_capacity_status_override_needs_passed_end_time():
    now = datetime(2032, 3, 5, 12, tzinfo=BEIJING)
    ended = type("R", (), {"end_at": now - timedelta(minutes=1), "capacity_status": CapacityStatus.open})()
    live = type("R", (), {"end_at": now + timedelta(minutes=1), "capacity_status": CapacityStatus.full})()
    naive = type("R", (), {"end_at": datetime(2032, 3, 5, 11), "capacity_status": CapacityStatus.open})()
    assert capacity_status_of(ended, now) is CapacityStatus.ended
    assert capacity_status_of(live, now) is CapacityStatus.full
    assert capacity_status_of(naive, now) is CapacityStatus.ended
