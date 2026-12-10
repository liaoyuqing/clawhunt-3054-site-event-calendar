"""Query layer over site_event_view: filters, month window, calendar grouping and pagination."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import String, and_, cast, false, func, or_, select
from sqlalchemy.orm import Session

from app.models import LISTED_EVENT_TYPES, CapacityStatus, EventType, SiteEventView
from app.schemas import sort_key
from app.timeutil import BEIJING, month_bounds

# PostgreSQL renders jsonb as `["ai", "fintech"]`, SQLite renders it compactly as `["ai","fintech"]`.
# Matching the quoted tag keeps `ai` from also matching `aiot`.


@dataclass(frozen=True)
class EventFilters:
    # `None` means single-tenant mode: the column filter is skipped instead of demanding a value.
    org_id: uuid.UUID | None
    site_id: uuid.UUID | None
    month: str
    event_types: tuple[EventType, ...] = ()
    industry_tag: str | None = None


def _event_types(values: list[str] | tuple[str, ...] | None) -> tuple[EventType, ...]:
    """Normalise the repeated event_type parameter into an ordered tuple of enum members."""
    if not values:
        return ()
    seen: list[EventType] = []
    for raw in values:
        # `?event_type=public,member_only` and `?event_type=public&event_type=member_only` both work.
        for part in str(raw).split(","):
            token = part.strip()
            # An empty or unknown piece raises like any other bad filter instead of matching nothing.
            member = EventType(token)
            if member not in seen:
                seen.append(member)
    return tuple(seen)


def _tag_patterns(tag: str) -> list[str]:
    """One LIKE pattern per array position that holds the tag as a whole, quoted element."""
    # Both serialisations quote every element: PostgreSQL jsonb renders `["ai", "fintech"]`, the SQLite
    # JSON column renders `["ai","fintech"]`. Requiring the surrounding quotes keeps `ai` away from
    # `aiot`, which a bare `%ai%` would catch. The three patterns cover an element in first
    # (`["ai",`), middle (`,"ai",`) and last (`,"ai"]`) position.
    # `\ % _` are LIKE metacharacters, so they are escaped and every pattern is compiled with an
    # explicit `ESCAPE '\'` by `_stmt`. A literal backslash needs four backslashes here: JSON renders
    # one `\` as the two characters `\\`, and each of those is itself escaped for LIKE.
    escaped = tag.replace("\\", "\\\\\\\\").replace("%", "\\%").replace("_", "\\_")
    return ['["' + escaped + '"%', '%"' + escaped + '",%', '%"' + escaped + '"]%']


def capacity_status_of(event: SiteEventView, now: datetime | None = None) -> CapacityStatus:
    """Live capacity state: an event whose end time has passed is always `ended`."""
    moment = now or datetime.now(tz=BEIJING)
    end_at = event.end_at
    if end_at.tzinfo is None:
        end_at = end_at.replace(tzinfo=BEIJING)
    if end_at <= moment:
        return CapacityStatus.ended
    return event.capacity_status


def _stmt(filters: EventFilters):
    year, month_no = (int(p) for p in filters.month.split("-"))
    month_start, month_end = month_bounds(year, month_no)
    stmt = select(SiteEventView).where(
        SiteEventView.deleted_at.is_(None),
        SiteEventView.start_at >= month_start,
        SiteEventView.start_at < month_end,
        # Closed-door rows are stored but never listed, whatever the caller asks for.
        SiteEventView.event_type.in_(list(LISTED_EVENT_TYPES)),
    )
    if filters.org_id is not None:
        stmt = stmt.where(SiteEventView.org_id == filters.org_id)
    if filters.site_id is not None:
        stmt = stmt.where(SiteEventView.site_id == filters.site_id)
    if filters.event_types:
        # `closed_door` is a legal filter value but still never lists rows; asking for nothing else
        # must match nothing, not fall back to "no type filter at all".
        listed = tuple(t for t in filters.event_types if t in LISTED_EVENT_TYPES)
        stmt = stmt.where(SiteEventView.event_type.in_(list(listed)) if listed else false())
    if filters.industry_tag:
        # Rendered JSON text, lower-cased once so the tag compares case-insensitively.
        tag_text = func.lower(cast(SiteEventView.industry_tags, String))
        stmt = stmt.where(
            or_(*[tag_text.like(pattern, escape="\\") for pattern in _tag_patterns(filters.industry_tag)])
        )
    return stmt


def _filters(org_id, site_id, month, event_types, industry_tag) -> EventFilters:
    return EventFilters(
        org_id=org_id,
        site_id=site_id,
        month=month,
        event_types=_event_types(event_types),
        industry_tag=(industry_tag or "").strip().lower() or None,
    )


def query_events(
    session: Session,
    *,
    org_id: uuid.UUID | None,
    site_id: uuid.UUID | None,
    month: str,
    event_types: list[str] | tuple[str, ...] | None = None,
    industry_tag: str | None = None,
    page: int = 1,
    page_size: int = 10,
    now: datetime | None = None,
) -> tuple[list[SiteEventView], int]:
    """Return (rows of the requested page, total row count). Rows are start-time ascending."""
    base = _stmt(_filters(org_id, site_id, month, event_types, industry_tag))
    total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = session.scalars(
        base.order_by(SiteEventView.start_at.asc(), SiteEventView.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return list(rows), int(total)


def query_all(
    session: Session,
    *,
    org_id: uuid.UUID | None,
    site_id: uuid.UUID | None,
    month: str,
    event_types: list[str] | tuple[str, ...] | None = None,
    industry_tag: str | None = None,
) -> list[SiteEventView]:
    """Every matching row of the month, start-time ascending (calendar view)."""
    base = _stmt(_filters(org_id, site_id, month, event_types, industry_tag))
    return list(session.scalars(base.order_by(SiteEventView.start_at.asc(), SiteEventView.id.asc())).all())


def group_by_date(rows: list[SiteEventView]) -> dict[str, list[SiteEventView]]:
    """Group events by their Beijing calendar date; every group keeps start-time order."""
    groups: dict[str, list[SiteEventView]] = {}
    for row in rows:
        start = row.start_at if row.start_at.tzinfo else row.start_at.replace(tzinfo=BEIJING)
        key = start.astimezone(BEIJING).date().isoformat()
        groups.setdefault(key, []).append(row)
    for key in groups:
        groups[key].sort(key=sort_key)
    return dict(sorted(groups.items()))


def get_event(
    session: Session,
    event_pk: str,
    org_id: uuid.UUID | None = None,
    site_id: uuid.UUID | None = None,
) -> SiteEventView | None:
    """Fetch one live read-model row of the requested tenant; malformed ids behave like a missing row.

    The tenant ids are optional so the help of an unconfigured deployment still resolves; when given,
    a row of another tenant is reported exactly like an unknown id (no existence oracle).
    """
    try:
        pk = uuid.UUID(event_pk)
    except (ValueError, AttributeError, TypeError):
        return None
    stmt = select(SiteEventView).where(SiteEventView.id == pk, SiteEventView.deleted_at.is_(None))
    if org_id is not None:
        stmt = stmt.where(SiteEventView.org_id == org_id)
    if site_id is not None:
        stmt = stmt.where(SiteEventView.site_id == site_id)
    return session.scalar(stmt)


def default_month(today: date) -> str:
    """Current month in Beijing time as YYYY-MM."""
    return f"{today.year:04d}-{today.month:02d}"
