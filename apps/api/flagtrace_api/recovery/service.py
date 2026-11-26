"""Safe Revert Executor: idempotency, rate limit, hash conflict check, and Flagsmith writes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from flagtrace_api.approvals.service import authorize_decision
from flagtrace_api.config import Settings, get_settings
from flagtrace_api.guardrails.state_machine import transition_run
from flagtrace_api.metrics import RECOVERIES_TOTAL
from flagtrace_api.models import Approval, GuardrailRun, Incident, Recovery
from flagtrace_api.policy.schema import FlagTracePolicy
from flagtrace_api.schemas import ApproveRequest, ConflictDiffOut
from flagtrace_api.snapshots.canonical import canonicalize_feature_state, hash_canonical_state
from flagtrace_api.snapshots.flagsmith_client import FlagsmithClient, FlagsmithError
from flagtrace_api.snapshots.service import get_event_snapshots


class RecoveryConflictError(Exception):
    """Raised when Flagsmith's live state differs from the post-change snapshot hash."""

    def __init__(self, diff: ConflictDiffOut):
        super().__init__(diff.detail)
        self.diff = diff


class RecoveryRejectedError(Exception):
    """Raised on missing/partial snapshot, rate limit, or invalid state."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _check_rate_limit(db: Session, env: str, flag: str, window_s: int) -> None:
    """Enforce at most 1 successful recovery per flag per rate_limit_seconds."""
    cutoff = datetime.now(UTC) - timedelta(seconds=window_s)
    recent = db.execute(
        select(Recovery)
        .join(GuardrailRun, Recovery.run_id == GuardrailRun.id)
        .where(
            GuardrailRun.env == env,
            GuardrailRun.flag == flag,
            Recovery.result == "SUCCESS",
            Recovery.created_at >= cutoff,
        )
        .order_by(desc(Recovery.created_at))
        .limit(1)
    ).scalar_one_or_none()
    if recent is not None:
        raise RecoveryRejectedError(
            429,
            f"Rate limit: recovery already executed for {env}/{flag} at "
            f"{_ensure_utc(recent.created_at).isoformat()} (max 1 per {window_s}s)",
        )


def execute_recovery(
    db: Session,
    run: GuardrailRun,
    req: ApproveRequest,
    policy: FlagTracePolicy,
    flagsmith: FlagsmithClient | None = None,
    settings: Settings | None = None,
    system_auto: bool = False,
) -> tuple[GuardrailRun, Approval, Recovery | None]:
    """Execute an authorised, conflict-checked, idempotent recovery action."""
    cfg = settings or get_settings()
    fs_client = flagsmith or FlagsmithClient(cfg)

    idem_key = req.idempotency_key or f"run:{run.id}:strategy:{req.strategy}"

    # 1. Idempotency short-circuit before re-writing Flagsmith
    existing_rec = db.execute(
        select(Recovery).where(Recovery.idempotency_key == idem_key)
    ).scalar_one_or_none()
    if existing_rec is not None:
        existing_app = (
            db.get(Approval, existing_rec.approval_id)
            if existing_rec.approval_id
            else db.execute(
                select(Approval).where(Approval.run_id == run.id).order_by(desc(Approval.id)).limit(1)
            ).scalar_one_or_none()
        )
        assert existing_app is not None
        return run, existing_app, existing_rec

    if run.state not in ("BREACHED", "AWAITING_OK", "RECOVERING", "ESCALATED"):
        raise RecoveryRejectedError(
            409, f"Run #{run.id} is in state '{run.state}' and cannot accept recovery"
        )

    # 2. Authorize human (or record system:auto approval)
    if system_auto:
        approval = Approval(
            run_id=run.id,
            decision="approve",
            strategy=req.strategy,
            approver="system:auto",
            channel="policy:auto",
            expires_at=datetime.now(UTC) + timedelta(minutes=15),
            reason=req.reason or "Auto-recovery enabled by guardrail policy",
            authorized=True,
            override_conflict=req.override_conflict,
        )
        db.add(approval)
        db.flush()
    else:
        approval = authorize_decision(
            db=db,
            run=run,
            policy=policy,
            approver=req.approver,
            channel=req.channel,
            decision="approve",
            strategy=req.strategy,
            override_conflict=req.override_conflict,
            reason=req.reason,
        )

    # 3. Escalate strategy needs no Flagsmith write
    if req.strategy == "escalate":
        transition_run(
            db,
            run,
            "ESCALATED",
            approval.approver,
            policy.version,
            req.reason or f"Escalated by {approval.approver}",
            {"channel": req.channel},
        )
        if run.incident_id:
            inc = db.get(Incident, run.incident_id)
            if inc:
                inc.status = "ESCALATED"
        db.commit()
        db.refresh(run)
        db.refresh(approval)
        return run, approval, None

    # 4. Rate limit check
    _check_rate_limit(db, run.env, run.flag, cfg.flagtrace_rate_limit_seconds)

    before_snap, after_snap = get_event_snapshots(db, run.event_id)

    # 5. For exact restore, enforce COMPLETE before-snapshot provenance
    if req.strategy == "restore":
        if (
            before_snap is None
            or before_snap.completeness != "COMPLETE"
            or before_snap.provenance == "unknown"
        ):
            RECOVERIES_TOTAL.labels(strategy="restore", result="REJECTED_PARTIAL").inc()
            raise RecoveryRejectedError(
                400,
                "Exact restore unavailable: before-snapshot is missing or PARTIAL. "
                "Use strategy='disable' or strategy='escalate' instead.",
            )

    # 6. Fetch live Flagsmith state & check optimistic hash conflict
    try:
        live_raw, live_overrides = fs_client.get_feature_state(run.env, run.flag)
        live_canon = canonicalize_feature_state(live_raw, live_overrides)
        current_hash = hash_canonical_state(live_canon)
    except FlagsmithError as exc:
        RECOVERIES_TOTAL.labels(strategy=req.strategy, result="FAILED").inc()
        raise RecoveryRejectedError(502, f"Unable to read current state from Flagsmith: {exc}") from exc

    if (
        req.strategy == "restore"
        and after_snap is not None
        and current_hash != after_snap.state_hash
        and not req.override_conflict
    ):
        conflict_rec = Recovery(
            approval_id=approval.id,
            run_id=run.id,
            idempotency_key=f"conflict:{idem_key}:{current_hash[:12]}",
            from_hash=current_hash,
            to_hash=before_snap.state_hash if before_snap else None,
            strategy=req.strategy,
            result="CONFLICT",
            config_verified=False,
            health_verified=None,
            policy_version=policy.version,
            details_json={
                "expected_hash": after_snap.state_hash,
                "current_hash": current_hash,
                "current_state": live_canon,
            },
        )
        db.add(conflict_rec)
        db.commit()
        RECOVERIES_TOTAL.labels(strategy="restore", result="CONFLICT").inc()
        raise RecoveryConflictError(
            ConflictDiffOut(
                detail=(
                    f"Rollback blocked: Flagsmith state hash {current_hash[:12]} differs from "
                    f"post-change snapshot {after_snap.state_hash[:12]}. An edit occurred after the breach."
                ),
                expected_hash=after_snap.state_hash,
                current_hash=current_hash,
                before_state=before_snap.state_json if before_snap else None,
                after_state=after_snap.state_json,
                current_state=live_canon,
            )
        )

    # 7. Execute Flagsmith Admin API write
    transition_run(
        db,
        run,
        "RECOVERING",
        approval.approver,
        policy.version,
        f"Executing {req.strategy} recovery via Flagsmith Admin API",
        {"idempotency_key": idem_key, "from_hash": current_hash},
    )
    if run.incident_id:
        inc = db.get(Incident, run.incident_id)
        if inc:
            inc.status = "RECOVERING"

    target_hash: str | None = None
    write_resp: dict[str, Any] = {}
    try:
        if req.strategy == "restore":
            assert before_snap is not None
            write_resp = fs_client.write_feature_state(run.env, run.flag, before_snap.state_json)
            target_hash = before_snap.state_hash
        else:  # disable
            write_resp = fs_client.disable_feature(run.env, run.flag)
            target_hash = None
    except FlagsmithError as exc:
        rec_fail = Recovery(
            approval_id=approval.id,
            run_id=run.id,
            idempotency_key=idem_key,
            from_hash=current_hash,
            to_hash=target_hash,
            strategy=req.strategy,
            result="FAILED",
            config_verified=False,
            health_verified=None,
            policy_version=policy.version,
            details_json={"error": str(exc)},
        )
        db.add(rec_fail)
        transition_run(
            db, run, "ESCALATED", "system:recovery", policy.version, f"Flagsmith write failed: {exc}"
        )
        if run.incident_id:
            inc = db.get(Incident, run.incident_id)
            if inc:
                inc.status = "ESCALATED"
        db.commit()
        RECOVERIES_TOTAL.labels(strategy=req.strategy, result="FAILED").inc()
        raise RecoveryRejectedError(502, f"Flagsmith write failed: {exc}") from exc

    # 8. Immediate config verification + schedule post-restore health verification
    config_verified = False
    try:
        post_raw, post_overrides = fs_client.get_feature_state(run.env, run.flag)
        post_canon = canonicalize_feature_state(post_raw, post_overrides)
        if req.strategy == "restore":
            config_verified = hash_canonical_state(post_canon) == target_hash
        else:
            config_verified = not bool(post_canon.get("enabled", True))
    except FlagsmithError:
        config_verified = False

    rec = Recovery(
        approval_id=approval.id,
        run_id=run.id,
        idempotency_key=idem_key,
        from_hash=current_hash,
        to_hash=target_hash,
        strategy=req.strategy,
        result="SUCCESS",
        config_verified=config_verified,
        health_verified=None,
        policy_version=policy.version,
        details_json={"flagsmith_response": write_resp},
    )
    db.add(rec)
    RECOVERIES_TOTAL.labels(strategy=req.strategy, result="SUCCESS").inc()

    guardrail = policy.get_guardrail(run.guardrail)
    verify_after_s = guardrail.action.verify_after_s() if guardrail else 90
    run.verify_after_at = datetime.now(UTC) + timedelta(seconds=verify_after_s)
    transition_run(
        db,
        run,
        "VERIFYING",
        "system:recovery",
        policy.version,
        f"Restore applied (config_verified={config_verified}); verifying service health after {verify_after_s}s",
        {"to_hash": target_hash, "config_verified": config_verified},
    )
    if run.incident_id:
        inc = db.get(Incident, run.incident_id)
        if inc:
            inc.status = "VERIFYING"

    db.commit()
    db.refresh(run)
    db.refresh(approval)
    db.refresh(rec)
    return run, approval, rec


def execute_auto_recovery(
    db: Session,
    run: GuardrailRun,
    policy: FlagTracePolicy,
    flagsmith: FlagsmithClient,
    settings: Settings,
) -> None:
    """Attempt automatic restore for mode='auto', falling back to AWAITING_OK on conflict/partial."""
    req = ApproveRequest(
        approver="system:auto",
        channel="policy:auto",
        strategy="restore",
        idempotency_key=f"auto:run:{run.id}",
        reason="Auto-recovery triggered by policy mode=auto",
    )
    try:
        execute_recovery(db, run, req, policy, flagsmith=flagsmith, settings=settings, system_auto=True)
    except (RecoveryConflictError, RecoveryRejectedError) as exc:
        transition_run(
            db,
            run,
            "AWAITING_OK",
            "system:auto",
            policy.version,
            f"Auto-recovery stopped safely and requires human decision: {exc}",
        )
        if run.incident_id:
            inc = db.get(Incident, run.incident_id)
            if inc:
                inc.status = "AWAITING_OK"
        db.commit()
