"""APScheduler background worker for guardrail looks, verification, audit reconcile, snapshots, and rollouts."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select

from flagtrace_api.collector.service import reconcile_audit_logs
from flagtrace_api.config import get_settings
from flagtrace_api.connectors.prometheus import PrometheusConnector
from flagtrace_api.db import get_session_factory
from flagtrace_api.guardrails.state_machine import evaluate_run_step
from flagtrace_api.models import GuardrailRun, Rollout
from flagtrace_api.policy.schema import load_policy
from flagtrace_api.rollouts.service import tick_rollout
from flagtrace_api.snapshots.flagsmith_client import FlagsmithClient
from flagtrace_api.snapshots.service import capture_rolling_snapshot

logger = logging.getLogger(__name__)


def run_due_guardrails_once() -> int:
    """Process all OBSERVING and VERIFYING runs whose scheduled check time has arrived."""
    settings = get_settings()
    try:
        policy = load_policy(settings.resolved_policy_path())
    except Exception as exc:
        logger.warning("Failed to load policy in scheduler: %s", exc)
        return 0

    prom = PrometheusConnector(settings)
    fs_client = FlagsmithClient(settings)
    now = datetime.now(UTC)
    processed = 0

    with get_session_factory()() as db:
        obs_runs = (
            db.execute(
                select(GuardrailRun).where(
                    GuardrailRun.state == "OBSERVING",
                    (GuardrailRun.next_check_at.is_(None)) | (GuardrailRun.next_check_at <= now),
                )
            )
            .scalars()
            .all()
        )
        for run in obs_runs:
            try:
                evaluate_run_step(db, run, policy=policy, prom=prom, flagsmith=fs_client, settings=settings)
                processed += 1
            except Exception as exc:
                logger.exception("Error evaluating OBSERVING run %s: %s", run.id, exc)
                db.rollback()

        ver_runs = (
            db.execute(
                select(GuardrailRun).where(
                    GuardrailRun.state == "VERIFYING",
                    (GuardrailRun.verify_after_at.is_(None)) | (GuardrailRun.verify_after_at <= now),
                )
            )
            .scalars()
            .all()
        )
        for run in ver_runs:
            try:
                evaluate_run_step(db, run, policy=policy, prom=prom, flagsmith=fs_client, settings=settings)
                processed += 1
            except Exception as exc:
                logger.exception("Error verifying run %s: %s", run.id, exc)
                db.rollback()

        active_rollouts = db.execute(select(Rollout).where(Rollout.state == "RUNNING")).scalars().all()
        for rollout in active_rollouts:
            try:
                tick_rollout(db, rollout, policy=policy, prom=prom, flagsmith=fs_client, settings=settings)
            except Exception as exc:
                logger.exception("Error ticking rollout %s: %s", rollout.id, exc)
                db.rollback()

    return processed


def run_audit_reconcile_once() -> int:
    settings = get_settings()
    if not settings.flagtrace_audit_poll_enabled or not settings.flagsmith_admin_token:
        return 0
    try:
        policy = load_policy(settings.resolved_policy_path())
        fs_client = FlagsmithClient(settings)
        with get_session_factory()() as db:
            return reconcile_audit_logs(db, fs_client, policy)
    except Exception as exc:
        logger.debug("Audit reconciliation skipped/failed: %s", exc)
        return 0


def run_rolling_snapshots_once() -> int:
    settings = get_settings()
    if not settings.flagsmith_admin_token:
        return 0
    try:
        policy = load_policy(settings.resolved_policy_path())
        fs_client = FlagsmithClient(settings)
        taken = 0
        with get_session_factory()() as db:
            for g in policy.guardrails:
                for env in g.environments:
                    for flag_pat in g.flags:
                        if "*" in flag_pat or "?" in flag_pat:
                            continue
                        if capture_rolling_snapshot(db, env, flag_pat, fs_client):
                            taken += 1
            db.commit()
        return taken
    except Exception as exc:
        logger.debug("Rolling snapshot job skipped/failed: %s", exc)
        return 0


class SchedulerManager:
    """Lifecycle wrapper around APScheduler BackgroundScheduler."""

    def __init__(self) -> None:
        self.scheduler: BackgroundScheduler | None = None

    @property
    def running(self) -> bool:
        return bool(self.scheduler and self.scheduler.running)

    def start(self) -> None:
        settings = get_settings()
        if not settings.flagtrace_scheduler_enabled or self.running:
            return
        sched = BackgroundScheduler(timezone=UTC)
        sched.add_job(run_due_guardrails_once, "interval", seconds=5, id="guardrails_tick", max_instances=1)
        sched.add_job(
            run_audit_reconcile_once,
            "interval",
            seconds=settings.flagsmith_audit_poll_seconds,
            id="audit_reconcile",
            max_instances=1,
        )
        sched.add_job(
            run_rolling_snapshots_once,
            "interval",
            seconds=settings.flagtrace_snapshot_refresh_seconds,
            id="rolling_snapshots",
            max_instances=1,
        )
        sched.start()
        self.scheduler = sched

    def stop(self) -> None:
        if self.scheduler and self.scheduler.running:
            self.scheduler.shutdown(wait=False)
        self.scheduler = None


scheduler_manager = SchedulerManager()
