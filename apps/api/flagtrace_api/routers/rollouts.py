"""Guarded Rollout Runner and advisory preflight endpoints."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from flagtrace_api.config import Settings, get_settings
from flagtrace_api.db import get_db
from flagtrace_api.models import Rollout
from flagtrace_api.rollouts.service import (
    RolloutError,
    abort_rollout,
    pause_rollout,
    resume_rollout,
    run_preflight,
    start_rollout,
)
from flagtrace_api.routers.deps import require_api_key, rollout_to_out
from flagtrace_api.schemas import (
    PreflightRequest,
    PreflightResultOut,
    RolloutActionRequest,
    RolloutOut,
    RolloutStartRequest,
)

router = APIRouter(tags=["rollouts"])


@router.post("/preflight", response_model=PreflightResultOut)
def check_preflight(
    payload: PreflightRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PreflightResultOut:
    """Run advisory preflight checks for a proposed rollout stage."""
    return run_preflight(db=db, req=payload, settings=settings)


@router.get("/rollouts", response_model=list[RolloutOut])
def list_rollouts(db: Session = Depends(get_db)) -> list[RolloutOut]:
    rows = db.execute(select(Rollout).order_by(desc(Rollout.id))).scalars().all()
    return [rollout_to_out(r) for r in rows]


@router.get("/rollouts/{rollout_id}", response_model=RolloutOut)
def get_rollout(rollout_id: int, db: Session = Depends(get_db)) -> RolloutOut:
    rollout = db.get(Rollout, rollout_id)
    if rollout is None:
        raise HTTPException(status_code=404, detail=f"Rollout {rollout_id} not found")
    return rollout_to_out(rollout)


@router.post(
    "/rollouts",
    response_model=RolloutOut,
    status_code=201,
    dependencies=[Depends(require_api_key)],
)
def create_rollout(
    payload: RolloutStartRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RolloutOut:
    """Start a Guarded Rollout controlled by FlagTrace via Flagsmith Admin API."""
    try:
        rollout = start_rollout(db=db, req=payload, settings=settings)
    except RolloutError as exc:
        detail = (
            {"message": exc.detail, "preflight": exc.preflight.model_dump(mode="json")}
            if exc.preflight
            else exc.detail
        )
        raise HTTPException(status_code=exc.status_code, detail=detail) from exc
    return rollout_to_out(rollout)


@router.post(
    "/rollouts/{rollout_id}/pause",
    response_model=RolloutOut,
    dependencies=[Depends(require_api_key)],
)
def pause_rollout_endpoint(
    rollout_id: int,
    payload: RolloutActionRequest | None = None,
    db: Session = Depends(get_db),
) -> RolloutOut:
    rollout = db.get(Rollout, rollout_id)
    if rollout is None:
        raise HTTPException(status_code=404, detail=f"Rollout {rollout_id} not found")
    updated = pause_rollout(db, rollout, reason=payload.reason if payload else None)
    return rollout_to_out(updated)


@router.post(
    "/rollouts/{rollout_id}/resume",
    response_model=RolloutOut,
    dependencies=[Depends(require_api_key)],
)
def resume_rollout_endpoint(
    rollout_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RolloutOut:
    rollout = db.get(Rollout, rollout_id)
    if rollout is None:
        raise HTTPException(status_code=404, detail=f"Rollout {rollout_id} not found")
    try:
        updated = resume_rollout(db, rollout, settings=settings)
    except RolloutError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return rollout_to_out(updated)


@router.post(
    "/rollouts/{rollout_id}/abort",
    response_model=RolloutOut,
    dependencies=[Depends(require_api_key)],
)
def abort_rollout_endpoint(
    rollout_id: int,
    payload: RolloutActionRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RolloutOut:
    rollout = db.get(Rollout, rollout_id)
    if rollout is None:
        raise HTTPException(status_code=404, detail=f"Rollout {rollout_id} not found")
    updated = abort_rollout(
        db, rollout, settings=settings, reason=payload.reason if payload else None
    )
    return rollout_to_out(updated)
