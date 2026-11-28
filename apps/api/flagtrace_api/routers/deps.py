"""Shared router dependencies, API-key verification, and ORM-to-schema serializers."""

from __future__ import annotations

import hmac
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from fastapi import Depends, Header, HTTPException
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from flagtrace_api.approvals.service import compute_approval_expiry
from flagtrace_api.config import Settings, get_settings
from flagtrace_api.models import (
    Approval,
    Assessment,
    ExternalEvent,
    FlagEvent,
    GuardrailRun,
    IncidentFixProposal,
    IncidentTriage,
    Recovery,
    Rollout,
    Snapshot,
    StateTransition,
    Suspect,
)
from flagtrace_api.policy.schema import load_policy
from flagtrace_api.schemas import (
    ApprovalOut,
    AssessmentOut,
    ConflictDiffOut,
    ExternalEventOut,
    FixProposalOut,
    FlagEventOut,
    GuardrailRunOut,
    RecoveryOut,
    RolloutOut,
    RolloutStageOut,
    SnapshotOut,
    StateTransitionOut,
    SuspectOut,
    TriageBriefOut,
)
from flagtrace_api.snapshots.service import get_event_snapshots


def require_api_key(
    x_flagtrace_key: str | None = Header(default=None, alias="X-FlagTrace-Key"),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
) -> None:
    """Enforce API key on operator write routes (accepts X-FlagTrace-Key or X-API-Key)."""
    expected = settings.flagtrace_api_key.strip()
    if not expected:
        return
    supplied = x_flagtrace_key or x_api_key
    if not supplied or not hmac.compare_digest(supplied.strip(), expected):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing X-FlagTrace-Key / X-API-Key header",
        )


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


def triage_to_out(t: IncidentTriage) -> TriageBriefOut:
    return TriageBriefOut(
        id=t.id,
        incident_id=t.incident_id,
        run_id=t.run_id,
        model=t.model,
        source_mode=t.source_mode,
        code_path=t.code_path,
        fault_mechanism=t.fault_mechanism,
        blast_radius=t.blast_radius,
        conflict_status=t.conflict_status,
        recommendation=t.recommendation,
        evidence_refs=list(t.evidence_refs_json or []),
        red_herrings=list(t.red_herrings_json or []),
        slack_notified=t.slack_notified,
        created_at=t.created_at,
        updated_at=t.updated_at,
    )


def fix_proposal_to_out(fp: IncidentFixProposal) -> FixProposalOut:
    return FixProposalOut(
        id=fp.id,
        incident_id=fp.incident_id,
        run_id=fp.run_id,
        model=fp.model,
        target_file=fp.target_file,
        patch_diff=fp.patch_diff,
        repro_output=fp.repro_output,
        verify_output=fp.verify_output,
        verify_passed=fp.verify_passed,
        status=fp.status,
        applied_by=fp.applied_by,
        applied_at=fp.applied_at,
        created_at=fp.created_at,
        updated_at=fp.updated_at,
    )


def _variant_pct(state_json: dict | None, variant: str) -> int | None:
    if not state_json:
        return None
    for v in state_json.get("variants", []):
        if str(v.get("value")) == variant:
            return int(v.get("percentage_allocation", 0))
    return None


def build_conflict_diff_for_run(db: Session, run: GuardrailRun) -> ConflictDiffOut | None:
    """Return latest 3-way conflict diff if a CONFLICT recovery record exists for this run."""
    conflict_rec = (
        db.execute(
            select(Recovery)
            .where(Recovery.run_id == run.id, Recovery.result == "CONFLICT")
            .order_by(desc(Recovery.id))
            .limit(1)
        )
        .scalars()
        .first()
    )
    if conflict_rec is None:
        return None
    before_s, after_s = get_event_snapshots(db, run.event_id)
    details = dict(conflict_rec.details_json or {})
    return ConflictDiffOut(
        detail=(
            f"Rollback blocked: Flagsmith hash {(conflict_rec.from_hash or '')[:12]} differs from "
            f"post-change snapshot {(details.get('expected_hash') or '')[:12]}"
        ),
        expected_hash=details.get("expected_hash") or (after_s.state_hash if after_s else None),
        current_hash=details.get("current_hash") or conflict_rec.from_hash,
        before_state=before_s.state_json if before_s else None,
        after_state=after_s.state_json if after_s else None,
        current_state=details.get("current_state"),
    )


