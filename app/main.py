"""FastAPI application for the public site event calendar (GET /api/site/events...)."""

# No `from __future__ import annotations`: FastAPI resolves endpoint annotations at runtime.

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import config, service
from app.db import make_engine, make_session_factory
from app.models import EventType, SiteEventView
from app.schemas import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    MONTH_BACK,
    MONTH_FORWARD,
    MONTH_RE,
    CalendarOut,
    ErrorEnvelope,
    EventBrief,
    EventDetailOut,
    ListOut,
    PageMeta,
    month_offset,
    mini_program_link_for,
    parse_event_type,
)
from app.timeutil import BEIJING

ERROR_RESPONSES = {
    403: {"description": "org_id / site_id does not match the tenant of this deployment"},
    404: {"description": "Event id not present in the read model"},
    422: {"description": "Invalid or out-of-window query parameter"},
}


def _event_types(values: list[str] | None) -> list[str]:
    """Flatten repeated and comma separated `event_type` values; anything unknown is a 422.

    Validation happens before the query runs, so `?event_type=public,foo` and `?event_type=` both
    come back as `invalid_parameter` instead of an empty page from the database layer.
    """
    if not values:
        return []
    flattened: list[str] = []
    for raw in values:
        try:
            flattened.extend(member.value for member in parse_event_type(raw))
        except ValueError:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "invalid_parameter",
                "message": "event_type must be public, member_only or closed_door",
                },
            )
    return flattened


def _error(status: int, code: str, message: str) -> JSONResponse:
    """Uniform error envelope: {error: {code, message}}."""
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def _today() -> date:
    """Today in Beijing time."""
    return datetime.now(tz=BEIJING).date()


def resolve_month(raw: str | None, today: date | None = None) -> str:
    """Default to the current month and enforce the -6 / +12 month window (422 outside)."""
    day = today or _today()
    value = (raw or "").strip()
    if not value:
        return service.default_month(day)
    if not MONTH_RE.match(value):
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_month_format", "message": "month must look like YYYY-MM"},
        )
    offset = month_offset(value, day)
    if offset < -MONTH_BACK or offset > MONTH_FORWARD:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "month_out_of_range",
                "message": f"month must be within the current month -{MONTH_BACK} to +{MONTH_FORWARD}",
            },
        )
    return value


def resolve_tenant(
    request_org: uuid.UUID | None,
    request_site: uuid.UUID | None,
    configured: tuple[str | None, str | None] | None = None,
) -> tuple[uuid.UUID, uuid.UUID]:
    """Pin every request to the tenant this deployment serves.

    - neither id configured nor sent  -> 422 tenant_required (deployment misconfiguration)
    - sent but different from config  -> 403 tenant_mismatch (no cross-tenant enumeration)
    - anything else                   -> the configured / requested pair, used for exact filtering

    The detail endpoint resolves through `detail_tenant` instead: there a mismatching pair is a 404,
    because a 403 would confirm that the id exists in another tenant.
    """
    org_raw, site_raw = configured if configured is not None else config.configured_tenant()
    # Half a tenant is not a tenant: the pair is only meaningful together, and guessing the other
    # half from the configuration would hide a client bug behind a 200.
    if (request_org is None) != (request_site is None):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_parameter",
                "message": "org_id and site_id must be provided together",
            },
        )
    try:
        configured_org = uuid.UUID(org_raw) if org_raw else None
        configured_site = uuid.UUID(site_raw) if site_raw else None
    except ValueError:
        raise HTTPException(
            status_code=500,
            detail={"code": "tenant_config_invalid", "message": "SITE_ORG_ID / SITE_SITE_ID must be UUIDs"},
        )
    if configured_org and request_org and request_org != configured_org:
        raise HTTPException(
            status_code=403,
            detail={"code": "tenant_mismatch", "message": "org_id does not match the tenant of this deployment"},
        )
    if configured_site and request_site and request_site != configured_site:
        raise HTTPException(
            status_code=403,
            detail={"code": "tenant_mismatch", "message": "site_id does not match the site of this deployment"},
        )
    org = request_org or configured_org
    site = request_site or configured_site
    if org is None or site is None:
        raise HTTPException(
            status_code=422,
            detail={"code": "tenant_required", "message": "tenant is not configured; set SITE_ORG_ID / SITE_SITE_ID"},
        )
    return org, site


