"""Read model: site_event_view (written by the site-event sync service)."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, Enum, Index, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class EventType(str, enum.Enum):
    """Stored event type.

    `closed_door` rows are landable in the read model (the sync service writes everything the
    event module exports) but are never exposed on the site: the query layer filters them out,
    the detail route answers 404, and an `event_type=closed_door` filter matches nothing.
    """

    public = "public"
    member_only = "member_only"
    closed_door = "closed_door"


#: Values the site actually lists. `closed_door` is storable and filterable but never listed.
LISTED_EVENT_TYPES = (EventType.public, EventType.member_only)


class CapacityStatus(str, enum.Enum):
    """Sign-up capacity state exposed to the public site."""

    open = "open"
    few_left = "few_left"
    full = "full"
    ended = "ended"


def _uuid_type():
    """UUID column: native uuid on PostgreSQL, CHAR(32) on SQLite."""
    from sqlalchemy import Uuid

    return Uuid(as_uuid=True)


def JSONType():
    """JSON column: JSONB on PostgreSQL, JSON text on SQLite."""
    return JSON().with_variant(JSONB, "postgresql")


class SiteEventView(Base):
    """One row per public/member-only event that is visible on the site."""

    __tablename__ = "site_event_view"
    __table_args__ = (
        UniqueConstraint("org_id", "site_id", "event_id", name="uq_site_event_view_org_site_event"),
        Index("ix_site_event_view_month", "org_id", "site_id", "start_at"),
        Index("ix_site_event_view_type", "event_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(_uuid_type(), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(_uuid_type(), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(_uuid_type(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(_uuid_type(), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Event module natural key.
    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    venue_label: Mapped[str] = mapped_column(String(120), nullable=False)
    event_type: Mapped[EventType] = mapped_column(
        Enum(EventType, name="site_event_type", native_enum=True, create_constraint=True, validate_strings=True),
        nullable=False,
    )
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    industry_tags: Mapped[list] = mapped_column(JSONType(), nullable=False, server_default=text("'[]'"))
    capacity_status: Mapped[CapacityStatus] = mapped_column(
        Enum(CapacityStatus, name="site_event_capacity", native_enum=True, create_constraint=True, validate_strings=True),
        nullable=False,
    )
    signup_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    mini_program_code_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    mini_program_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