def run_to_out(db: Session, run: GuardrailRun, settings: Settings | None = None) -> GuardrailRunOut:
    cfg = settings or get_settings()
    ev = db.get(FlagEvent, run.event_id)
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

    control_var = "v1"
    approval_expires_at: datetime | None = None
    try:
        pol = load_policy(cfg.resolved_policy_path())
        gr = pol.get_guardrail(run.guardrail)
        if gr:
            control_var = gr.control
        if run.state in ("BREACHED", "AWAITING_OK"):
            approval_expires_at = compute_approval_expiry(db, run, pol)
    except Exception:
        pass

    actor = ev.actor if ev else None
    event_action = ev.action if ev else None
    source_ts = (ev.source_ts or ev.received_at) if ev else None

    b_pct = _variant_pct(before_s.state_json if before_s else None, run.variant)
    a_pct = _variant_pct(after_s.state_json if after_s else None, run.variant)
    if b_pct is not None and a_pct is not None:
        change_desc = f"{run.variant} {b_pct}% -> {a_pct}%"
    else:
        change_desc = event_action or "updated"
    snap_tag = (
        f"(snapshot {before_s.completeness}, provenance: {before_s.provenance})"
        if before_s
        else "(snapshot unknown)"
    )
    change_summary = f"{run.flag} ({run.env}) {change_desc} by {actor or 'unknown'} {snap_tag}"

    if exact_ok and before_s is not None:
        if b_pct is not None:
            restore_preview = f"{run.flag} {run.variant} = {b_pct}% (exact snapshot restore)"
        else:
            restore_preview = (
                f"{run.flag} enabled={before_s.state_json.get('enabled')} (exact snapshot restore)"
            )
    else:
        restore_preview = "Exact restore unavailable (PARTIAL/unknown snapshot) — disable or escalate only"

    primary_assess = next((a for a in latest_assess if a.p_worse is not None), None) or (
        latest_assess[0] if latest_assess else None
    )
    evidence_summary = ""
    attribution_coverage: float | None = None
    if primary_assess is not None:
        attribution_coverage = primary_assess.coverage
        if primary_assess.value is not None and primary_assess.control_value is not None:
            pw_str = (
                f", P({run.variant} worse) {primary_assess.p_worse:.3f}"
                if primary_assess.p_worse is not None
                else ""
            )
            evidence_summary = (
                f"{primary_assess.sli} {run.variant} {primary_assess.value:.1%} vs "
                f"{control_var} {primary_assess.control_value:.1%}{pw_str}, "
                f"n={primary_assess.n:,}, {run.consecutive_breaches} consecutive looks"
            )
        else:
            evidence_summary = primary_assess.reason or primary_assess.verdict

    has_conflict = (
        db.execute(
            select(Recovery.id).where(Recovery.run_id == run.id, Recovery.result == "CONFLICT").limit(1)
        ).scalar_one_or_none()
        is not None
    )
    alternatives_summary = list(suspects[0].alternatives_json) if suspects else []
    triage_row = (
        db.execute(select(IncidentTriage).where(IncidentTriage.incident_id == run.incident_id))
        .scalar_one_or_none()
        if run.incident_id
        else None
    )

    return GuardrailRunOut(
        id=run.id,
        event_id=run.event_id,
        incident_id=run.incident_id,
        guardrail=run.guardrail,
        env=run.env,
        flag=run.flag,
        control=control_var,
        variant=run.variant,
        state=run.state,
        policy_version=run.policy_version,
        looks=run.looks,
        consecutive_breaches=run.consecutive_breaches,
        notified=run.notified,
        notified_at=run.notified_at,
        reason=run.reason,
        actor=actor,
        event_action=event_action,
        source_ts=source_ts,
        change_summary=change_summary,
        restore_preview=restore_preview,
        evidence_summary=evidence_summary,
        attribution_coverage=attribution_coverage,
        approval_expires_at=approval_expires_at,
        has_conflict=has_conflict,
        started_at=run.started_at,
        ended_at=run.ended_at,
        updated_at=run.updated_at,
        exact_restore_allowed=exact_ok,
        before_snapshot=snapshot_to_out(before_s) if before_s else None,
        after_snapshot=snapshot_to_out(after_s) if after_s else None,
        latest_assessments=[assessment_to_out(a) for a in latest_assess],
        suspects=suspects,
        alternatives_summary=alternatives_summary,
        grafana_url=build_grafana_explore_url(
            cfg.grafana_url, run.flag, run.variant, run.started_at, run.ended_at
        ),
        triage=triage_to_out(triage_row) if triage_row else None,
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
