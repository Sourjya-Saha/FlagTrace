"""Guarded Rollout Runner with preflight checks and Flagsmith Admin API stage control."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from flagtrace_api.config import Settings, get_settings
from flagtrace_api.connectors.prometheus import PrometheusConnector
from flagtrace_api.models import (
    FlagEvent,
    GuardrailRun,
    Incident,
    Rollout,
    RolloutStage,
    Snapshot,
    StateTransition,
)
from flagtrace_api.policy.schema import FlagTracePolicy, load_policy
from flagtrace_api.schemas import (
    PreflightCheckItem,
    PreflightRequest,
    PreflightResultOut,
    RolloutStartRequest,
)
from flagtrace_api.snapshots.canonical import canonicalize_feature_state, hash_canonical_state
from flagtrace_api.snapshots.flagsmith_client import FlagsmithClient, FlagsmithError
from flagtrace_api.snapshots.service import capture_event_snapshots


class RolloutError(Exception):
    """Raised when preflight refuses a rollout or rollout state transition is invalid."""

    def __init__(self, status_code: int, detail: str, preflight: PreflightResultOut | None = None):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.preflight = preflight


def run_preflight(
    db: Session,
    req: PreflightRequest,
    policy: FlagTracePolicy | None = None,
    prom: PrometheusConnector | None = None,
    flagsmith: FlagsmithClient | None = None,
    settings: Settings | None = None,
) -> PreflightResultOut:
    """Run the 5 advisory preflight checks from Section 9 before applying a stage."""
    cfg = settings or get_settings()
    pol = policy or load_policy(cfg.resolved_policy_path())
    prom_conn = prom or PrometheusConnector(cfg)
    fs_client = flagsmith or FlagsmithClient(cfg)

    guardrail = (
        pol.get_guardrail(req.guardrail)
        if req.guardrail
        else (pol.match_guardrails(req.flag, req.env)[0] if pol.match_guardrails(req.flag, req.env) else None)
    )
    checks: list[PreflightCheckItem] = []

    # 1. Approver reachable
    has_approver = len(pol.approvers) > 0
    checks.append(
        PreflightCheckItem(
            check="approver_reachable",
            passed=has_approver,
            severity="ok" if has_approver else "refuse",
            message=(
                f"{len(pol.approvers)} approver(s) configured"
                if has_approver
                else "No approvers configured in policy; refusing guarded rollout"
            ),
        )
    )

    # 2. Current health (no recent breach on this flag/env)
    recent_breach = db.execute(
        select(GuardrailRun)
        .where(
            GuardrailRun.env == req.env,
            GuardrailRun.flag == req.flag,
            GuardrailRun.state.in_(["BREACHED", "AWAITING_OK", "RECOVERING", "VERIFYING", "ESCALATED"]),
        )
        .order_by(desc(GuardrailRun.started_at))
        .limit(1)
    ).scalar_one_or_none()
    health_ok = recent_breach is None
    checks.append(
        PreflightCheckItem(
            check="current_health",
            passed=health_ok,
            severity="ok" if health_ok else "refuse",
            message=(
                "No active guardrail breach on this flag/environment"
                if health_ok
                else f"Active breach/recovery in run #{recent_breach.id} ({recent_breach.state})"
            ),
        )
    )

    # 3. Snapshot completeness
    latest_snap = db.execute(
        select(Snapshot)
        .where(Snapshot.env == req.env, Snapshot.flag == req.flag, Snapshot.completeness == "COMPLETE")
        .order_by(desc(Snapshot.created_at))
        .limit(1)
    ).scalar_one_or_none()
    snap_ok = latest_snap is not None
    if not snap_ok and cfg.flagsmith_admin_token:
        try:
            live, overrides = fs_client.get_feature_state(req.env, req.flag)
            canon = canonicalize_feature_state(live, overrides)
            db.add(
                Snapshot(
                    env=req.env,
                    flag=req.flag,
                    phase="rolling",
                    state_json=canon,
                    state_hash=hash_canonical_state(canon),
                    provenance="rolling_snapshot",
                    completeness="COMPLETE",
                    age_s=0.0,
                )
            )
            db.flush()
            snap_ok = True
        except FlagsmithError:
            snap_ok = False
    checks.append(
        PreflightCheckItem(
            check="snapshot",
            passed=snap_ok,
            severity="ok" if snap_ok else "warn",
            message=(
                "COMPLETE snapshot of current state exists"
                if snap_ok
                else "No COMPLETE snapshot exists yet; exact restore may be unavailable"
            ),
        )
    )

    # 4. Telemetry coverage & Prometheus reachability
    cov_ok = True
    cov_msg = "Telemetry reachable and attribution coverage meets policy minimum"
    cov_sev: str = "ok"
    if guardrail is not None:
        params = pol.effective_params(guardrail)
        if not prom_conn.health_check():
            cov_ok = False
            cov_sev = "refuse"
            cov_msg = "Prometheus unreachable; stage would be BLIND / INCONCLUSIVE"
        else:
            cov = prom_conn.fetch_attribution_coverage(req.flag, params["window"])
            if cov is not None and cov < params["min_attribution_coverage"]:
                cov_ok = False
                cov_sev = "refuse"
                cov_msg = (
                    f"Attribution coverage {cov:.1%} < minimum {params['min_attribution_coverage']:.1%}; "
                    "stage would be INCONCLUSIVE"
                )
    checks.append(
        PreflightCheckItem(
            check="telemetry_coverage",
            passed=cov_ok,
            severity=cov_sev,  # type: ignore[arg-type]
            message=cov_msg,
        )
    )

    # 5. History (unresolved incident in env)
    open_inc = db.execute(
        select(Incident)
        .where(
            Incident.env == req.env,
            Incident.status.in_(["OPEN", "AWAITING_OK", "ESCALATED"]),
        )
        .order_by(desc(Incident.opened_at))
        .limit(1)
    ).scalar_one_or_none()
    hist_ok = open_inc is None
    checks.append(
        PreflightCheckItem(
            check="history",
            passed=hist_ok,
            severity="ok" if hist_ok else "warn",
            message=(
                "No unresolved incidents in environment"
                if hist_ok
                else f"Unresolved incident #{open_inc.id} ({open_inc.status}) in {req.env}"
            ),
        )
    )

    can_proceed = not any(c.severity == "refuse" for c in checks)
    return PreflightResultOut(
        flag=req.flag,
        env=req.env,
        variation=req.variation,
        target_percentage=req.target_percentage,
        can_proceed=can_proceed,
        checks=checks,
    )


def _apply_stage_to_flagsmith(
    db: Session,
    rollout: Rollout,
    stage: RolloutStage,
    policy: FlagTracePolicy,
    flagsmith: FlagsmithClient,
) -> GuardrailRun | None:
    """Apply a rollout stage percentage via Flagsmith Admin API and record event as system:rollout."""
    guardrail = policy.get_guardrail(rollout.gate)
    control_var = guardrail.control if guardrail else "v1"
    pct = stage.percentage
    control_pct = max(0, 100 - pct)

    live_raw, live_overrides = flagsmith.get_feature_state(rollout.env, rollout.flag)
    before_canon = canonicalize_feature_state(live_raw, live_overrides)

    target_state = {
        "canonical_version": 1,
        "enabled": True,
        "value": before_canon.get("value") or control_var,
        "variants": sorted(
            [
                {"value": control_var, "percentage_allocation": control_pct},
                {"value": rollout.variation, "percentage_allocation": pct},
            ],
            key=lambda x: (x["value"], x["percentage_allocation"]),
        ),
        "segment_overrides": before_canon.get("segment_overrides", []),
    }
    flagsmith.write_feature_state(rollout.env, rollout.flag, target_state)

    now = datetime.now(UTC)
    ev = FlagEvent(
        source_ts=now,
        received_at=now,
        env=rollout.env,
        flag=rollout.flag,
        actor="system:rollout",
        action=f"ROLLOUT_STAGE_{pct}%",
        source="rollout_runner",
        dedupe_key=f"rollout:{rollout.id}:stage:{stage.stage_idx}:{now.timestamp()}",
        unknown_fields=[],
        raw_payload={"rollout_id": rollout.id, "stage_idx": stage.stage_idx, "percentage": pct},
    )
    db.add(ev)
    db.flush()

    capture_event_snapshots(
        db=db,
        event=ev,
        new_state_raw=target_state,
        previous_state_raw=before_canon,
        flagsmith=flagsmith,
        snapshot_max_age_s=policy.defaults.snapshot_max_age_s(),
    )

    if guardrail is None:
        return None

    params = policy.effective_params(guardrail)
    run = GuardrailRun(
        event_id=ev.id,
        guardrail=guardrail.name,
        env=rollout.env,
        flag=rollout.flag,
        variant=rollout.variation,
        state="OBSERVING",
        policy_version=policy.version,
        next_check_at=now + timedelta(seconds=params["grace_s"]),
        started_at=now,
    )
    db.add(run)
    db.flush()
    db.add(
        StateTransition(
            run_id=run.id,
            from_state="WATCHING",
            to_state="OBSERVING",
            actor="system:rollout",
            policy_version=policy.version,
            reason=f"Guarded rollout #{rollout.id} applied stage {pct}%",
            evidence_json={"rollout_id": rollout.id, "stage_idx": stage.stage_idx, "percentage": pct},
        )
    )
    stage.run_id = run.id
    return run


def start_rollout(
    db: Session,
    req: RolloutStartRequest,
    policy: FlagTracePolicy | None = None,
    prom: PrometheusConnector | None = None,
    flagsmith: FlagsmithClient | None = None,
    settings: Settings | None = None,
) -> Rollout:
    """Start a Guarded Rollout after preflight and apply Stage 0 via Flagsmith Admin API."""
    cfg = settings or get_settings()
    pol = policy or load_policy(cfg.resolved_policy_path())
    prom_conn = prom or PrometheusConnector(cfg)
    fs_client = flagsmith or FlagsmithClient(cfg)

    pol_rollout = next(
        (r for r in pol.rollouts if r.flag == req.flag and r.environment == req.env), None
    )
    stages_pct = req.stages or (pol_rollout.stages if pol_rollout else [5, 20, 50])
    hold_s = req.hold_s or (pol_rollout.hold_s() if pol_rollout else 600)
    gate = req.gate or (pol_rollout.gate if pol_rollout else (pol.guardrails[0].name if pol.guardrails else ""))
    on_breach = pol_rollout.on_breach if pol_rollout else "pause_and_ask"

    preflight = run_preflight(
        db,
        PreflightRequest(
            flag=req.flag,
            env=req.env,
            variation=req.variation,
            target_percentage=stages_pct[0],
            guardrail=gate,
        ),
        policy=pol,
        prom=prom_conn,
        flagsmith=fs_client,
        settings=cfg,
    )
    if not preflight.can_proceed:
        raise RolloutError(409, "Preflight refused rollout start", preflight=preflight)

    now = datetime.now(UTC)
    rollout = Rollout(
        flag=req.flag,
        env=req.env,
        variation=req.variation,
        stages_json=stages_pct,
        hold_s=hold_s,
        gate=gate,
        on_breach=on_breach,
        state="RUNNING",
        stage_idx=0,
        started_by=req.started_by,
        policy_version=pol.version,
        next_advance_at=now + timedelta(seconds=hold_s),
    )
    db.add(rollout)
    db.flush()

    stage_rows: list[RolloutStage] = []
    for idx, pct in enumerate(stages_pct):
        st = RolloutStage(
            rollout_id=rollout.id,
            stage_idx=idx,
            percentage=pct,
            state="ACTIVE" if idx == 0 else "PENDING",
            preflight_json=preflight.model_dump(mode="json") if idx == 0 else {},
            started_at=now if idx == 0 else None,
        )
        db.add(st)
        stage_rows.append(st)
    db.flush()

    try:
        _apply_stage_to_flagsmith(db, rollout, stage_rows[0], pol, fs_client)
    except FlagsmithError as exc:
        db.rollback()
        raise RolloutError(502, f"Failed to apply initial rollout stage in Flagsmith: {exc}") from exc

    db.commit()
    db.refresh(rollout)
    return rollout


def tick_rollout(
    db: Session,
    rollout: Rollout,
    policy: FlagTracePolicy | None = None,
    prom: PrometheusConnector | None = None,
    flagsmith: FlagsmithClient | None = None,
    settings: Settings | None = None,
) -> Rollout:
    """Evaluate active stage health; pause on breach/INCONCLUSIVE or advance after hold."""
    if rollout.state != "RUNNING":
        return rollout

    cfg = settings or get_settings()
    pol = policy or load_policy(cfg.resolved_policy_path())
    prom_conn = prom or PrometheusConnector(cfg)
    fs_client = flagsmith or FlagsmithClient(cfg)

    current_stage = next((s for s in rollout.stages if s.stage_idx == rollout.stage_idx), None)
    if current_stage is None:
        rollout.state = "COMPLETED"
        db.commit()
        return rollout

    run = db.get(GuardrailRun, current_stage.run_id) if current_stage.run_id else None
    now = datetime.now(UTC)

    if run is not None:
        if run.state in ("BREACHED", "AWAITING_OK", "ESCALATED", "RECOVERING", "VERIFYING"):
            rollout.state = "BREACHED"
            rollout.reason = f"Paused at stage {current_stage.percentage}% due to guardrail {run.state}"
            current_stage.state = "BREACHED"
            current_stage.ended_at = now
            db.commit()
            db.refresh(rollout)
            return rollout
        if run.state == "INCONCLUSIVE":
            rollout.state = "PAUSED"
            rollout.reason = (
                f"Held at stage {current_stage.percentage}%: telemetry INCONCLUSIVE/BLIND; "
                "runner never advances on silence"
            )
            current_stage.state = "PAUSED"
            db.commit()
            db.refresh(rollout)
            return rollout

    next_at = rollout.next_advance_at
    if next_at is not None and next_at.tzinfo is None:
        next_at = next_at.replace(tzinfo=UTC)

    if next_at is None or now < next_at:
        return rollout

    # Hold elapsed; require run not observing/failing
    if run is not None and run.state == "OBSERVING":
        return rollout

    current_stage.state = "PASSED"
    current_stage.ended_at = now

    next_idx = rollout.stage_idx + 1
    if next_idx >= len(rollout.stages_json):
        rollout.state = "COMPLETED"
        rollout.reason = "All rollout stages passed guardrails"
        db.commit()
        db.refresh(rollout)
        return rollout

    next_stage = next((s for s in rollout.stages if s.stage_idx == next_idx), None)
    assert next_stage is not None

    preflight = run_preflight(
        db,
        PreflightRequest(
            flag=rollout.flag,
            env=rollout.env,
            variation=rollout.variation,
            target_percentage=next_stage.percentage,
            guardrail=rollout.gate,
        ),
        policy=pol,
        prom=prom_conn,
        flagsmith=fs_client,
        settings=cfg,
    )
    next_stage.preflight_json = preflight.model_dump(mode="json")
    if not preflight.can_proceed:
        rollout.state = "PAUSED"
        rollout.reason = f"Preflight refused advancing to {next_stage.percentage}%"
        next_stage.state = "PAUSED"
        db.commit()
        db.refresh(rollout)
        return rollout

    rollout.stage_idx = next_idx
    rollout.next_advance_at = now + timedelta(seconds=rollout.hold_s)
    next_stage.state = "ACTIVE"
    next_stage.started_at = now

    try:
        _apply_stage_to_flagsmith(db, rollout, next_stage, pol, fs_client)
    except FlagsmithError as exc:
        rollout.state = "PAUSED"
        rollout.reason = f"Failed to apply stage {next_stage.percentage}%: {exc}"
        next_stage.state = "PAUSED"

    db.commit()
    db.refresh(rollout)
    return rollout


def pause_rollout(db: Session, rollout: Rollout, reason: str | None = None) -> Rollout:
    rollout.state = "PAUSED"
    rollout.reason = reason or "Paused by operator"
    current_stage = next((s for s in rollout.stages if s.stage_idx == rollout.stage_idx), None)
    if current_stage and current_stage.state == "ACTIVE":
        current_stage.state = "PAUSED"
    db.commit()
    db.refresh(rollout)
    return rollout


def resume_rollout(
    db: Session,
    rollout: Rollout,
    policy: FlagTracePolicy | None = None,
    prom: PrometheusConnector | None = None,
    flagsmith: FlagsmithClient | None = None,
    settings: Settings | None = None,
) -> Rollout:
    if rollout.state in ("COMPLETED", "ABORTED"):
        raise RolloutError(409, f"Cannot resume rollout in state '{rollout.state}'")
    current_stage = next((s for s in rollout.stages if s.stage_idx == rollout.stage_idx), None)
    pct = current_stage.percentage if current_stage else rollout.stages_json[0]
    preflight = run_preflight(
        db,
        PreflightRequest(
            flag=rollout.flag,
            env=rollout.env,
            variation=rollout.variation,
            target_percentage=pct,
            guardrail=rollout.gate,
        ),
        policy=policy,
        prom=prom,
        flagsmith=flagsmith,
        settings=settings,
    )
    if not preflight.can_proceed:
        raise RolloutError(409, "Preflight refused resume", preflight=preflight)
    rollout.state = "RUNNING"
    rollout.reason = "Resumed by operator"
    rollout.next_advance_at = datetime.now(UTC) + timedelta(seconds=rollout.hold_s)
    if current_stage:
        current_stage.state = "ACTIVE"
    db.commit()
    db.refresh(rollout)
    return rollout


def abort_rollout(
    db: Session,
    rollout: Rollout,
    flagsmith: FlagsmithClient | None = None,
    settings: Settings | None = None,
    reason: str | None = None,
) -> Rollout:
    cfg = settings or get_settings()
    fs_client = flagsmith or FlagsmithClient(cfg)
    rollout.state = "ABORTED"
    rollout.reason = reason or "Aborted by operator; reverted variation to 0%"
    now = datetime.now(UTC)
    current_stage = next((s for s in rollout.stages if s.stage_idx == rollout.stage_idx), None)
    if current_stage:
        current_stage.state = "REVERTED"
        current_stage.ended_at = now
    # Best-effort revert variation to 0% in Flagsmith
    if cfg.flagsmith_admin_token:
        try:
            live, overrides = fs_client.get_feature_state(rollout.env, rollout.flag)
            canon = canonicalize_feature_state(live, overrides)
            zeroed_vars = [
                {
                    "value": v["value"],
                    "percentage_allocation": 0 if v["value"] == rollout.variation else 100,
                }
                for v in canon.get("variants", [])
            ]
            if zeroed_vars:
                canon["variants"] = zeroed_vars
                fs_client.write_feature_state(rollout.env, rollout.flag, canon)
        except FlagsmithError:
            pass
    db.commit()
    db.refresh(rollout)
    return rollout