def resolve_tenant_optional(
    request_org: uuid.UUID | None,
    request_site: uuid.UUID | None,
    configured: tuple[str | None, str | None] | None = None,
) -> tuple[uuid.UUID, uuid.UUID] | None:
    """Like `resolve_tenant`, but an unnamed deployment tenant is not an error for the read endpoints.

    A half-requested pair is still a 422 and a mismatching pair is still a 403, both raised upstream.
    When nothing is named at all this returns `None` (single-tenant mode: no tenant filter); when the
    deployment pinned only one of the two ids, that half is still applied so the filter never widens.
    """
    try:
        return resolve_tenant(request_org, request_site, configured)
    except HTTPException as exc:
        if exc.status_code != 422 or exc.detail["code"] != "tenant_required":
            raise
        org_raw, site_raw = configured if configured is not None else config.configured_tenant()
        try:
            org = request_org or (uuid.UUID(org_raw) if org_raw else None)
            site = request_site or (uuid.UUID(site_raw) if site_raw else None)
        except ValueError:
            raise exc
        return (org, site) if (org or site) else None


def detail_tenant(
    request_org: uuid.UUID | None,
    request_site: uuid.UUID | None,
    configured: tuple[str | None, str | None] | None = None,
) -> tuple[uuid.UUID, uuid.UUID] | None:
    """Tenant filter for the detail endpoint: same 422 rules as the list, mismatch becomes a 404.

    Returns `None` only when the deployment has no tenant configured and the request carries none,
    in which case the row is looked up without a tenant filter.
    """
    try:
        return resolve_tenant_optional(request_org, request_site, configured)
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        # Same body as "this id does not exist": never let a probe learn that the row lives elsewhere.
        raise HTTPException(status_code=404, detail={"code": "event_not_found", "message": "event not found"})


def capacity_status_of(event: SiteEventView) -> str:
    """Finished events always report `ended`, whatever the synced column says."""
    return service.capacity_status_of(event).value


def brief(event: SiteEventView) -> EventBrief:
    """Compact projection used by the calendar groups and the list view."""
    return EventBrief(
        id=str(event.id),
        title=event.title,
        start_at=event.start_at,
        end_at=event.end_at,
        venue_name=event.venue_label,
        event_type=event.event_type.value,
        industry_tags=list(event.industry_tags or []),
        capacity_status=capacity_status_of(event),
    )


