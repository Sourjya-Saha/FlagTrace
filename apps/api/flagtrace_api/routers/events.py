"""Unified timeline, external events, Flag Explorer, and standalone series endpoints."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from flagtrace_api.collector.service import create_external_event
from flagtrace_api.config import Settings, get_settings
from flagtrace_api.connectors.prometheus import PrometheusConnector, sanitize_label
from flagtrace_api.db import get_db
from flagtrace_api.export.experiments import build_experiment_lens
from flagtrace_api.models import ExternalEvent, FlagEvent, GuardrailRun, Rollout, Snapshot
from flagtrace_api.policy.schema import load_policy
from flagtrace_api.routers.deps import (
    build_grafana_explore_url,
    event_to_out,
    external_to_out,
    require_api_key,
    run_to_out,
    snapshot_to_out,
)
from flagtrace_api.schemas import (
    EventListResponse,
    ExperimentLensOut,
    ExternalEventCreate,
    ExternalEventOut,
    FlagExplorerItemOut,
    FlagHistoryOut,
    SeriesPoint,
    TelemetrySeriesOut,
    TimelineMarker,
    VariantSeries,
)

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


@router.get("/flags", response_model=list[FlagExplorerItemOut])
def list_flag_explorer(
    env: str | None = Query(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[FlagExplorerItemOut]:
    """Flag Explorer summary for all watched/observed (env, flag) pairs."""
    pol = load_policy(settings.resolved_policy_path())
    stmt = select(FlagEvent)
    if env:
        stmt = stmt.where(FlagEvent.env == env)
    all_events = db.execute(stmt.order_by(desc(FlagEvent.id))).scalars().all()

    seen: set[tuple[str, str]] = set()
    items: list[FlagExplorerItemOut] = []

    for ev in all_events:
        key = (ev.env, ev.flag)
        if key in seen:
            continue
        seen.add(key)

        matched = pol.match_guardrails(ev.flag, ev.env)
        gr = matched[0] if matched else None

        latest_snap = db.execute(
            select(Snapshot)
            .where(Snapshot.env == ev.env, Snapshot.flag == ev.flag)
            .order_by(desc(Snapshot.id))
            .limit(1)
        ).scalar_one_or_none()
        latest_run = db.execute(
            select(GuardrailRun)
            .where(GuardrailRun.env == ev.env, GuardrailRun.flag == ev.flag)
            .order_by(desc(GuardrailRun.id))
            .limit(1)
        ).scalar_one_or_none()
        active_rollout = db.execute(
            select(Rollout)
            .where(
                Rollout.env == ev.env,
                Rollout.flag == ev.flag,
                Rollout.state.in_(["RUNNING", "PAUSED", "BREACHED"]),
            )
            .order_by(desc(Rollout.id))
            .limit(1)
        ).scalar_one_or_none()

        items.append(
            FlagExplorerItemOut(
                env=ev.env,
                flag=ev.flag,
                guardrail=gr.name if gr else None,
                mode=gr.action.mode if gr else None,
                latest_event=event_to_out(db, ev),
                latest_snapshot=snapshot_to_out(latest_snap) if latest_snap else None,
                latest_run_id=latest_run.id if latest_run else None,
                latest_run_state=latest_run.state if latest_run else None,
                active_rollout_id=active_rollout.id if active_rollout else None,
            )
        )

    # Also include policy-watched concrete flags with no events yet
    for g in pol.guardrails:
        for e_name in g.environments:
            if env and e_name != env:
                continue
            for f_pat in g.flags:
                if "*" in f_pat or "?" in f_pat or (e_name, f_pat) in seen:
                    continue
                seen.add((e_name, f_pat))
                items.append(
                    FlagExplorerItemOut(
                        env=e_name,
                        flag=f_pat,
                        guardrail=g.name,
                        mode=g.action.mode,
                    )
                )

    return items


@router.get("/flags/{flag}/history", response_model=FlagHistoryOut)
def get_flag_history(
    flag: str,
    env: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FlagHistoryOut:
    """Return events, provenance snapshots, and guardrail runs for a specific flag."""
    ev_stmt = select(FlagEvent).where(FlagEvent.flag == flag)
    run_stmt = select(GuardrailRun).where(GuardrailRun.flag == flag)
    if env:
        ev_stmt = ev_stmt.where(FlagEvent.env == env)
        run_stmt = run_stmt.where(GuardrailRun.env == env)
    ev_rows = db.execute(ev_stmt.order_by(desc(FlagEvent.id)).limit(limit)).scalars().all()
    run_rows = db.execute(run_stmt.order_by(desc(GuardrailRun.id)).limit(limit)).scalars().all()
    return FlagHistoryOut(
        flag=flag,
        env=env,
        events=[event_to_out(db, ev) for ev in ev_rows],
        runs=[run_to_out(db, r, settings) for r in run_rows],
    )


@router.get("/flags/{flag}/reliability", response_model=ExperimentLensOut)
def get_flag_reliability(
    flag: str,
    env: str = Query(default="production"),
    minutes: int = Query(default=5, ge=1, le=360),
    settings: Settings = Depends(get_settings),
) -> ExperimentLensOut:
    """Return per-variation reliability SLIs and optional conversion for a flag."""
    pol = load_policy(settings.resolved_policy_path())
    lenses = build_experiment_lens(policy=pol, settings=settings)
    match = next((x for x in lenses if x.flag == flag and x.environment == env), None)
    if match is not None:
        return match
    # Dynamically evaluate using matched guardrail even if flag wasn't listed in policy.experiments
    from flagtrace_api.policy.schema import ExperimentPolicy

    gr = pol.match_guardrails(flag, env)
    gr_name = gr[0].name if gr else (pol.guardrails[0].name if pol.guardrails else "")
    ctrl = gr[0].control if gr else "v1"
    temp_pol = pol.model_copy(
        update={
            "experiments": [
                ExperimentPolicy(
                    flag=flag, environment=env, control=ctrl, treatments=["v2"], guardrail=gr_name
                )
            ]
        }
    )
    dynamic = build_experiment_lens(policy=temp_pol, settings=settings)
    if dynamic:
        return dynamic[0]
    from fastapi import HTTPException

    raise HTTPException(status_code=404, detail=f"No guardrail configured for {env}/{flag}")


@router.get("/series", response_model=TelemetrySeriesOut)
def get_flag_series(
    flag: str = Query(...),
    env: str = Query(default="production"),
    sli: str = Query(default="error_rate"),
    minutes: int = Query(default=30, ge=5, le=360),
    variants: list[str] = Query(default=["v1", "v2"]),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TelemetrySeriesOut:
    """Standalone per-variation chart data + timeline markers for any flag."""
    prom = PrometheusConnector(settings)
    safe_flag = sanitize_label(flag, "flag")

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
            VariantSeries(variant=var, points=[SeriesPoint(ts=p.ts, value=p.value) for p in pts])
        )

    now = datetime.now(UTC)
    window_start = now - timedelta(minutes=minutes)
    markers: list[TimelineMarker] = []

    flag_events = (
        db.execute(
            select(FlagEvent)
            .where(FlagEvent.env == env, FlagEvent.received_at >= window_start)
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
            .where(ExternalEvent.env == env, ExternalEvent.ts >= window_start)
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

    markers.sort(key=lambda m: m.ts if m.ts.tzinfo else m.ts.replace(tzinfo=UTC))
    return TelemetrySeriesOut(
        flag=flag,
        env=env,
        sli=sli,
        minutes=minutes,
        telemetry_status="OK" if any_reachable else "BLIND",
        series=series_list,
        markers=markers,
        grafana_url=build_grafana_explore_url(settings.grafana_url, flag, None, window_start, now),
    )
