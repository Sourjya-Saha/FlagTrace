"""Tests for F8 Policy Validation/Dry-Run, F14 Exports, F16 Rollout Runner, and F17 Lens."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from flagtrace_api.connectors.prometheus import PrometheusConnector
from flagtrace_api.db import get_session_factory
from flagtrace_api.export.experiments import build_experiment_lens
from flagtrace_api.guardrails.state_machine import evaluate_run_step
from flagtrace_api.models import GuardrailRun, Rollout
from flagtrace_api.policy.schema import load_policy
from flagtrace_api.rollouts.service import tick_rollout
from flagtrace_api.snapshots.flagsmith_client import FlagsmithClient
from tests.test_evidence_ranking import MockPromConnector
from tests.test_recovery_verification import FakeFlagsmithServer, _drive_to_awaiting_ok, _patch_flagsmith


def test_policy_validate_and_dry_run(client):
    bad = client.post(
        "/policy/validate",
        json={
            "yaml_content": "version: 1\nrollouts:\n  - flag: x\n    stages: [5, 20]\n    gate: missing_gate\n"
        },
    )
    assert bad.status_code == 200
    assert bad.json()["valid"] is False
    assert any("missing_gate" in e for e in bad.json()["errors"])

    dry = client.post(
        "/policy/dry-run",
        json={
            "flag": "new_checkout",
            "env": "production",
            "control_errors": 14,
            "control_total": 3600,
            "treatment_errors": 245,
            "treatment_total": 3600,
            "consecutive_looks": 3,
        },
    )
    assert dry.status_code == 200
    assert dry.json()["verdict"] == "BREACH"
    assert dry.json()["p_worse"] > 0.99


def test_postmortem_and_audit_export(client, test_settings):
    run_id = _drive_to_awaiting_ok(client, test_settings)
    run = client.get(f"/runs/{run_id}").json()
    inc_id = run["incident_id"]

    pm = client.get(f"/export/postmortem/{inc_id}")
    assert pm.status_code == 200
    assert "Causality: not established" in pm.text
    assert "## Timeline" in pm.text
    assert "## Suspects considered" in pm.text
    assert "## Missing information" in pm.text

    audit = client.get("/export/audit")
    assert audit.status_code == 200
    assert len(audit.json()["events"]) == 1
    assert len(audit.json()["incidents"]) == 1


def test_guarded_rollout_runner_advances_on_healthy_and_pauses_on_breach(client, test_settings, monkeypatch):
    fake_fs = FakeFlagsmithServer(initial_v2_pct=0)
    _patch_flagsmith(monkeypatch, fake_fs)
    monkeypatch.setattr(PrometheusConnector, "health_check", lambda self: True)
    monkeypatch.setattr(
        PrometheusConnector, "fetch_attribution_coverage", lambda self, f, w, at_time=None: 0.99
    )

    r_start = client.post(
        "/rollouts",
        json={
            "flag": "new_checkout",
            "env": "production",
            "variation": "v2",
            "stages": [5, 20, 50],
            "hold_s": 1,
        },
        headers={"X-API-Key": "test-api-key"},
    )
    assert r_start.status_code == 201
    rollout = r_start.json()
    assert rollout["state"] == "RUNNING"
    assert fake_fs.v2_pct == 5
    stage0_run_id = rollout["stages"][0]["run_id"]

    pol = load_policy(test_settings.resolved_policy_path())
    ok_prom = MockPromConnector(
        test_settings, counts={"new_checkout:v1": (10, 3000), "new_checkout:v2": (11, 3000)}
    )
    bad_prom = MockPromConnector(
        test_settings, counts={"new_checkout:v1": (10, 3000), "new_checkout:v2": (240, 3000)}
    )

    with get_session_factory()() as db:
        # Stage 0 passes 3 healthy looks -> advances to Stage 1 (20%)
        run0 = db.get(GuardrailRun, stage0_run_id)
        for _ in range(3):
            run0 = evaluate_run_step(db, run0, policy=pol, prom=ok_prom, settings=test_settings)
        assert run0.state == "HEALTHY"

        ro = db.get(Rollout, rollout["id"])
        ro.next_advance_at = datetime.now(UTC) - timedelta(seconds=5)
        ro = tick_rollout(
            db, ro, policy=pol, prom=ok_prom, flagsmith=FlagsmithClient(test_settings), settings=test_settings
        )
        assert ro.stage_idx == 1
        assert fake_fs.v2_pct == 20

        # Stage 1 breaches -> rollout pauses & never advances to 50%
        stage1_run_id = ro.stages[1].run_id
        run1 = db.get(GuardrailRun, stage1_run_id)
        for _ in range(3):
            run1 = evaluate_run_step(db, run1, policy=pol, prom=bad_prom, settings=test_settings)
        assert run1.state == "AWAITING_OK"

        ro = tick_rollout(
            db,
            ro,
            policy=pol,
            prom=bad_prom,
            flagsmith=FlagsmithClient(test_settings),
            settings=test_settings,
        )
        assert ro.state == "BREACHED"
        assert fake_fs.v2_pct == 20


def test_experiment_reliability_lens(test_settings):
    pol = load_policy(test_settings.resolved_policy_path())
    prom = MockPromConnector(
        test_settings, counts={"new_checkout:v1": (14, 3600), "new_checkout:v2": (245, 3600)}
    )
    lens = build_experiment_lens(
        policy=pol, prom=prom, flagsmith=FlagsmithClient(test_settings), settings=test_settings
    )
    assert len(lens) == 1
    assert "Pause or reduce" in lens[0].recommendation
    v2 = next(v for v in lens[0].variations if v.variation == "v2")
    assert v2.reliability_status == "WORSE"
    assert v2.p_worse > 0.99
