"""Shared router dependencies, API-key verification, and ORM-to-schema serializers."""

from __future__ import annotations

import hmac
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from fastapi import Depends, Header, HTTPException
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from flagtrace_api.config import Settings, get_settings
from flagtrace_api.models import (
    Approval,
    Assessment,
    ExternalEvent,
    FlagEvent,
    GuardrailRun,
    Recovery,
    Rollout,
    Snapshot,
    StateTransition,
    Suspect,
)
from flagtrace_api.schemas import (
    ApprovalOut,
    AssessmentOut,
    ExternalEventOut,
    FlagEventOut,
    GuardrailRunOut,
    RecoveryOut,
    RolloutOut,
    RolloutStageOut,
    SnapshotOut,
    StateTransitionOut,
    SuspectOut,
)
from flagtrace_api.snapshots.service import get_event_snapshots


def require_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
) -> None:
    """Enforce API key on operator write routes when FLAGTRACE_API_KEY is configured."""
    expected = settings.flagtrace_api_key.strip()
    if not expected:
        return
    if not x_api_key or not hmac.compare_digest(x_api_key.strip(), expected):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key header")


def build_grafana_explore_url(
    grafana_url: str,
    flag: str,
    variant: str | None,
    start: datetime,
    end: datetime | None = None,
) -> str:
    """Construct a Grafana Explore deep link for the incident time window, flag, and variant."""
    s_utc = start if start.tzinfo else start.replace(tzinfo=UTC)
    e_utc = end if end and end.tzinfo else (end.replace(tzinfo=UTC) if end else datetime.now(UTC))
    from_ms = int((s_utc - timedelta(minutes=10)).timestamp() * 1000)
    to_ms = int((e_utc + timedelta(minutes=5)).timestamp() * 1000)
    var_filter = f',variant="{variant}"' if variant else ""
    expr = f'sum by (variant) (rate(http_requests_total{{flag="{flag}"{var_filter}}}[1m]))'
    left = quote(
        f'{{"datasource":"Prometheus","queries":[{{"refId":"A","expr":{expr!r}}}],"range":{{"from":"{from_ms}","to":"{to_ms}"}}}}'
    )
    return f"{grafana_url.rstrip('/')}/explore?left={left}"


def snapshot_to_out(s: Snapshot) -> SnapshotOut:
    return SnapshotOut(
        id=s.id,
        event_id=s.event_id,
        env=s.env,
        flag=s.flag,
        phase=s.phase,
        state_json=s.state_json,
        state_hash=s.state_hash,
        provenance=s.provenance,
        completeness=s.completeness,
        age_s=s.age_s,
        chain_note=s.chain_note,
        created_at=s.created_at,
    )


def event_to_out(db: Session, ev: FlagEvent) -> FlagEventOut:
    snaps = (
        db.execute(select(Snapshot).where(Snapshot.event_id == ev.id).order_by(asc(Snapshot.id)))
        .scalars()
        .all()
    )
    return FlagEventOut(
        id=ev.id,
        source_ts=ev.source_ts,
        received_at=ev.received_at,
        env=ev.env,
        flag=ev.flag,
        actor=ev.actor,
        action=ev.action,
        source=ev.source,
        dedupe_key=ev.dedupe_key,
        unknown_fields=list(ev.unknown_fields or []),
        snapshots=[snapshot_to_out(s) for s in snaps],
    )


def external_to_out(ext: ExternalEvent) -> ExternalEventOut:
    return ExternalEventOut(
        id=ext.id,
        ts=ext.ts,
        kind=ext.kind,
        service=ext.service,
        env=ext.env,
        ref=ext.ref,
        actor=ext.actor,
        details_json=dict(ext.details_json or {}),
        created_at=ext.created_at,
    )


def assessment_to_out(a: Assessment) -> AssessmentOut:
    return AssessmentOut(
        id=a.id,
        run_id=a.run_id,
        sli=a.sli,
        variant=a.variant,
        n=a.n,
        errors=a.errors,
        value=a.value,
        control_n=a.control_n,
        control_errors=a.control_errors,
        control_value=a.control_value,
        p_worse=a.p_worse,
        verdict=a.verdict,
        coverage=a.coverage,
        window=a.window,
        reason=a.reason,
        created_at=a.created_at,
    )