def create_app(engine=None, session_factory=None) -> FastAPI:
    """Application factory; tests inject their own engine."""
    app = FastAPI(
        title="Site event calendar API",
        version="1.0.0",
        description="Public read API over site_event_view (website module).",
    )
    app.state.tenant = config.configured_tenant()
    app.state.single_tenant_reads = config.single_tenant_reads()
    app.state.engine = engine or make_engine()
    app.state.session_factory = session_factory or make_session_factory(app.state.engine)

    @app.exception_handler(HTTPException)
    async def _http_error_handler(request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "http_error", "message": str(exc.detail)}
        return _error(exc.status_code, detail.get("code", "http_error"), detail.get("message", ""))

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(p) for p in first.get("loc", ())[1:]) or "query"
        return _error(422, "invalid_parameter", f"invalid value for parameter '{field}'")

    def get_session(request: Request):
        session = request.app.state.session_factory()
        try:
            yield session
        finally:
            session.close()


    @app.get(
        "/api/site/events",
        response_model=CalendarOut | ListOut,
        operation_id="list_site_events",
        summary="Calendar or paged list of the site events of one month",
        responses={
            403: {"model": ErrorEnvelope, "description": "tenant mismatch"},
            422: {"model": ErrorEnvelope, "description": "Invalid or out-of-window query parameter"},
        },
    )
    def list_site_events(
        request: Request,
        session: Annotated[Session, Depends(get_session)],
        org_id: Annotated[uuid.UUID | None, Query(description="Optional; must match SITE_ORG_ID when both are set")] = None,
        site_id: Annotated[uuid.UUID | None, Query(description="Optional; must match SITE_SITE_ID when both are set")] = None,
        month: Annotated[str | None, Query(description="YYYY-MM; default current month; current -6 .. +12")] = None,
        event_type: Annotated[list[str] | None, Query(description="public / member_only / closed_door (the last matches nothing); repeatable or comma separated")] = None,
        industry_tag: Annotated[str | None, Query(max_length=32, description="Exact industry tag")] = None,
        view: Annotated[Literal["calendar", "list"], Query(description="calendar (default) or list")] = "calendar",
        page: Annotated[int, Query(ge=1, description="1-based page number (list view)")] = 1,
        page_size: Annotated[int, Query(description="Page size (list view), default 10, max 30")] = DEFAULT_PAGE_SIZE,
    ):
        """Filter by month / type / tag and group by date (calendar) or paginate (list)."""
        if page_size < 1 or page_size > MAX_PAGE_SIZE:
            return _error(422, "page_size_out_of_range", f"page_size must be between 1 and {MAX_PAGE_SIZE}")
        tenant = resolve_tenant_optional(org_id, site_id, getattr(request.app.state, "tenant", None))
        chosen_month = resolve_month(month)
        types = _event_types(event_type) or None
        # Neither configured nor requested: deny by default. Only a deployment that explicitly opts in
        # (SITE_SINGLE_TENANT_READS=true) may read rows without a tenant filter.
        if tenant is None and not getattr(request.app.state, "single_tenant_reads", False):
            if view == "calendar":
                return CalendarOut(month=chosen_month, total=0, dates={})
            return ListOut(
                items=[],
                page=PageMeta(month=chosen_month, page=page, page_size=page_size, total=0, total_pages=0),
            )
        tenant_org, tenant_site = tenant or (None, None)

        if view == "calendar":
            rows = service.query_all(
                session,
                org_id=tenant_org,
                site_id=tenant_site,
                month=chosen_month,
                event_types=types,
                industry_tag=industry_tag,
            )
            groups = service.group_by_date(rows)
            return CalendarOut(
                month=chosen_month,
                total=len(rows),
                dates={key: [brief(row) for row in items] for key, items in groups.items()},
            )

        rows, total = service.query_events(
            session,
            org_id=tenant_org,
            site_id=tenant_site,
            month=chosen_month,
            event_types=types,
            industry_tag=industry_tag,
            page=page,
            page_size=page_size,
        )
        total_pages = (total + page_size - 1) // page_size
        return ListOut(
            items=[brief(row) for row in rows],
            page=PageMeta(
                month=chosen_month,
                page=page,
                page_size=page_size,
                total=total,
                total_pages=total_pages,
            ),
        )

    @app.get(
        "/api/site/events/{event_pk}",
        response_model=EventDetailOut,
        operation_id="get_site_event",
        summary="One site event by read-model id",
        responses={
            404: {"model": ErrorEnvelope, "description": "Unknown, closed-door or other-tenant event"},
            422: {"model": ErrorEnvelope, "description": "Invalid tenant pair or no tenant configured"},
        },
    )
    def get_site_event(
        request: Request,
        session: Annotated[Session, Depends(get_session)],
        event_pk: str,
        org_id: Annotated[uuid.UUID | None, Query(description="Optional; must match SITE_ORG_ID when both are set")] = None,
        site_id: Annotated[uuid.UUID | None, Query(description="Optional; must match SITE_SITE_ID when both are set")] = None,
    ) -> EventDetailOut:
        """Return the 11 detail fields; unknown, foreign or closed-door rows all answer the same 404."""
        tenant = detail_tenant(org_id, site_id, getattr(request.app.state, "tenant", None))
        if tenant is None and not getattr(request.app.state, "single_tenant_reads", False):
            return _error(404, "event_not_found", "event not found")
        row = service.get_event(session, event_pk, *(tenant or (None, None)))
        # A stored closed-door row is not addressable on the site: same 404 body as a missing id,
        # so the endpoint never reveals that the row exists.
        if row is None or row.event_type is EventType.closed_door:
            return _error(404, "event_not_found", "event not found")
        return EventDetailOut(
            id=str(row.id),
            title=row.title,
            start_at=row.start_at,
            end_at=row.end_at,
            venue_label=row.venue_label,
            event_type=row.event_type.value,
            summary=row.summary,
            industry_tags=list(row.industry_tags or []),
            capacity_status=capacity_status_of(row),
            signup_note=row.signup_note,
            mini_program_code_url=row.mini_program_code_url,
            mini_program_link=mini_program_link_for(row.event_id),
        )

    return app


app = create_app()
