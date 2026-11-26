"""Postmortem Markdown export, JSON audit export, and Experiment Reliability Lens."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from flagtrace_api.config import Settings, get_settings
from flagtrace_api.db import get_db
from flagtrace_api.export.experiments import build_experiment_lens
from flagtrace_api.export.postmortem import render_incident_postmortem
from flagtrace_api.models import (
    Approval,
    ExternalEvent,
    FlagEvent,
    GuardrailRun,
    Incident,
    Recovery,
    Suspect,
)
from flagtrace_api.policy.schema import load_policy
from flagtrace_api.routers.deps import (
    approval_to_out,
    event_to_out,
    external_to_out,
    recovery_to_out,
    suspect_to_out,
)
from flagtrace_api.schemas import AuditExportOut, ExperimentLensOut, IncidentSummaryOut

router = APIRouter(tags=["export"])


@router.get("/export/postmortem/{incident_id}", response_class=PlainTextResponse)
def export_postmortem(
    incident_id: int,
    db: Session = Depends(get_db),
) -> PlainTextResponse:
    """Export an evidence-backed Markdown postmortem report for an incident."""
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
    md = render_incident_postmortem(db, inc)
    return PlainTextResponse(content=md, media_type="text/markdown; charset=utf-8")


@router.get("/export/audit", response_model=AuditExportOut)
def export_audit(
    limit: int = 100,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuditExportOut:
    """Export JSON audit bundle across events, incidents, approvals, and recoveries."""
    pol = load_policy(settings.resolved_policy_path())
    cap = min(500, max(1, limit))

    events = db.execute(select(FlagEvent).order_by(desc(FlagEvent.id)).limit(cap)).scalars().all()
    externals = db.execute(select(ExternalEvent).order_by(desc(ExternalEvent.id)).limit(cap)).scalars().all()
    incidents = db.execute(select(Incident).order_by(desc(Incident.id)).limit(cap)).scalars().all()
    approvals = db.execute(select(Approval).order_by(desc(Approval.id)).limit(cap)).scalars().all()
    recoveries = db.execute(select(Recovery).order_by(desc(Recovery.id)).limit(cap)).scalars().all()

    inc_summaries: list[IncidentSummaryOut] = []
    for inc in incidents:
        top_s = db.execute(
            select(Suspect).where(Suspect.incident_id == inc.id).order_by(desc(Suspect.score)).limit(1)
        ).scalar_one_or_none()
        run_cnt = db.execute(select(GuardrailRun).where(GuardrailRun.incident_id == inc.id)).scalars().all()
        inc_summaries.append(
            IncidentSummaryOut(
                id=inc.id,
                env=inc.env,
                title=inc.title,
                opened_at=inc.opened_at,
                closed_at=inc.closed_at,
                status=inc.status,
                resolution=inc.resolution,
                top_suspect=suspect_to_out(top_s) if top_s else None,
                run_count=len(run_cnt),
            )
        )

    return AuditExportOut(
        exported_at=datetime.now(UTC),
        policy_version=pol.version,
        events=[event_to_out(db, e) for e in events],
        external_events=[external_to_out(x) for x in externals],
        incidents=inc_summaries,
        approvals=[approval_to_out(a) for a in approvals],
        recoveries=[recovery_to_out(r) for r in recoveries],
    )


@router.get("/experiments", response_model=list[ExperimentLensOut])
def list_experiments(settings: Settings = Depends(get_settings)) -> list[ExperimentLensOut]:
    """Return F17 Experiment Reliability Lens per variation for configured experiments."""
    return build_experiment_lens(settings=settings)
