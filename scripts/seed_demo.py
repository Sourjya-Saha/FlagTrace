"""Seed realistic FlagTrace incidents across every state so UI and Slack can be tested early.

Usage:
    cd apps/api && uv run python ../../scripts/seed_demo.py
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from flagtrace_api.db import Base, get_engine, get_session_factory  # noqa: E402
from flagtrace_api.models import (  # noqa: E402
    Approval,
    Assessment,
    ExternalEvent,
    FlagEvent,
    GuardrailRun,
    Incident,
    Recovery,
    Rollout,
    RolloutStage,
    Snapshot,
    StateTransition,
    Suspect,
)
from flagtrace_api.snapshots.canonical import canonicalize_feature_state, hash_canonical_state  # noqa: E402


def _make_state(v2_pct: int, enabled: bool = True, seg_v2: int | None = None) -> dict:
    segs = []
    if seg_v2 is not None:
        segs.append(
            {
                "segment_name": "beta_users",
                "priority": 0,
                "enabled": True,
                "value": "v2",
                "variants": [
                    {"value": "v1", "percentage_allocation": 100 - seg_v2},
                    {"value": "v2", "percentage_allocation": seg_v2},
                ],
            }
        )
    return {
        "canonical_version": 1,
        "enabled": enabled,
        "value": "v1",
        "variants": [
            {"value": "v1", "percentage_allocation": 100 - v2_pct},
            {"value": "v2", "percentage_allocation": v2_pct},
        ],
        "segment_overrides": segs,
    }


def seed_demo(clear_existing: bool = False) -> dict[str, int]:
    """Insert deterministic demo events, snapshots, incidents, runs, conflicts, and a rollout."""
    Base.metadata.create_all(bind=get_engine())
    now = datetime.now(UTC)

    with get_session_factory()() as db:
        if clear_existing:
            for model in (
                RolloutStage,
                Rollout,
                Recovery,
                Approval,
                Suspect,
                Assessment,
                StateTransition,
                GuardrailRun,
                Incident,
                Snapshot,
                ExternalEvent,
                FlagEvent,
            ):
                db.query(model).delete()
            db.commit()

        if db.query(FlagEvent).filter(FlagEvent.source == "seed_demo").count() > 0:
            return {"already_seeded": 1}

        # External deploy event
        deploy_ev = ExternalEvent(
            ts=now - timedelta(minutes=12),
            kind="deploy",
            service="shopkart",
            env="production",
            ref="release-2026.11.26",
            actor="github-actions",
            details_json={"sha": "a1b2c3d"},
        )
        db.add(deploy_ev)
        db.flush()

        def _add_flag_case(
            *,
            flag: str,
            actor: str,
            minutes_ago: int,
            prev_v2: int,
            new_v2: int,
            run_state: str,
            inc_status: str | None,
            p_worse_val: float | None,
            n_val: int,
            err_ctrl: int,
            err_trt: int,
            verdict: str,
            reason: str,
            completeness: str = "COMPLETE",
            provenance: str = "webhook_previous",
            conflict: bool = False,
            resolved: bool = False,
            escalated: bool = False,
        ) -> tuple[FlagEvent, GuardrailRun, Incident | None]:
            ts = now - timedelta(minutes=minutes_ago)
            ev = FlagEvent(
                source_ts=ts,
                received_at=ts + timedelta(seconds=1),
                env="production",
                flag=flag,
                actor=actor,
                action="FLAG_UPDATED",
                source="seed_demo",
                dedupe_key=f"seed:{flag}:{minutes_ago}:{run_state}",
                unknown_fields=[],
            )
            db.add(ev)
            db.flush()

            b_state = _make_state(prev_v2)
            a_state = _make_state(new_v2)
            b_snap = Snapshot(
                event_id=ev.id,
                env="production",
                flag=flag,
                phase="before",
                state_json=b_state,
                state_hash=hash_canonical_state(b_state),
                provenance=provenance,
                completeness=completeness,
                age_s=0.0,
                created_at=ts,
            )
            a_snap = Snapshot(
                event_id=ev.id,
                env="production",
                flag=flag,
                phase="after",
                state_json=a_state,
                state_hash=hash_canonical_state(a_state),
                provenance="webhook_new",
                completeness="COMPLETE",
                age_s=0.0,
                created_at=ts,
            )
            db.add_all([b_snap, a_snap])
            db.flush()

            inc: Incident | None = None
            if inc_status is not None:
                inc = Incident(
                    env="production",
                    title=f"{flag} guardrail breach in production (checkout-health)",
                    opened_at=ts + timedelta(minutes=2),
                    closed_at=(ts + timedelta(minutes=4)) if resolved else None,
                    status=inc_status,
                    resolution="Restored snapshot A and verified health" if resolved else None,
                    summary=reason,
                )
                db.add(inc)
                db.flush()

            run = GuardrailRun(
                event_id=ev.id,
                incident_id=inc.id if inc else None,
                guardrail="checkout-health",
                env="production",
                flag=flag,
                variant="v2",
                state=run_state,
                policy_version=3,
                looks=3,
                consecutive_breaches=3 if verdict == "BREACH" else 0,
                notified=False,
                reason=reason,
                started_at=ts,
                ended_at=(ts + timedelta(minutes=4)) if run_state in ("HEALTHY", "INCONCLUSIVE", "RESOLVED", "ESCALATED") else None,
            )
            db.add(run)
            db.flush()

            db.add(
                Assessment(
                    run_id=run.id,
                    sli="error_rate",
                    variant="v2",
                    n=n_val,
                    errors=err_trt,
                    value=err_trt / max(1, n_val),
                    control_n=n_val,
                    control_errors=err_ctrl,
                    control_value=err_ctrl / max(1, n_val),
                    p_worse=p_worse_val,
                    verdict=verdict,
                    coverage=0.992,
                    window="5m",
                    reason=reason,
                )
            )
            db.add(
                StateTransition(
                    run_id=run.id,
                    from_state="OBSERVING",
                    to_state=run_state,
                    actor="system:seed_demo",
                    policy_version=3,
                    reason=reason,
                    evidence_json={"p_worse": p_worse_val, "n": n_val},
                )
            )

            if inc is not None:
                db.add_all(
                    [
                        Suspect(
                            incident_id=inc.id,
                            event_id=ev.id,
                            label=f"{flag} (FLAG_UPDATED)",
                            kind="flag",
                            score=84.5,
                            p_worse=p_worse_val,
                            proximity=0.82,
                            exposure=0.50,
                            reading="Likely contributor",
                            reasons_json=[reason, "Causality not established"],
                            alternatives_json=[
                                {"label": "promo_banner (FLAG_UPDATED)", "kind": "flag", "score": 47.9, "reading": "Weak evidence"},
                                {"label": "deploy shopkart release-2026.11.26", "kind": "deploy", "score": 49.1, "reading": "No supporting evidence"},
                            ],
                        ),
                        Suspect(
                            incident_id=inc.id,
                            external_event_id=deploy_ev.id,
                            label="deploy shopkart release-2026.11.26",
                            kind="deploy",
                            score=49.1,
                            p_worse=0.18,
                            proximity=0.67,
                            exposure=1.0,
                            reading="No supporting evidence",
                            reasons_json=["Concurrent external deploy"],
                            alternatives_json=[],
                        ),
                    ]
                )

            if conflict:
                drifted_state = canonicalize_feature_state(_make_state(new_v2, seg_v2=100))
                ap = Approval(
                    run_id=run.id,
                    decision="approve",
                    strategy="restore",
                    approver="arjun@example.com",
                    channel="dashboard",
                    expires_at=now + timedelta(minutes=10),
                    reason="Attempted restore",
                    authorized=True,
                )
                db.add(ap)
                db.flush()
                db.add(
                    Recovery(
                        approval_id=ap.id,
                        run_id=run.id,
                        idempotency_key=f"seed:conflict:{run.id}",
                        from_hash=hash_canonical_state(drifted_state),
                        to_hash=b_snap.state_hash,
                        strategy="restore",
                        result="CONFLICT",
                        config_verified=False,
                        policy_version=3,
                        details_json={
                            "expected_hash": a_snap.state_hash,
                            "current_hash": hash_canonical_state(drifted_state),
                            "current_state": drifted_state,
                        },
                    )
                )

            if resolved or escalated:
                ap = Approval(
                    run_id=run.id,
                    decision="approve",
                    strategy="restore",
                    approver="meera@example.com",
                    channel="slack",
                    expires_at=now + timedelta(minutes=10),
                    reason="Approved rollback",
                    authorized=True,
                )
                db.add(ap)
                db.flush()
                db.add(
                    Recovery(
                        approval_id=ap.id,
                        run_id=run.id,
                        idempotency_key=f"seed:rec:{run.id}",
                        from_hash=a_snap.state_hash,
                        to_hash=b_snap.state_hash,
                        strategy="restore",
                        result="SUCCESS",
                        config_verified=True,
                        health_verified=resolved,
                        policy_version=3,
                        details_json={},
                    )
                )

            return ev, run, inc

        # 1. Awaiting approval (primary demo incident)
        _add_flag_case(
            flag="new_checkout",
            actor="priya@example.com",
            minutes_ago=3,
            prev_v2=0,
            new_v2=50,
            run_state="AWAITING_OK",
            inc_status="AWAITING_OK",
            p_worse_val=0.999,
            n_val=3612,
            err_ctrl=14,
            err_trt=245,
            verdict="BREACH",
            reason="Treatment 6.8% vs control 0.4% (+6.4pp, P(worse)=0.999); 3 consecutive looks",
        )
        # 2. Healthy change
        _add_flag_case(
            flag="promo_banner",
            actor="priya@example.com",
            minutes_ago=14,
            prev_v2=0,
            new_v2=100,
            run_state="HEALTHY",
            inc_status=None,
            p_worse_val=0.41,
            n_val=2400,
            err_ctrl=9,
            err_trt=10,
            verdict="OK",
            reason="Passed 3 clean looks",
        )
        # 3. Inconclusive (low traffic)
        _add_flag_case(
            flag="checkout_low_rps",
            actor="arjun@example.com",
            minutes_ago=25,
            prev_v2=0,
            new_v2=20,
            run_state="INCONCLUSIVE",
            inc_status=None,
            p_worse_val=None,
            n_val=340,
            err_ctrl=1,
            err_trt=12,
            verdict="INCONCLUSIVE",
            reason="Sample size too low (340 < min_samples 1000); suggest longer window",
        )
        # 4. Blocked by conflict
        _add_flag_case(
            flag="checkout_conflict",
            actor="priya@example.com",
            minutes_ago=40,
            prev_v2=0,
            new_v2=50,
            run_state="AWAITING_OK",
            inc_status="AWAITING_OK",
            p_worse_val=0.996,
            n_val=2800,
            err_ctrl=11,
            err_trt=160,
            verdict="BREACH",
            reason="Segment override beta_users edited after breach; restore blocked",
            conflict=True,
        )
        # 5. Resolved incident
        _add_flag_case(
            flag="checkout_v1_hotfix",
            actor="meera@example.com",
            minutes_ago=90,
            prev_v2=0,
            new_v2=50,
            run_state="RESOLVED",
            inc_status="RESOLVED",
            p_worse_val=0.998,
            n_val=3500,
            err_ctrl=14,
            err_trt=220,
            verdict="BREACH",
            reason="Restored snapshot A and verified service health recovered to 0.4%",
            resolved=True,
        )
        # 6. Escalated incident
        _add_flag_case(
            flag="checkout_payments",
            actor="arjun@example.com",
            minutes_ago=120,
            prev_v2=0,
            new_v2=50,
            run_state="ESCALATED",
            inc_status="ESCALATED",
            p_worse_val=0.997,
            n_val=3100,
            err_ctrl=12,
            err_trt=195,
            verdict="BREACH",
            reason="Config hash restored, but error rate remained elevated; escalated to on-call",
            escalated=True,
        )

        # 7. Paused Guarded Rollout
        ro = Rollout(
            flag="new_checkout",
            env="production",
            variation="v2",
            stages_json=[5, 20, 50],
            hold_s=600,
            gate="checkout-health",
            on_breach="pause_and_ask",
            state="PAUSED",
            stage_idx=2,
            started_by="meera@example.com",
            policy_version=3,
            reason="Paused at stage 50% due to guardrail BREACHED",
        )
        db.add(ro)
        db.flush()
        db.add_all(
            [
                RolloutStage(rollout_id=ro.id, stage_idx=0, percentage=5, state="PASSED", preflight_json={"can_proceed": True}),
                RolloutStage(rollout_id=ro.id, stage_idx=1, percentage=20, state="PASSED", preflight_json={"can_proceed": True}),
                RolloutStage(rollout_id=ro.id, stage_idx=2, percentage=50, state="BREACHED", preflight_json={"can_proceed": True}),
            ]
        )

        db.commit()
        return {
            "events": db.query(FlagEvent).count(),
            "incidents": db.query(Incident).count(),
            "runs": db.query(GuardrailRun).count(),
            "rollouts": db.query(Rollout).count(),
        }


if __name__ == "__main__":
    print("Seeded:", seed_demo())
