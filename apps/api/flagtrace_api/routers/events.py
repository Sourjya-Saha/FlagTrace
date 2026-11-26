"""Unified timeline and external events (deploys) endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from flagtrace_api.collector.service import create_external_event
from flagtrace_api.db import get_db
from flagtrace_api.models import ExternalEvent, FlagEvent
from flagtrace_api.routers.deps import event_to_out, external_to_out, require_api_key
from flagtrace_api.schemas import EventListResponse, ExternalEventCreate, ExternalEventOut

router = APIRouter(tags=["events"])


@router.post(
    "/external-events",
    response_model=ExternalEventOut,
    status_code=201,
    dependencies=[Depends(require_api_key)],
)
def post_external_event(
    payload: ExternalEventCreate,
    db: Session = Depends(get_db),
) -> ExternalEventOut:
    """Ingest CI/CD deploy or incident markers onto the unified timeline."""
    ext = create_external_event(db, payload)
    return external_to_out(ext)


@router.get("/events", response_model=EventListResponse)
def list_events(
    env: str | None = Query(default=None),
    flag: str | None = Query(default=None),
    after_id: int | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> EventListResponse:
    """Return cursor-paged flag change events plus matching external deploy events."""
    stmt = select(FlagEvent)
    if env:
        stmt = stmt.where(FlagEvent.env == env)
    if flag:
        stmt = stmt.where(FlagEvent.flag == flag)
    if after_id is not None:
        stmt = stmt.where(FlagEvent.id > after_id).order_by(asc(FlagEvent.id))
    else:
        stmt = stmt.order_by(desc(FlagEvent.id))

    events = db.execute(stmt.limit(limit)).scalars().all()
    if after_id is None:
        events = list(reversed(events))

    ext_stmt = select(ExternalEvent)
    if env:
        ext_stmt = ext_stmt.where(ExternalEvent.env == env)
    ext_rows = db.execute(ext_stmt.order_by(desc(ExternalEvent.ts)).limit(limit)).scalars().all()

    next_cursor = events[-1].id if len(events) == limit else None
    return EventListResponse(
        events=[event_to_out(db, ev) for ev in events],
        external_events=[external_to_out(ex) for ex in ext_rows],
        next_after_id=next_cursor,
    )
