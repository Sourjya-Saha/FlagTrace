"""Guardrail run polling, notification acknowledgement, approval, and dismissal endpoints."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from flagtrace_api.approvals.service import ApprovalAuthError, dismiss_run
from flagtrace_api.config import Settings, get_settings
from flagtrace_api.db import get_db
from flagtrace_api.models import GuardrailRun
from flagtrace_api.policy.schema import load_policy
from flagtrace_api.recovery.service import (
    RecoveryConflictError,
    RecoveryRejectedError,
    execute_recovery,
)
from flagtrace_api.routers.deps import (
    approval_to_out,
    recovery_to_out,
    require_api_key,
    run_to_out,
)
from flagtrace_api.schemas import (
    ApproveRequest,
    ConflictDiffOut,
    DismissRequest,
    GuardrailRunOut,
    RecoveryActionOut,
)

router = APIRouter(tags=["runs"])


_STATE_ALIASES = {
    "AWAITING_APPROVAL": "AWAITING_OK",
    "AWAITING_OK": "AWAITING_OK",
}


@router.get("/runs", response_model=list[GuardrailRunOut])
def list_runs(
    state: str | None = Query(default=None),
    notified: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[GuardrailRunOut]:
    """List guardrail runs (supports Slack bot polling via ?state=AWAITING_OK or awaiting_approval&notified=false)."""
    stmt = select(GuardrailRun)
    if state:
        norm_state = _STATE_ALIASES.get(state.strip().upper(), state.strip().upper())
        stmt = stmt.where(GuardrailRun.state == norm_state)
    if notified is not None:
        stmt = stmt.where(GuardrailRun.notified == notified)
    rows = db.execute(stmt.order_by(desc(GuardrailRun.id)).limit(limit)).scalars().all()
    return [run_to_out(db, r, settings) for r in rows]


@router.get("/runs/{run_id}", response_model=GuardrailRunOut)
def get_run(
    run_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> GuardrailRunOut:
    run = db.get(GuardrailRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    return run_to_out(db, run, settings)


@router.post(
    "/runs/{run_id}/notified",
    response_model=GuardrailRunOut,
    dependencies=[Depends(require_api_key)],
)
def mark_run_notified(
    run_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> GuardrailRunOut:
    """Mark a run as notified by the Slack Socket Mode bot."""
    run = db.get(GuardrailRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    run.notified = True
    run.notified_at = datetime.now(UTC)
    db.commit()
    db.refresh(run)
    return run_to_out(db, run, settings)


@router.post(
    "/runs/{run_id}/approve",
    response_model=RecoveryActionOut,
    responses={409: {"model": ConflictDiffOut}},
    dependencies=[Depends(require_api_key)],
)
def approve_run_recovery(
    run_id: int,
    payload: ApproveRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    """Authorise and execute recovery (restore, disable, or escalate) with conflict checking."""
    run = db.get(GuardrailRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    policy = load_policy(settings.resolved_policy_path())
    try:
        updated_run, approval, recovery = execute_recovery(
            db=db, run=run, req=payload, policy=policy, settings=settings
        )
    except ApprovalAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except RecoveryConflictError as exc:
        return JSONResponse(status_code=409, content=exc.diff.model_dump(mode="json"))
    except RecoveryRejectedError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return RecoveryActionOut(
        run=run_to_out(db, updated_run, settings),
        approval=approval_to_out(approval),
        recovery=recovery_to_out(recovery) if recovery else None,
    )


@router.post(
    "/runs/{run_id}/dismiss",
    response_model=GuardrailRunOut,
    dependencies=[Depends(require_api_key)],
)
def dismiss_run_endpoint(
    run_id: int,
    payload: DismissRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> GuardrailRunOut:
    """Authorise and dismiss a guardrail run with an audited reason."""
    run = db.get(GuardrailRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    if run.state not in ("BREACHED", "AWAITING_OK", "ESCALATED"):
        raise HTTPException(
            status_code=409, detail=f"Run #{run_id} in state '{run.state}' cannot be dismissed"
        )
    policy = load_policy(settings.resolved_policy_path())
    try:
        updated = dismiss_run(
            db=db,
            run=run,
            policy=policy,
            approver=payload.approver,
            channel=payload.channel,
            reason=payload.reason,
        )
    except ApprovalAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return run_to_out(db, updated, settings)