def suspect_to_out(s: Suspect) -> SuspectOut:
    return SuspectOut(
        id=s.id,
        incident_id=s.incident_id,
        event_id=s.event_id,
        external_event_id=s.external_event_id,
        label=s.label,
        kind=s.kind,
        score=s.score,
        p_worse=s.p_worse,
        proximity=s.proximity,
        exposure=s.exposure,
        reading=s.reading,
        reasons_json=list(s.reasons_json or []),
        alternatives_json=list(s.alternatives_json or []),
    )


def approval_to_out(a: Approval) -> ApprovalOut:
    return ApprovalOut(
        id=a.id,
        run_id=a.run_id,
        decision=a.decision,
        strategy=a.strategy,
        approver=a.approver,
        channel=a.channel,
        expires_at=a.expires_at,
        ts=a.ts,
        reason=a.reason,
        authorized=a.authorized,
        override_conflict=a.override_conflict,
    )


def recovery_to_out(r: Recovery) -> RecoveryOut:
    return RecoveryOut(
        id=r.id,
        approval_id=r.approval_id,
        run_id=r.run_id,
        idempotency_key=r.idempotency_key,
        from_hash=r.from_hash,
        to_hash=r.to_hash,
        strategy=r.strategy,
        result=r.result,
        config_verified=r.config_verified,
        health_verified=r.health_verified,
        policy_version=r.policy_version,
        details_json=dict(r.details_json or {}),
        created_at=r.created_at,
    )


def transition_to_out(t: StateTransition) -> StateTransitionOut:
    return StateTransitionOut(
        id=t.id,
        run_id=t.run_id,
        from_state=t.from_state,
        to_state=t.to_state,
        actor=t.actor,
        policy_version=t.policy_version,
        reason=t.reason,
        evidence_json=dict(t.evidence_json or {}),
        created_at=t.created_at,
    )


def run_to_out(db: Session, run: GuardrailRun, settings: Settings | None = None) -> GuardrailRunOut:
    cfg = settings or get_settings()
    before_s, after_s = get_event_snapshots(db, run.event_id)
    exact_ok = bool(
        before_s is not None and before_s.completeness == "COMPLETE" and before_s.provenance != "unknown"
    )
    latest_assess = (
        db.execute(
            select(Assessment).where(Assessment.run_id == run.id).order_by(desc(Assessment.id)).limit(5)
        )
        .scalars()
        .all()
    )
    suspects: list[SuspectOut] = []
    if run.incident_id:
        s_rows = (
            db.execute(
                select(Suspect).where(Suspect.incident_id == run.incident_id).order_by(desc(Suspect.score))
            )
            .scalars()
            .all()
        )
        suspects = [suspect_to_out(s) for s in s_rows]

    return GuardrailRunOut(
        id=run.id,
        event_id=run.event_id,
        incident_id=run.incident_id,
        guardrail=run.guardrail,
        env=run.env,
        flag=run.flag,
        variant=run.variant,
        state=run.state,
        policy_version=run.policy_version,
        looks=run.looks,
        consecutive_breaches=run.consecutive_breaches,
        notified=run.notified,
        notified_at=run.notified_at,
        reason=run.reason,
        started_at=run.started_at,
        ended_at=run.ended_at,
        updated_at=run.updated_at,
        exact_restore_allowed=exact_ok,
        before_snapshot=snapshot_to_out(before_s) if before_s else None,
        after_snapshot=snapshot_to_out(after_s) if after_s else None,
        latest_assessments=[assessment_to_out(a) for a in latest_assess],
        suspects=suspects,
        grafana_url=build_grafana_explore_url(
            cfg.grafana_url, run.flag, run.variant, run.started_at, run.ended_at
        ),
    )


def rollout_to_out(r: Rollout) -> RolloutOut:
    return RolloutOut(
        id=r.id,
        flag=r.flag,
        env=r.env,
        variation=r.variation,
        stages_json=list(r.stages_json or []),
        hold_s=r.hold_s,
        gate=r.gate,
        on_breach=r.on_breach,
        state=r.state,
        stage_idx=r.stage_idx,
        started_by=r.started_by,
        policy_version=r.policy_version,
        reason=r.reason,
        next_advance_at=r.next_advance_at,
        created_at=r.created_at,
        updated_at=r.updated_at,
        stages=[
            RolloutStageOut(
                id=st.id,
                stage_idx=st.stage_idx,
                percentage=st.percentage,
                state=st.state,
                preflight_json=dict(st.preflight_json or {}),
                run_id=st.run_id,
                started_at=st.started_at,
                ended_at=st.ended_at,
            )
            for st in r.stages
        ],
    )
