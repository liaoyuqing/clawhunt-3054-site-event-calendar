"""Pydantic schemas: month window rule, envelope models, event detail and calendar/list payloads."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Literal

from pydantic import AliasChoices, BaseModel, Field, field_serializer

from app.config import mini_program_link_base, mini_program_link_path
from enum import Enum as PyEnum

from app.models import CapacityStatus, EventType
from app.timeutil import BEIJING, iso_beijing

MONTH_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")
MONTH_BACK = 6
MONTH_FORWARD = 12
DEFAULT_PAGE_SIZE = 10
MAX_PAGE_SIZE = 30


def parse_month(value: str) -> date:
    """Parse `YYYY-MM` into the first day of that month (validated before calling)."""
    year_s, month_s = value.split("-")
    return date(int(year_s), int(month_s), 1)


def month_offset(value: str, today: date) -> int:
    """Whole months from the current month to `value` (negative = past)."""
    parsed = parse_month(value)
    return (parsed.year - today.year) * 12 + (parsed.month - today.month)


class QueryEventType(str, PyEnum):
    """`event_type` filter values: every stored value parses, but `closed_door` never lists rows."""

    public = "public"
    member_only = "member_only"
    closed_door = "closed_door"

    def __str__(self) -> str:  # keeps OpenAPI rendering identical to the plain values
        return self.value


def parse_event_type(raw: str) -> list[QueryEventType]:
    """Split one `event_type` value on commas; every piece must be a stored type."""
    members: list[QueryEventType] = []
    for part in raw.split(","):
        token = part.strip()
        # An empty piece (`?event_type=` or a trailing comma) and an unknown piece both fail here,
        # so the request surfaces as 422 invalid_parameter instead of silently matching nothing.
        members.append(QueryEventType(token))
    return members


class MonthParam(str):
    """A `YYYY-MM` string that is inside the current month -6 .. +12 window."""

    @classmethod
    def __get_validators__(cls):  # pragma: no cover - pydantic v1 shim
        yield cls.validate

    @classmethod
    def validate(cls, value: object) -> "MonthParam":
        if not isinstance(value, str):
            raise ValueError("month must be a YYYY-MM string")
        if not MONTH_RE.match(value):
            raise ValueError("month must look like YYYY-MM")
        offset = month_offset(value, date.today())
        if offset < -MONTH_BACK or offset > MONTH_FORWARD:
            raise ValueError(f"month outside allowed window: current month -{MONTH_BACK} .. +{MONTH_FORWARD}")
        return cls(value)


class EventDetailOut(BaseModel):
    """GET /api/site/events/{id}: 11 business fields of one event."""

    id: str
    title: str
    start_at: datetime
    end_at: datetime
    # Serialised under the contract name `venue_name`; the column is `venue_label`.
    venue_label: str = Field(validation_alias=AliasChoices("venue_label", "venue_name"), serialization_alias="venue_name")
    event_type: str
    summary: str | None = None
    industry_tags: list[str] = Field(default_factory=list)
    capacity_status: str
    signup_note: str | None = None
    mini_program_code_url: str | None = None
    mini_program_link: str | None = None

    @field_serializer("start_at", "end_at")
    def _serialize_time(self, value: datetime) -> str:
        return iso_beijing(value)


class EventBrief(BaseModel):
    """Compact event summary used inside calendar groups and the list view."""

    id: str
    title: str
    start_at: datetime
    end_at: datetime
    venue_label: str = Field(validation_alias=AliasChoices("venue_label", "venue_name"), serialization_alias="venue_name")
    event_type: str
    industry_tags: list[str] = Field(default_factory=list)
    capacity_status: str

    @field_serializer("start_at", "end_at")
    def _serialize_time(self, value: datetime) -> str:
        return iso_beijing(value)


class PageMeta(BaseModel):
    month: str
    page: int
    page_size: int
    total: int
    total_pages: int


class CalendarOut(BaseModel):
    """view=calendar: events grouped by Beijing calendar date."""

    view: Literal["calendar"] = "calendar"
    month: str
    dates: dict[str, list[EventBrief]]
    total: int


class ListOut(BaseModel):
    """view=list: one page of events ordered by start time."""

    view: Literal["list"] = "list"
    items: list[EventBrief]
    page: PageMeta


class ErrorBody(BaseModel):
    code: str
    message: str


class ErrorEnvelope(BaseModel):
    error: ErrorBody


def sort_key(event):
    """Start time ascending, tolerant of naive datetimes coming back from SQLite."""
    start = event.start_at
    if start.tzinfo is None:
        start = start.replace(tzinfo=BEIJING)
    return (start, str(event.id))


def mini_program_link_for(event_id: str) -> str | None:
    """Resolve the mini-program link; the mini-program module owns the target page."""
    base = mini_program_link_base()
    if not base:
        return None
    try:
        return base.rstrip("/") + mini_program_link_path().format(event_id=event_id)
    except (KeyError, IndexError):
        return None
