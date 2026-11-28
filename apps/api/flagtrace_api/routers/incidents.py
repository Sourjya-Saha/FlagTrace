"""Incident list, detail, and per-variation chart series endpoints."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from flagtrace_api.approvals.service import check_approver_authorized
from flagtrace_api.config import Settings, get_settings
from flagtrace_api.connectors.prometheus import PrometheusConnector, sanitize_label
from flagtrace_api.db import get_db
from flagtrace_api.models import (
    Approval,
    Assessment,
    ExternalEvent,
    FlagEvent,
    GuardrailRun,
    Incident,
    IncidentFixProposal,
    IncidentTriage,
    Recovery,
    StateTransition,
    Suspect,
)
from flagtrace_api.policy.schema import load_policy
from flagtrace_api.routers.deps import (
    approval_to_out,
    assessment_to_out,
    build_conflict_diff_for_run,
    build_grafana_explore_url,
    external_to_out,
    fix_proposal_to_out,
    recovery_to_out,
    require_api_key,
    run_to_out,
    snapshot_to_out,
    suspect_to_out,
    transition_to_out,
    triage_to_out,
)
from flagtrace_api.schemas import (
    FixApproveRequest,
    FixProposalCreate,
    FixProposalOut,
    IncidentDetailOut,
    IncidentSeriesOut,
    IncidentSummaryOut,
    SeriesPoint,
    TimelineMarker,
    TriageBriefCreate,
    TriageBriefOut,
    VariantSeries,
)
from flagtrace_api.snapshots.canonical import canonicalize_feature_state
from flagtrace_api.snapshots.flagsmith_client import FlagsmithClient, FlagsmithError
from flagtrace_api.snapshots.service import get_event_snapshots

router = APIRouter(tags=["incidents"])


@router.get("/incidents", response_model=list[IncidentSummaryOut])
def list_incidents(
    env: str | None = Query(default=None),
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[IncidentSummaryOut]:
    stmt = select(Incident)
    if env:
        stmt = stmt.where(Incident.env == env)
    if status:
        stmt = stmt.where(Incident.status == status)
    rows = db.execute(stmt.order_by(desc(Incident.id))).scalars().all()
    out: list[IncidentSummaryOut] = []
    for inc in rows:
        top_s = db.execute(
            select(Suspect).where(Suspect.incident_id == inc.id).order_by(desc(Suspect.score)).limit(1)
        ).scalar_one_or_none()
        inc_runs = db.execute(select(GuardrailRun).where(GuardrailRun.incident_id == inc.id)).scalars().all()
        first_run_out = run_to_out(db, inc_runs[0], settings) if inc_runs else None
        out.append(
            IncidentSummaryOut(
                id=inc.id,
                env=inc.env,
                title=inc.title,
                opened_at=inc.opened_at,
                closed_at=inc.closed_at,
                status=inc.status,
                resolution=inc.resolution,
                guardrail=first_run_out.guardrail if first_run_out else None,
                flag=first_run_out.flag if first_run_out else None,
                actor=first_run_out.actor if first_run_out else None,
                has_conflict=any(
                    db.execute(
                        select(Recovery.id)
                        .where(Recovery.run_id == r.id, Recovery.result == "CONFLICT")
                        .limit(1)
                    ).scalar_one_or_none()
                    is not None
                    for r in inc_runs
                ),
                approval_expires_at=first_run_out.approval_expires_at if first_run_out else None,
                attribution_coverage=first_run_out.attribution_coverage if first_run_out else None,
                top_suspect=suspect_to_out(top_s) if top_s else None,
                run_count=len(inc_runs),
            )
        )
    return out


@router.get("/incidents/{incident_id}", response_model=IncidentDetailOut)
def get_incident_detail(
    incident_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> IncidentDetailOut:
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")

    runs = (
        db.execute(
            select(GuardrailRun).where(GuardrailRun.incident_id == inc.id).order_by(asc(GuardrailRun.id))
        )
        .scalars()
        .all()
    )
    run_ids = [r.id for r in runs]

    suspects = (
        db.execute(select(Suspect).where(Suspect.incident_id == inc.id).order_by(desc(Suspect.score)))
        .scalars()
        .all()
    )
    assessments = (
        db.execute(select(Assessment).where(Assessment.run_id.in_(run_ids)).order_by(asc(Assessment.id)))
        .scalars()
        .all()
        if run_ids
        else []
    )
    approvals = (
        db.execute(select(Approval).where(Approval.run_id.in_(run_ids)).order_by(asc(Approval.id)))
        .scalars()
        .all()
        if run_ids
        else []
    )
    recoveries = (
        db.execute(select(Recovery).where(Recovery.run_id.in_(run_ids)).order_by(asc(Recovery.id)))
        .scalars()
        .all()
        if run_ids
        else []
    )
    transitions = (
        db.execute(
            select(StateTransition)
            .where(StateTransition.run_id.in_(run_ids))
            .order_by(asc(StateTransition.created_at), asc(StateTransition.id))
        )
        .scalars()
        .all()
        if run_ids
        else []
    )

    before_snap, after_snap = get_event_snapshots(db, runs[0].event_id) if runs else (None, None)
    current_snap: dict | None = None
    if runs and settings.flagsmith_admin_token:
        try:
            live, overrides = FlagsmithClient(settings).get_feature_state(runs[0].env, runs[0].flag)
            current_snap = canonicalize_feature_state(live, overrides)
        except FlagsmithError:
            current_snap = None

    opened_utc = inc.opened_at if inc.opened_at.tzinfo else inc.opened_at.replace(tzinfo=UTC)
    ext_rows = (
        db.execute(
            select(ExternalEvent)
            .where(
                ExternalEvent.env == inc.env,
                ExternalEvent.ts >= opened_utc - timedelta(hours=1),
            )
            .order_by(asc(ExternalEvent.ts))
        )
        .scalars()
        .all()
    )

    grafana_url = (
        build_grafana_explore_url(
            settings.grafana_url, runs[0].flag, runs[0].variant, inc.opened_at, inc.closed_at
        )
        if runs
        else None
    )

    run_outs = [run_to_out(db, r, settings) for r in runs]
    latest_conflict = build_conflict_diff_for_run(db, runs[0]) if runs else None
    triage_row = db.execute(
        select(IncidentTriage).where(IncidentTriage.incident_id == inc.id)
    ).scalar_one_or_none()
    fix_row = db.execute(
        select(IncidentFixProposal).where(IncidentFixProposal.incident_id == inc.id)
    ).scalar_one_or_none()

    return IncidentDetailOut(
        id=inc.id,
        env=inc.env,
        title=inc.title,
        opened_at=inc.opened_at,
        closed_at=inc.closed_at,
        status=inc.status,
        resolution=inc.resolution,
        summary=inc.summary,
        grafana_url=grafana_url,
        has_conflict=latest_conflict is not None,
        latest_conflict=latest_conflict,
        approval_expires_at=run_outs[0].approval_expires_at if run_outs else None,
        attribution_coverage=run_outs[0].attribution_coverage if run_outs else None,
        runs=run_outs,
        suspects=[suspect_to_out(s) for s in suspects],
        assessments=[assessment_to_out(a) for a in assessments],
        approvals=[approval_to_out(a) for a in approvals],
        recoveries=[recovery_to_out(r) for r in recoveries],
        transitions=[transition_to_out(t) for t in transitions],
        before_snapshot=snapshot_to_out(before_snap) if before_snap else None,
        after_snapshot=snapshot_to_out(after_snap) if after_snap else None,
        current_snapshot=current_snap,
        external_events=[external_to_out(e) for e in ext_rows],
        triage=triage_to_out(triage_row) if triage_row else None,
        fix_proposal=fix_proposal_to_out(fix_row) if fix_row else None,
    )


@router.get("/incidents/{incident_id}/triage", response_model=TriageBriefOut | None)
def get_incident_triage(incident_id: int, db: Session = Depends(get_db)) -> TriageBriefOut | None:
    """Return latest AI-generated read-only triage brief for an incident, if any."""
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
    row = db.execute(
        select(IncidentTriage).where(IncidentTriage.incident_id == incident_id)
    ).scalar_one_or_none()
    return triage_to_out(row) if row else None


@router.post(
    "/incidents/{incident_id}/triage",
    response_model=TriageBriefOut,
    dependencies=[Depends(require_api_key)],
)
def upsert_incident_triage(
    incident_id: int,
    body: TriageBriefCreate,
    db: Session = Depends(get_db),
) -> TriageBriefOut:
    """Store or update the Track 02 read-only AI triage brief for an incident."""
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")

    row = db.execute(
        select(IncidentTriage).where(IncidentTriage.incident_id == incident_id)
    ).scalar_one_or_none()
    if row is None:
        row = IncidentTriage(
            incident_id=incident_id,
            run_id=body.run_id,
            model=body.model,
            source_mode=body.source_mode,
            code_path=body.code_path,
            fault_mechanism=body.fault_mechanism,
            blast_radius=body.blast_radius,
            conflict_status=body.conflict_status,
            recommendation=body.recommendation,
            evidence_refs_json=list(body.evidence_refs),
            red_herrings_json=list(body.red_herrings),
            slack_notified=False,
        )
        db.add(row)
    else:
        row.run_id = body.run_id
        row.model = body.model
        row.source_mode = body.source_mode
        row.code_path = body.code_path
        row.fault_mechanism = body.fault_mechanism
        row.blast_radius = body.blast_radius
        row.conflict_status = body.conflict_status
        row.recommendation = body.recommendation
        row.evidence_refs_json = list(body.evidence_refs)
        row.red_herrings_json = list(body.red_herrings)

    db.commit()
    db.refresh(row)
    return triage_to_out(row)


@router.post(
    "/incidents/{incident_id}/triage/notified",
    response_model=TriageBriefOut,
    dependencies=[Depends(require_api_key)],
)
def mark_triage_notified(incident_id: int, db: Session = Depends(get_db)) -> TriageBriefOut:
    """Acknowledge that Slack bot posted the AI triage brief to #incidents."""
    row = db.execute(
        select(IncidentTriage).where(IncidentTriage.incident_id == incident_id)
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Triage brief for incident {incident_id} not found")
    row.slack_notified = True
    db.commit()
    db.refresh(row)
    return triage_to_out(row)


@router.get("/incidents/{incident_id}/fix", response_model=FixProposalOut | None)
def get_incident_fix(incident_id: int, db: Session = Depends(get_db)) -> FixProposalOut | None:
    """Return latest sandbox-verified AI fix proposal for an incident, if any."""
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
    row = db.execute(
        select(IncidentFixProposal).where(IncidentFixProposal.incident_id == incident_id)
    ).scalar_one_or_none()
    return fix_proposal_to_out(row) if row else None


@router.post(
    "/incidents/{incident_id}/fix",
    response_model=FixProposalOut,
    dependencies=[Depends(require_api_key)],
)
def upsert_incident_fix(
    incident_id: int,
    body: FixProposalCreate,
    db: Session = Depends(get_db),
) -> FixProposalOut:
    """Store a sandbox-verified AI fix patch proposal (human approval required to apply)."""
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")

    row = db.execute(
        select(IncidentFixProposal).where(IncidentFixProposal.incident_id == incident_id)
    ).scalar_one_or_none()
    if row is None:
        row = IncidentFixProposal(
            incident_id=incident_id,
            run_id=body.run_id,
            model=body.model,
            target_file=body.target_file,
            patch_diff=body.patch_diff,
            repro_output=body.repro_output,
            verify_output=body.verify_output,
            verify_passed=body.verify_passed,
            status="PROPOSED",
        )
        db.add(row)
    else:
        row.run_id = body.run_id
        row.model = body.model
        row.target_file = body.target_file
        row.patch_diff = body.patch_diff
        row.repro_output = body.repro_output
        row.verify_output = body.verify_output
        row.verify_passed = body.verify_passed
        if row.status == "DISMISSED":
            row.status = "PROPOSED"

    db.commit()
    db.refresh(row)
    return fix_proposal_to_out(row)


@router.post(
    "/incidents/{incident_id}/fix/approve",
    response_model=FixProposalOut,
    dependencies=[Depends(require_api_key)],
)
def approve_incident_fix(
    incident_id: int,
    body: FixApproveRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FixProposalOut:
    """Human-in-the-loop approval gate authorizing the sandbox-verified fix patch."""
    pol = load_policy(settings.resolved_policy_path())
    if not check_approver_authorized(pol, body.approver):
        raise HTTPException(
            status_code=403,
            detail=f"Approver '{body.approver}' is not on the FlagTrace allow-list",
        )

    row = db.execute(
        select(IncidentFixProposal).where(IncidentFixProposal.incident_id == incident_id)
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Fix proposal for incident {incident_id} not found")
    if not row.verify_passed:
        raise HTTPException(
            status_code=409,
            detail="Cannot approve fix patch that failed sandbox verification",
        )

    row.status = "APPROVED_APPLIED"
    row.applied_by = f"{body.approver} ({body.channel})"
    row.applied_at = datetime.now(UTC)
    db.commit()
    db.refresh(row)
    return fix_proposal_to_out(row)


@router.get("/incidents/{incident_id}/series", response_model=IncidentSeriesOut)
def get_incident_series(
    incident_id: int,
    sli: str = Query(default="error_rate"),
    minutes: int = Query(default=30, ge=5, le=360),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> IncidentSeriesOut:
    """Proxied Prometheus range query per variation + timeline markers for incident charts."""
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")

    runs = (
        db.execute(
            select(GuardrailRun).where(GuardrailRun.incident_id == inc.id).order_by(asc(GuardrailRun.id))
        )
        .scalars()
        .all()
    )
    if not runs:
        return IncidentSeriesOut(
            incident_id=inc.id,
            sli=sli,
            minutes=minutes,
            telemetry_status="BLIND",
            series=[],
            markers=[],
        )

    primary_run = runs[0]
    pol = load_policy(settings.resolved_policy_path())
    guardrail = pol.get_guardrail(primary_run.guardrail)
    control_var = guardrail.control if guardrail else "v1"
    variants = sorted({control_var, primary_run.variant})

    prom = PrometheusConnector(settings)
    safe_flag = sanitize_label(primary_run.flag, "flag")

    series_list: list[VariantSeries] = []
    any_reachable = False
    for var in variants:
        safe_var = sanitize_label(var, "variant")
        if sli == "p95_latency":
            promql = f'histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{{flag="{safe_flag}",variant="{safe_var}"}}[1m]))) * 1000'
        else:
            promql = (
                f'sum(rate(http_requests_total{{status=~"5..",flag="{safe_flag}",variant="{safe_var}"}}[1m])) / '
                f'clamp_min(sum(rate(http_requests_total{{flag="{safe_flag}",variant="{safe_var}"}}[1m])), 1)'
            )
        ok, pts = prom.query_range_series(promql, minutes=minutes, step="15s")
        if ok and pts:
            any_reachable = True
        series_list.append(
            VariantSeries(
                variant=var,
                points=[SeriesPoint(ts=p.ts, value=p.value) for p in pts],
            )
        )

    # Build timeline markers (flag changes, deploys, breaches, reverts, recovery)
    markers: list[TimelineMarker] = []
    now = datetime.now(UTC)
    window_start = now - timedelta(minutes=minutes)

    flag_events = (
        db.execute(
            select(FlagEvent)
            .where(FlagEvent.env == inc.env, FlagEvent.received_at >= window_start)
            .order_by(asc(FlagEvent.received_at))
        )
        .scalars()
        .all()
    )
    for ev in flag_events:
        markers.append(
            TimelineMarker(
                ts=ev.source_ts or ev.received_at,
                kind="flag_change",
                label=f"{ev.flag} {ev.action}",
                actor=ev.actor,
            )
        )

    ext_events = (
        db.execute(
            select(ExternalEvent)
            .where(ExternalEvent.env == inc.env, ExternalEvent.ts >= window_start)
            .order_by(asc(ExternalEvent.ts))
        )
        .scalars()
        .all()
    )
    for ext in ext_events:
        markers.append(
            TimelineMarker(
                ts=ext.ts,
                kind="deploy",
                label=f"{ext.kind}: {ext.service} {ext.ref}",
                actor=ext.actor,
            )
        )

    run_ids = [r.id for r in runs]
    transitions = (
        db.execute(
            select(StateTransition)
            .where(StateTransition.run_id.in_(run_ids))
            .order_by(asc(StateTransition.created_at))
        )
        .scalars()
        .all()
    )
    for tr in transitions:
        if tr.to_state == "BREACHED":
            markers.append(
                TimelineMarker(ts=tr.created_at, kind="breach", label="Guardrail BREACHED", actor=tr.actor)
            )
        elif tr.to_state == "RECOVERING":
            markers.append(
                TimelineMarker(ts=tr.created_at, kind="revert", label="Restore applied", actor=tr.actor)
            )
        elif tr.to_state == "RESOLVED":
            markers.append(
                TimelineMarker(ts=tr.created_at, kind="recovery", label="Recovery verified", actor=tr.actor)
            )

    conflict_rows = (
        db.execute(
            select(Recovery)
            .where(Recovery.run_id.in_(run_ids), Recovery.result == "CONFLICT")
            .order_by(asc(Recovery.created_at))
        )
        .scalars()
        .all()
    )
    for conf in conflict_rows:
        markers.append(
            TimelineMarker(
                ts=conf.created_at,
                kind="conflict",
                label="Rollback blocked (hash conflict)",
                actor="system:recovery",
            )
        )

    markers.sort(key=lambda m: m.ts if m.ts.tzinfo else m.ts.replace(tzinfo=UTC))

    return IncidentSeriesOut(
        incident_id=inc.id,
        sli=sli,
        minutes=minutes,
        telemetry_status="OK" if any_reachable else "BLIND",
        series=series_list,
        markers=markers,
        grafana_url=build_grafana_explore_url(
            settings.grafana_url, primary_run.flag, primary_run.variant, inc.opened_at, inc.closed_at
        ),
    )
