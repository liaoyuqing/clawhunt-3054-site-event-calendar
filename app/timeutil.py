"""Beijing-time (UTC+08:00) helpers shared by the query layer and the schemas."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

# China Standard Time has been a fixed UTC+08:00 offset since 1991 (no DST).
BEIJING = timezone(timedelta(hours=8), name="+08:00")
ISO_SUFFIX = "+08:00"


def to_beijing(value: datetime) -> datetime:
    """Return `value` in the Beijing offset; naive values are taken as already-Beijing."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=BEIJING)
    return value.astimezone(BEIJING)


def iso_beijing(value: datetime | None) -> str | None:
    """ISO 8601 text in Beijing time. Every emitted timestamp ends with +08:00."""
    if value is None:
        return None
    return to_beijing(value).isoformat()


def month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    """[first instant of the month, first instant of the next month) in Beijing time."""
    start = datetime(year, month, 1, tzinfo=BEIJING)
    if month == 12:
        end = datetime(year + 1, 1, 1, tzinfo=BEIJING)
    else:
        end = datetime(year, month + 1, 1, tzinfo=BEIJING)
    return start, end
