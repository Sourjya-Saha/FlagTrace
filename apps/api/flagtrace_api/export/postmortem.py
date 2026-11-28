"""F14 Markdown postmortem generator (evidence-backed, lists missing info, never invents root cause)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import asc, select
from sqlalchemy.orm import Session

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
    Snapshot,
    StateTransition,
    Suspect,
)


def _fmt_ts(dt: datetime | None) -> str:
    if dt is None:
        return "unknown"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).strftime("%H:%M:%S UTC")


def render_incident_postmortem(db: Session, incident: Incident) -> str:
    """Render an evidence-backed Markdown postmortem for an incident."""
    runs = (
        db.execute(
            select(GuardrailRun).where(GuardrailRun.incident_id == incident.id).order_by(asc(GuardrailRun.id))
        )
        .scalars()
        .all()
    )
    run_ids = [r.id for r in runs]
    event_ids = [r.event_id for r in runs]

    events = (
        db.execute(select(FlagEvent).where(FlagEvent.id.in_(event_ids)).order_by(asc(FlagEvent.id)))
        .scalars()
        .all()
        if event_ids
        else []
    )
    snapshots = (
        db.execute(select(Snapshot).where(Snapshot.event_id.in_(event_ids)).order_by(asc(Snapshot.id)))
        .scalars()
        .all()
        if event_ids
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
    assessments = (
        db.execute(
            select(Assessment)
            .where(Assessment.run_id.in_(run_ids))
            .order_by(asc(Assessment.created_at), asc(Assessment.id))
        )
        .scalars()
        .all()
        if run_ids
        else []
    )
    approvals = (
        db.execute(select(Approval).where(Approval.run_id.in_(run_ids)).order_by(asc(Approval.ts)))
        .scalars()
        .all()
        if run_ids
        else []
    )
    recoveries = (
        db.execute(select(Recovery).where(Recovery.run_id.in_(run_ids)).order_by(asc(Recovery.created_at)))
        .scalars()
        .all()
        if run_ids
        else []
    )
    suspects = (
        db.execute(select(Suspect).where(Suspect.incident_id == incident.id).order_by(Suspect.score.desc()))
        .scalars()
        .all()
    )

    lookback_start = (
        incident.opened_at.replace(tzinfo=UTC) if incident.opened_at.tzinfo is None else incident.opened_at
    ) - timedelta(hours=1)
    ext_events = (
        db.execute(
            select(ExternalEvent)
            .where(ExternalEvent.env == incident.env, ExternalEvent.ts >= lookback_start)
            .order_by(asc(ExternalEvent.ts))
        )
        .scalars()
        .all()
    )

    opened_str = _fmt_ts(incident.opened_at)
    closed_str = _fmt_ts(incident.closed_at) if incident.closed_at else "open"

    timeline_entries: list[tuple[datetime, str]] = []
    for ext in ext_events:
        ts = ext.ts if ext.ts.tzinfo else ext.ts.replace(tzinfo=UTC)
        timeline_entries.append(
            (ts, f"{_fmt_ts(ts)}  {ext.kind:<10} {ext.service} {ext.ref} [external event]")
        )
    for ev in events:
        ts = ev.source_ts or ev.received_at
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        before_s = next((s for s in snapshots if s.event_id == ev.id and s.phase == "before"), None)
        snap_tag = (
            f"[{ev.source}, snapshot {before_s.completeness} ({before_s.provenance})]"
            if before_s
            else f"[{ev.source}]"
        )
        timeline_entries.append((ts, f"{_fmt_ts(ts)}  {ev.actor:<10} {ev.action} {ev.flag} {snap_tag}"))
    for tr in transitions:
        ts = tr.created_at if tr.created_at.tzinfo else tr.created_at.replace(tzinfo=UTC)
        if tr.to_state in ("BREACHED", "RESOLVED", "ESCALATED", "INCONCLUSIVE", "DISMISSED"):
            timeline_entries.append(
                (
                    ts,
                    f"{_fmt_ts(ts)}  {tr.actor:<10} {tr.to_state} (policy v{tr.policy_version}): {tr.reason or ''}",
                )
            )
    for ap in approvals:
        ts = ap.ts if ap.ts.tzinfo else ap.ts.replace(tzinfo=UTC)
        auth_tag = "authorized" if ap.authorized else "DENIED"
        timeline_entries.append(
            (
                ts,
                f"{_fmt_ts(ts)}  {ap.approver:<10} {ap.decision} {ap.strategy} via {ap.channel} [{auth_tag}]",
            )
        )
    for rec in recoveries:
        ts = rec.created_at if rec.created_at.tzinfo else rec.created_at.replace(tzinfo=UTC)
        timeline_entries.append(
            (
                ts,
                f"{_fmt_ts(ts)}  system     recovery {rec.strategy} -> {rec.result} "
                f"(config_verified={rec.config_verified}, health_verified={rec.health_verified})",
            )
        )

    timeline_entries.sort(key=lambda x: x[0])

    missing: list[str] = []
    for ev in events:
        if ev.unknown_fields:
            missing.append(f"event #{ev.id} ({ev.flag}): unknown fields {', '.join(ev.unknown_fields)}")
    for s in snapshots:
        if s.phase == "before" and s.completeness != "COMPLETE":
            missing.append(
                f"snapshot #{s.id} ({s.flag}): {s.completeness} ({s.provenance}) — {s.chain_note or 'incomplete'}"
            )
    blind_count = sum(1 for a in assessments if a.verdict == "BLIND")
    inc_count = sum(1 for a in assessments if a.verdict == "INCONCLUSIVE")
    if blind_count:
        missing.append(f"{blind_count} telemetry assessment(s) were BLIND (Prometheus unreachable/empty)")
    if inc_count:
        missing.append(f"{inc_count} telemetry assessment(s) were INCONCLUSIVE (low samples or coverage)")
    low_cov = [a.coverage for a in assessments if a.coverage is not None and a.coverage < 1.0]
    if low_cov:
        missing.append(f"Minimum attribution coverage observed: {min(low_cov):.1%}")

    lines = [
        f"# Incident INC-{incident.id:04d}: {incident.title}",
        f"Status: {incident.status} | Detected: {opened_str} | Closed: {closed_str} | Causality: not established",
        "",
        "## Timeline",
    ]
    if timeline_entries:
        lines.extend(entry for _, entry in timeline_entries)
    else:
        lines.append("(no timeline events recorded)")

    lines.append("")
    if suspects:
        suspect_str = " | ".join(f"{s.label} {s.score:.1f} ({s.reading})" for s in suspects)
        lines.append("## Suspects considered (heuristic ranking, not causation)")
        lines.append(suspect_str)
    else:
        lines.append("## Suspects considered")
        lines.append("none recorded")

    lines.append("")
    triage = db.execute(
        select(IncidentTriage).where(IncidentTriage.incident_id == incident.id)
    ).scalar_one_or_none()
    if triage is not None:
        lines.append(f"## AI Triage Brief ({triage.model}, {triage.source_mode}, read-only)")
        lines.append(f"- Code path: {triage.code_path}")
        lines.append(f"- Fault mechanism: {triage.fault_mechanism}")
        lines.append(f"- Blast radius & red herrings: {triage.blast_radius}")
        lines.append(f"- Conflict & safety: {triage.conflict_status}")
        lines.append(f"- Recommended human action: {triage.recommendation}")
        lines.append("")

    fix = db.execute(
        select(IncidentFixProposal).where(IncidentFixProposal.incident_id == incident.id)
    ).scalar_one_or_none()
    if fix is not None:
        lines.append(f"## Sandbox Fix Proposal ({fix.model})")
        lines.append(f"- Target file: `{fix.target_file}`")
        lines.append(f"- Sandbox pytest verified: `{fix.verify_passed}`")
        lines.append(f"- Approval status: `{fix.status}`" + (f" by `{fix.applied_by}`" if fix.applied_by else ""))
        lines.append("")

    lines.append("## Missing information")
    if missing:
        lines.extend(f"- {m}" for m in missing)
    else:
        lines.append("none")

    lines.append("")
    lines.append("## Verification & Resolution")
    lines.append(incident.resolution or incident.summary or "Pending verification / human follow-up.")
    return "\n".join(lines) + "\n"
