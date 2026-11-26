"""Approval validation (allow-list, expiry) and dismiss handling."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from flagtrace_api.models import Approval, GuardrailRun, Incident, StateTransition
from flagtrace_api.policy.schema import FlagTracePolicy


class ApprovalAuthError(Exception):
    """Raised when an approval or dismiss attempt is unauthorized or expired."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def check_approver_authorized(policy: FlagTracePolicy, approver: str) -> bool:
    """Case-insensitive match against policy.approvers allow-list."""
    allowed = {a.strip().lower() for a in policy.approvers}
    return approver.strip().lower() in allowed


def compute_approval_expiry(db: Session, run: GuardrailRun, policy: FlagTracePolicy) -> datetime:
    """Compute expiry timestamp based on AWAITING_OK/BREACHED transition time."""
    guardrail = policy.get_guardrail(run.guardrail)
    expiry_s = guardrail.action.approval_expiry_s() if guardrail else 900

    trans = db.execute(
        select(StateTransition)
        .where(
            StateTransition.run_id == run.id,
            StateTransition.to_state.in_(["AWAITING_OK", "BREACHED"]),
        )
        .order_by(desc(StateTransition.created_at))
        .limit(1)
    ).scalar_one_or_none()
    anchor = _ensure_utc(trans.created_at) if trans else _ensure_utc(run.started_at)
    return anchor + timedelta(seconds=expiry_s)


def authorize_decision(
    db: Session,
    run: GuardrailRun,
    policy: FlagTracePolicy,
    approver: str,
    channel: str,
    decision: str,
    strategy: str,
    override_conflict: bool = False,
    reason: str | None = None,
) -> Approval:
    """Validate approver allow-list and expiry; always persist an audit row."""
    now = datetime.now(UTC)
    expires_at = compute_approval_expiry(db, run, policy)

    if not check_approver_authorized(policy, approver):
        denied = Approval(
            run_id=run.id,
            decision="denied",
            strategy=strategy,
            approver=approver,
            channel=channel,
            expires_at=expires_at,
            reason=f"Approver '{approver}' is not in policy.approvers allow-list",
            authorized=False,
            override_conflict=override_conflict,
        )
        db.add(denied)
        db.commit()
        raise ApprovalAuthError(403, denied.reason or "Unauthorized approver")

    if now > expires_at:
        expired = Approval(
            run_id=run.id,
            decision="denied",
            strategy=strategy,
            approver=approver,
            channel=channel,
            expires_at=expires_at,
            reason=f"Approval window expired at {expires_at.isoformat()}",
            authorized=False,
            override_conflict=override_conflict,
        )
        db.add(expired)
        db.commit()
        raise ApprovalAuthError(410, expired.reason or "Approval expired")

    approval = Approval(
        run_id=run.id,
        decision=decision,
        strategy=strategy,
        approver=approver,
        channel=channel,
        expires_at=expires_at,
        reason=reason,
        authorized=True,
        override_conflict=override_conflict,
    )
    db.add(approval)
    db.flush()
    return approval


def dismiss_run(
    db: Session,
    run: GuardrailRun,
    policy: FlagTracePolicy,
    approver: str,
    channel: str,
    reason: str,
) -> GuardrailRun:
    """Authorize and dismiss a breached/awaiting run, logging reason."""
    from flagtrace_api.guardrails.state_machine import transition_run

    authorize_decision(
        db=db,
        run=run,
        policy=policy,
        approver=approver,
        channel=channel,
        decision="dismiss",
        strategy="notify",
        reason=reason,
    )
    transition_run(
        db=db,
        run=run,
        to_state="DISMISSED",
        actor=approver,
        policy_version=policy.version,
        reason=reason,
        evidence={"channel": channel},
    )
    if run.incident_id:
        incident = db.get(Incident, run.incident_id)
        if incident and incident.status in ("OPEN", "AWAITING_OK"):
            incident.status = "DISMISSED"
            incident.closed_at = datetime.now(UTC)
            incident.resolution = f"Dismissed by {approver}: {reason}"

    db.commit()
    db.refresh(run)
    return run
