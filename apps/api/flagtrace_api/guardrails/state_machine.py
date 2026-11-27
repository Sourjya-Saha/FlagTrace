"""Incident and Guardrail State Machine (F7, F9, F12)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from flagtrace_api.config import Settings, get_settings
from flagtrace_api.connectors.prometheus import PrometheusConnector
from flagtrace_api.metrics import ASSESSMENT_VERDICTS, GUARDRAIL_BREACHES
from flagtrace_api.models import (
    Assessment,
    ExternalEvent,
    FlagEvent,
    GuardrailRun,
    Incident,
    Recovery,
    StateTransition,
    Suspect,
)
from flagtrace_api.policy.schema import FlagTracePolicy, GuardrailPolicy, load_policy
from flagtrace_api.snapshots.canonical import canonicalize_feature_state, hash_canonical_state
from flagtrace_api.snapshots.flagsmith_client import FlagsmithClient, FlagsmithError
from flagtrace_api.snapshots.service import get_event_snapshots
from flagtrace_api.stats.bayesian import (
    BayesianEvalResult,
    evaluate_boolean_before_after,
    evaluate_error_rate_sli,
    evaluate_latency_threshold,
)
from flagtrace_api.stats.ranking import SuspectCandidate, rank_suspects


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def transition_run(
    db: Session,
    run: GuardrailRun,
    to_state: str,
    actor: str,
    policy_version: int,
    reason: str,
    evidence: dict[str, Any] | None = None,
) -> None:
    """Persist a state machine transition with actor, evidence, and policy version."""
    from_state = run.state
    run.state = to_state
    run.reason = reason
    if to_state in ("HEALTHY", "INCONCLUSIVE", "DISMISSED", "RESOLVED", "ESCALATED"):
        if run.ended_at is None:
            run.ended_at = datetime.now(UTC)
    db.add(
        StateTransition(
            run_id=run.id,
            from_state=from_state,
            to_state=to_state,
            actor=actor,
            policy_version=policy_version,
            reason=reason,
            evidence_json=evidence or {},
        )
    )


def _find_or_create_incident(
    db: Session,
    run: GuardrailRun,
    summary: str,
) -> Incident:
    """Simple grouping rule: same environment + currently open incident -> group together."""
    open_inc = db.execute(
        select(Incident)
        .where(
            Incident.env == run.env,
            Incident.status.in_(["OPEN", "AWAITING_OK", "RECOVERING", "VERIFYING"]),
        )
        .order_by(desc(Incident.opened_at))
        .limit(1)
    ).scalar_one_or_none()

    if open_inc is not None:
        run.incident_id = open_inc.id
        return open_inc

    inc = Incident(
        env=run.env,
        title=f"{run.flag} guardrail breach in {run.env} ({run.guardrail})",
        status="OPEN",
        summary=summary,
    )
    db.add(inc)
    db.flush()
    run.incident_id = inc.id
    return inc


def _build_and_save_suspects(
    db: Session,
    incident: Incident,
    breaching_run: GuardrailRun,
    breach_p_worse: float,
    policy: FlagTracePolicy,
    prom: PrometheusConnector,
) -> None:
    """Rank all flag changes and deploys in the lookback window for this incident."""
    now = datetime.now(UTC)
    lookback_start = now - timedelta(seconds=policy.defaults.lookback_s())
    window = policy.defaults.window

    recent_events = (
        db.execute(
            select(FlagEvent)
            .where(FlagEvent.env == incident.env, FlagEvent.received_at >= lookback_start)
            .order_by(desc(FlagEvent.received_at))
        )
        .scalars()
        .all()
    )

    recent_externals = (
        db.execute(
            select(ExternalEvent)
            .where(ExternalEvent.env == incident.env, ExternalEvent.ts >= lookback_start)
            .order_by(desc(ExternalEvent.ts))
        )
        .scalars()
        .all()
    )

    candidates: list[SuspectCandidate] = []
    guardrail = policy.get_guardrail(breaching_run.guardrail)

    for ev in recent_events:
        ev_ts = _ensure_utc(ev.source_ts or ev.received_at)
        mins_ago = max(0.0, (now - ev_ts).total_seconds() / 60.0)

        if ev.id == breaching_run.event_id:
            ev_p = breach_p_worse
            exposure = prom.fetch_exposure_share(ev.flag, breaching_run.variant, window)
            if exposure <= 0:
                # Fallback from snapshot allocation if Prometheus didn't return total
                _, after_s = get_event_snapshots(db, ev.id)
                if after_s:
                    for v in after_s.state_json.get("variants", []):
                        if v.get("value") == breaching_run.variant:
                            exposure = float(v.get("percentage_allocation", 50)) / 100.0
                if exposure <= 0:
                    exposure = 0.5
            reasons = [
                f"Flag '{ev.flag}' changed by {ev.actor}; P(worse)={ev_p:.3f} across {breaching_run.consecutive_breaches} looks"
            ]
        else:
            # Check latest assessment on any run for this event
            other_run = db.execute(
                select(GuardrailRun)
                .where(GuardrailRun.event_id == ev.id)
                .order_by(desc(GuardrailRun.id))
                .limit(1)
            ).scalar_one_or_none()
            ev_p = 0.15
            exposure = 0.5
            if other_run is not None:
                latest_assess = db.execute(
                    select(Assessment)
                    .where(Assessment.run_id == other_run.id, Assessment.p_worse.is_not(None))
                    .order_by(desc(Assessment.id))
                    .limit(1)
                ).scalar_one_or_none()
                if latest_assess and latest_assess.p_worse is not None:
                    ev_p = float(latest_assess.p_worse)
                exposure = prom.fetch_exposure_share(ev.flag, other_run.variant, window) or 0.5
            elif guardrail is not None and guardrail.slis:
                # Query Prometheus independently for this unrelated flag
                err_sli = next((s for s in guardrail.slis if not s.threshold_only), None)
                if err_sli and err_sli.errors_query and err_sli.total_query:
                    r_a, d_a, ea, na, _ = prom.fetch_error_counts(
                        err_sli.errors_query, err_sli.total_query, ev.flag, guardrail.control, window
                    )
                    r_b, d_b, eb, nb, _ = prom.fetch_error_counts(
                        err_sli.errors_query, err_sli.total_query, ev.flag, "v2", window
                    )
                    if r_a and r_b and d_a and d_b and min(na, nb) > 0:
                        res = evaluate_error_rate_sli(ea, na, eb, nb, min_n=10)
                        if res.p_worse is not None:
                            ev_p = res.p_worse
                    exposure = prom.fetch_exposure_share(ev.flag, "v2", window) or 1.0
            reasons = [f"Concurrent flag change '{ev.flag}' by {ev.actor} ({mins_ago:.1f}m ago)"]

        candidates.append(
            SuspectCandidate(
                label=f"{ev.flag} ({ev.action})",
                kind="flag",
                evidence=ev_p,
                minutes_ago=mins_ago,
                exposure=exposure,
                event_id=ev.id,
                reasons=reasons,
            )
        )

    for ext in recent_externals:
        ext_ts = _ensure_utc(ext.ts)
        mins_ago = max(0.0, (now - ext_ts).total_seconds() / 60.0)
        # Deploys have no per-variation error spike unless telemetry ties to them; use modest baseline evidence
        ext_evidence = float(ext.details_json.get("evidence_hint", 0.18))
        candidates.append(
            SuspectCandidate(
                label=f"{ext.kind} {ext.service} {ext.ref}",
                kind="deploy",
                evidence=ext_evidence,
                minutes_ago=mins_ago,
                exposure=1.0,
                external_event_id=ext.id,
                reasons=[f"External {ext.kind} event for {ext.service} ({ext.ref}) {mins_ago:.1f}m ago"],
            )
        )

    ranked, _ = rank_suspects(candidates)

    # Replace suspect list for incident with fresh ranking
    db.query(Suspect).filter(Suspect.incident_id == incident.id).delete()
    alt_summary = [
        {"label": r.label, "kind": r.kind, "score": r.score, "reading": r.reading} for r in ranked[1:5]
    ]
    for r in ranked:
        db.add(
            Suspect(
                incident_id=incident.id,
                event_id=r.event_id,
                external_event_id=r.external_event_id,
                label=r.label,
                kind=r.kind,
                score=r.score,
                p_worse=r.p_worse,
                proximity=r.proximity,
                exposure=r.exposure,
                reading=r.reading,
                reasons_json=r.reasons,
                alternatives_json=alt_summary if r == ranked[0] else [],
            )
        )


def _evaluate_guardrail_slis(
    db: Session,
    run: GuardrailRun,
    guardrail: GuardrailPolicy,
    policy: FlagTracePolicy,
    prom: PrometheusConnector,
    settings: Settings,
    window_override: str | None = None,
) -> tuple[str, float | None, str]:
    """Run all SLIs for a single look and persist Assessment rows."""
    params = policy.effective_params(guardrail)
    window = window_override or params["window"]
    min_samples = params["min_samples"]
    min_cov = params["min_attribution_coverage"]

    coverage = prom.fetch_attribution_coverage(run.flag, window)
    verdicts: list[str] = []
    reasons: list[str] = []
    max_p_worse: float | None = None
    last_n_a, last_n_b = 0, 0

    for sli in guardrail.slis:
        if sli.boolean_mode and not sli.threshold_only:
            assert sli.errors_query and sli.total_query
            event_ts = _ensure_utc(run.started_at)
            pre_ts = event_ts - timedelta(seconds=params["window_s"])
            h24_ts = datetime.now(UTC) - timedelta(hours=24)

            r_p, d_p, ep, np_cnt, err_p_msg = prom.fetch_error_counts(
                sli.errors_query, sli.total_query, run.flag, run.variant, window
            )
            r_b, d_b, eb, nb, _ = prom.fetch_error_counts(
                sli.errors_query, sli.total_query, run.flag, run.variant, window, at_time=pre_ts
            )
            r_24, d_24, e24, n24, _ = prom.fetch_error_counts(
                sli.errors_query, sli.total_query, run.flag, run.variant, window, at_time=h24_ts
            )
            last_n_a, last_n_b = nb, np_cnt
            if not r_p:
                ev_res = BayesianEvalResult(
                    verdict="BLIND",
                    p_worse=None,
                    control_rate=None,
                    treatment_rate=None,
                    reason=f"Prometheus unreachable: {err_p_msg}",
                )
            elif not d_p or not d_b or not d_24 or not r_b or not r_24:
                ev_res = BayesianEvalResult(
                    verdict="INCONCLUSIVE",
                    p_worse=None,
                    control_rate=(eb / nb) if nb > 0 else None,
                    treatment_rate=(ep / np_cnt) if np_cnt > 0 else None,
                    reason="Missing baseline or 24h reference window for boolean flag",
                )
            else:
                ev_res = evaluate_boolean_before_after(
                    baseline_err=eb,
                    baseline_n=nb,
                    h24_err=e24,
                    h24_n=n24,
                    post_err=ep,
                    post_n=np_cnt,
                    p_min=sli.breach.p_worse or 0.99,
                    rel=sli.breach.rel_increase,
                    absd=sli.breach.abs_increase or 0.005,
                    min_n=min_samples,
                    draws=settings.flagtrace_bayesian_draws,
                    seed=settings.flagtrace_bayesian_seed,
                )
            ASSESSMENT_VERDICTS.labels(sli=sli.name, verdict=ev_res.verdict).inc()
            db.add(
                Assessment(
                    run_id=run.id,
                    sli=sli.name,
                    variant=run.variant,
                    n=np_cnt,
                    errors=ep,
                    value=ev_res.treatment_rate,
                    control_n=nb,
                    control_errors=eb,
                    control_value=ev_res.control_rate,
                    p_worse=ev_res.p_worse,
                    verdict=ev_res.verdict,
                    coverage=coverage,
                    window=window,
                    reason=ev_res.reason,
                )
            )
            verdicts.append(ev_res.verdict)
            reasons.append(f"{sli.name}: {ev_res.reason}")
            if ev_res.p_worse is not None:
                max_p_worse = max(max_p_worse or 0.0, ev_res.p_worse)
        elif not sli.threshold_only:
            assert sli.errors_query and sli.total_query
            r_a, d_a, ea, na, err_a_msg = prom.fetch_error_counts(
                sli.errors_query, sli.total_query, run.flag, guardrail.control, window
            )
            r_b, d_b, eb, nb, err_b_msg = prom.fetch_error_counts(
                sli.errors_query, sli.total_query, run.flag, run.variant, window
            )
            last_n_a, last_n_b = na, nb

            if not r_a or not r_b:
                ev_res = BayesianEvalResult(
                    verdict="BLIND",
                    p_worse=None,
                    control_rate=None,
                    treatment_rate=None,
                    reason=f"Prometheus unreachable: {err_a_msg or err_b_msg}",
                )
            elif not d_a or not d_b:
                ev_res = BayesianEvalResult(
                    verdict="BLIND",
                    p_worse=None,
                    control_rate=None,
                    treatment_rate=None,
                    reason="Empty Prometheus query result (BLIND); silence is never healthy",
                )
            else:
                ev_res = evaluate_error_rate_sli(
                    err_a=ea,
                    n_a=na,
                    err_b=eb,
                    n_b=nb,
                    p_min=sli.breach.p_worse or 0.99,
                    rel=sli.breach.rel_increase,
                    absd=sli.breach.abs_increase or 0.005,
                    min_n=min_samples,
                    coverage=coverage,
                    min_coverage=min_cov,
                    draws=settings.flagtrace_bayesian_draws,
                    seed=settings.flagtrace_bayesian_seed,
                )

            ASSESSMENT_VERDICTS.labels(sli=sli.name, verdict=ev_res.verdict).inc()
            db.add(
                Assessment(
                    run_id=run.id,
                    sli=sli.name,
                    variant=run.variant,
                    n=nb,
                    errors=eb,
                    value=ev_res.treatment_rate,
                    control_n=na,
                    control_errors=ea,
                    control_value=ev_res.control_rate,
                    p_worse=ev_res.p_worse,
                    verdict=ev_res.verdict,
                    coverage=coverage,
                    window=window,
                    reason=ev_res.reason,
                )
            )
            verdicts.append(ev_res.verdict)
            reasons.append(f"{sli.name}: {ev_res.reason}")
            if ev_res.p_worse is not None:
                max_p_worse = max(max_p_worse or 0.0, ev_res.p_worse)
        else:
            if not sli.latency_query:
                continue
            r_a, d_a, lat_a, _ = prom.fetch_latency_ms(sli.latency_query, run.flag, guardrail.control, window)
            r_b, d_b, lat_b, _ = prom.fetch_latency_ms(sli.latency_query, run.flag, run.variant, window)
            if not r_a or not r_b or not d_a or not d_b:
                # Don't fail healthy checks if optional latency histogram isn't populated, unless error_rate also missing
                continue
            lat_res = evaluate_latency_threshold(
                control_p95_ms=lat_a,
                treatment_p95_ms=lat_b,
                n_a=last_n_a or min_samples,
                n_b=last_n_b or min_samples,
                rel_increase=sli.breach.rel_increase,
                abs_increase_ms=sli.breach.abs_increase_ms or 150.0,
                min_n=min_samples,
            )
            ASSESSMENT_VERDICTS.labels(sli=sli.name, verdict=lat_res.verdict).inc()
            db.add(
                Assessment(
                    run_id=run.id,
                    sli=sli.name,
                    variant=run.variant,
                    n=last_n_b,
                    errors=0,
                    value=lat_b,
                    control_n=last_n_a,
                    control_errors=0,
                    control_value=lat_a,
                    p_worse=None,
                    verdict=lat_res.verdict,
                    coverage=coverage,
                    window=window,
                    reason=lat_res.reason,
                )
            )
            verdicts.append(lat_res.verdict)
            reasons.append(f"{sli.name}: {lat_res.reason}")

    if "BLIND" in verdicts or not verdicts:
        return "BLIND", max_p_worse, "; ".join(reasons) or "Telemetry BLIND"
    if "BREACH" in verdicts:
        return "BREACH", max_p_worse, "; ".join(reasons)
    if "INCONCLUSIVE" in verdicts:
        return "INCONCLUSIVE", max_p_worse, "; ".join(reasons)
    return "OK", max_p_worse, "; ".join(reasons)


def evaluate_run_step(
    db: Session,
    run: GuardrailRun,
    policy: FlagTracePolicy | None = None,
    prom: PrometheusConnector | None = None,
    flagsmith: FlagsmithClient | None = None,
    settings: Settings | None = None,
) -> GuardrailRun:
    """Advance an OBSERVING or VERIFYING GuardrailRun by one look (idempotent & restart-safe)."""
    cfg = settings or get_settings()
    pol = policy or load_policy(cfg.resolved_policy_path())
    prom_conn = prom or PrometheusConnector(cfg)
    fs_client = flagsmith or FlagsmithClient(cfg)

    guardrail = pol.get_guardrail(run.guardrail)
    if guardrail is None:
        transition_run(
            db,
            run,
            "INCONCLUSIVE",
            "system:engine",
            pol.version,
            f"Guardrail '{run.guardrail}' removed from policy",
        )
        db.commit()
        return run

    params = pol.effective_params(guardrail)
    now = datetime.now(UTC)

    if run.state == "OBSERVING":
        run.looks += 1
        overall, max_pw, summary = _evaluate_guardrail_slis(db, run, guardrail, pol, prom_conn, cfg)

        if overall == "BLIND":
            run.consecutive_breaches = 0
            if run.looks >= params["looks"]:
                transition_run(
                    db,
                    run,
                    "INCONCLUSIVE",
                    "system:engine",
                    pol.version,
                    f"BLIND after {run.looks} looks: {summary}",
                    {"verdict": "BLIND", "looks": run.looks},
                )
            else:
                run.next_check_at = now + timedelta(seconds=params["step_s"])

        elif overall == "INCONCLUSIVE":
            run.consecutive_breaches = 0
            if run.looks >= params["looks"]:
                transition_run(
                    db,
                    run,
                    "INCONCLUSIVE",
                    "system:engine",
                    pol.version,
                    summary,
                    {"verdict": "INCONCLUSIVE", "looks": run.looks},
                )
            else:
                run.next_check_at = now + timedelta(seconds=params["step_s"])

        elif overall == "BREACH":
            run.consecutive_breaches += 1
            if run.consecutive_breaches >= params["looks"]:
                GUARDRAIL_BREACHES.labels(guardrail=run.guardrail, env=run.env, flag=run.flag).inc()
                transition_run(
                    db,
                    run,
                    "BREACHED",
                    "system:engine",
                    pol.version,
                    f"Confirmed breach ({run.consecutive_breaches} consecutive looks): {summary}",
                    {"p_worse": max_pw, "looks": run.looks, "consecutive": run.consecutive_breaches},
                )
                incident = _find_or_create_incident(db, run, summary)
                _build_and_save_suspects(db, incident, run, max_pw or 0.99, pol, prom_conn)

                mode = params["mode"]
                if mode == "observe":
                    transition_run(
                        db,
                        run,
                        "BREACHED",
                        "system:engine",
                        pol.version,
                        "Mode is 'observe' (dry-run): recorded breach without notifying or reverting",
                    )
                elif mode == "notify":
                    incident.status = "OPEN"
                elif mode == "auto":
                    from flagtrace_api.recovery.service import execute_auto_recovery

                    execute_auto_recovery(db, run, pol, fs_client, cfg)
                else:  # approve (default)
                    incident.status = "AWAITING_OK"
                    transition_run(
                        db,
                        run,
                        "AWAITING_OK",
                        "system:engine",
                        pol.version,
                        f"Awaiting human approval from allow-list (expires in {guardrail.action.approval_expiry})",
                    )
            else:
                run.next_check_at = now + timedelta(seconds=params["step_s"])

        else:  # OK
            run.consecutive_breaches = 0
            if run.looks >= params["looks"]:
                transition_run(
                    db,
                    run,
                    "HEALTHY",
                    "system:engine",
                    pol.version,
                    f"Passed {run.looks} clean looks: {summary}",
                    {"looks": run.looks},
                )
            else:
                run.next_check_at = now + timedelta(seconds=params["step_s"])

        db.commit()
        db.refresh(run)
        return run

    if run.state == "VERIFYING":
        return verify_recovery_step(db, run, guardrail, pol, prom_conn, fs_client, cfg)

    return run


def verify_recovery_step(
    db: Session,
    run: GuardrailRun,
    guardrail: GuardrailPolicy,
    policy: FlagTracePolicy,
    prom: PrometheusConnector,
    flagsmith: FlagsmithClient,
    settings: Settings,
) -> GuardrailRun:
    """Verify both Flagsmith configuration hash AND post-restore SLI health (F12)."""
    latest_rec = db.execute(
        select(Recovery).where(Recovery.run_id == run.id).order_by(desc(Recovery.id)).limit(1)
    ).scalar_one_or_none()

    config_ok = False
    config_reason = "No recovery record found"
    if latest_rec is not None:
        if latest_rec.strategy == "disable":
            try:
                live, _ = flagsmith.get_feature_state(run.env, run.flag)
                config_ok = not bool(live.get("enabled", True))
                config_reason = "Flag disabled verified" if config_ok else "Flag still enabled in Flagsmith"
            except FlagsmithError as exc:
                config_reason = f"Failed to verify disabled flag in Flagsmith: {exc}"
        elif latest_rec.to_hash:
            try:
                live, overrides = flagsmith.get_feature_state(run.env, run.flag)
                live_hash = hash_canonical_state(canonicalize_feature_state(live, overrides))
                config_ok = live_hash == latest_rec.to_hash
                config_reason = (
                    f"Configuration hash matches target snapshot ({live_hash[:12]})"
                    if config_ok
                    else f"Config hash mismatch after restore: live={live_hash[:12]} != target={latest_rec.to_hash[:12]}"
                )
            except FlagsmithError as exc:
                config_reason = f"Failed to fetch live state from Flagsmith: {exc}"

    if latest_rec is not None:
        latest_rec.config_verified = config_ok

    post_window = guardrail.action.verify_after or policy.effective_params(guardrail)["window"]
    overall, _, health_summary = _evaluate_guardrail_slis(
        db, run, guardrail, policy, prom, settings, window_override=post_window
    )
    health_ok = overall == "OK"
    if not health_ok and config_ok and overall in ("BLIND", "INCONCLUSIVE"):
        # When a bad variation is reverted to 0% (or disabled), it stops receiving post-restore
        # traffic; verify that control is serving traffic cleanly with no post-restore breach.
        err_sli = next((s for s in guardrail.slis if not s.threshold_only), None)
        if err_sli and err_sli.errors_query and err_sli.total_query:
            r_a, d_a, ea, na, _ = prom.fetch_error_counts(
                err_sli.errors_query, err_sli.total_query, run.flag, guardrail.control, post_window
            )
            r_b, d_b, eb, nb, _ = prom.fetch_error_counts(
                err_sli.errors_query, err_sli.total_query, run.flag, run.variant, post_window
            )
            if r_a and d_a and na >= 10 and (ea / na) <= 0.02 and r_b and (not d_b or nb == 0):
                health_ok = True
                health_summary = (
                    f"Control '{guardrail.control}' healthy ({ea}/{na}, {ea / na:.2%}) over {post_window}; "
                    f"reverted variant '{run.variant}' receiving 0 traffic"
                )
    if latest_rec is not None:
        latest_rec.health_verified = health_ok

    incident = db.get(Incident, run.incident_id) if run.incident_id else None

    if config_ok and health_ok:
        transition_run(
            db,
            run,
            "RESOLVED",
            "system:verifier",
            policy.version,
            f"Verified recovery: {config_reason}; {health_summary}",
            {"config_verified": True, "health_verified": True},
        )
        if incident is not None:
            incident.status = "RESOLVED"
            incident.closed_at = datetime.now(UTC)
            incident.resolution = f"Restored and verified ({config_reason})"
    else:
        fail_reason = (
            f"Recovery verification failed — {config_reason}; telemetry={overall} ({health_summary})"
        )
        transition_run(
            db,
            run,
            "ESCALATED",
            "system:verifier",
            policy.version,
            fail_reason,
            {"config_verified": config_ok, "health_verified": health_ok, "telemetry": overall},
        )
        if incident is not None:
            incident.status = "ESCALATED"
            incident.summary = fail_reason

    db.commit()
    db.refresh(run)
    return run
