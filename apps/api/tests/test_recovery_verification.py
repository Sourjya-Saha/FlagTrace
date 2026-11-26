"""Tests for F10 Approvals, F11 Conflict-Safe Revert, F12 Verification, and Rate Limit."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from flagtrace_api.db import get_session_factory
from flagtrace_api.guardrails.state_machine import evaluate_run_step
from flagtrace_api.models import Approval, GuardrailRun, StateTransition
from flagtrace_api.policy.schema import load_policy
from flagtrace_api.snapshots.flagsmith_client import FlagsmithClient
from tests.conftest import make_flagsmith_webhook, sign_webhook
from tests.test_evidence_ranking import MockPromConnector


class FakeFlagsmithServer:
    """In-memory Flagsmith Admin API double simulating live feature state & writes."""

    def __init__(self, initial_v2_pct: int = 50, enabled: bool = True):
        self.v2_pct = initial_v2_pct
        self.enabled = enabled
        self.write_count = 0

    def current_raw(self) -> dict:
        return {
            "id": 101,
            "feature": 1,
            "environment": 2,
            "enabled": self.enabled,
            "feature_state_value": "v1",
            "_env_api_key": "env-prod-key",
            "_feature_obj": {
                "id": 1,
                "name": "new_checkout",
                "multivariate_options": [
                    {"id": 201, "string_value": "v1"},
                    {"id": 202, "string_value": "v2"},
                ],
            },
            "multivariate_feature_state_values": [
                {
                    "id": 11,
                    "multivariate_feature_option": {"id": 201, "value": "v1"},
                    "percentage_allocation": 100 - self.v2_pct,
                },
                {
                    "id": 12,
                    "multivariate_feature_option": {"id": 202, "value": "v2"},
                    "percentage_allocation": self.v2_pct,
                },
            ],
        }


def _drive_to_awaiting_ok(client: TestClient, test_settings) -> int:
    body = make_flagsmith_webhook(flag="new_checkout", prev_v2=0, new_v2=50)
    r = client.post("/hooks/flagsmith", content=body, headers={"X-Flagsmith-Signature": sign_webhook(body)})
    run_id = r.json()["run_ids"][0]

    pol = load_policy(test_settings.resolved_policy_path())
    bad_prom = MockPromConnector(
        test_settings, counts={"new_checkout:v1": (14, 3600), "new_checkout:v2": (245, 3600)}
    )
    with get_session_factory()() as db:
        run = db.get(GuardrailRun, run_id)
        for _ in range(3):
            run = evaluate_run_step(db, run, policy=pol, prom=bad_prom, settings=test_settings)
        assert run.state == "AWAITING_OK"
    return run_id


def _patch_flagsmith(monkeypatch, fake_fs: FakeFlagsmithServer):
    def _get(self, env_name_or_key, flag_name, project_id=None):
        return fake_fs.current_raw(), []

    def _write(self, env_name_or_key, flag_name, canonical_state, project_id=None):
        fake_fs.write_count += 1
        fake_fs.enabled = bool(canonical_state["enabled"])
        for v in canonical_state.get("variants", []):
            if v["value"] == "v2":
                fake_fs.v2_pct = int(v["percentage_allocation"])
        return {"ok": True}

    def _disable(self, env_name_or_key, flag_name, project_id=None):
        fake_fs.write_count += 1
        fake_fs.enabled = False
        return {"ok": True}

    monkeypatch.setattr(FlagsmithClient, "get_feature_state", _get)
    monkeypatch.setattr(FlagsmithClient, "write_feature_state", _write)
    monkeypatch.setattr(FlagsmithClient, "disable_feature", _disable)


def test_unauthorized_and_expired_approval_are_denied_and_audited(client, test_settings):
    run_id = _drive_to_awaiting_ok(client, test_settings)

    # Unauthorized approver
    r_unauth = client.post(
        f"/runs/{run_id}/approve",
        json={"approver": "stranger@example.com", "channel": "dashboard", "strategy": "restore"},
        headers={"X-API-Key": "test-api-key"},
    )
    assert r_unauth.status_code == 403

    # Expired approval: backdate BREACHED/AWAITING_OK transition by 2 hours
    with get_session_factory()() as db:
        transitions = db.query(StateTransition).filter(StateTransition.run_id == run_id).all()
        for t in transitions:
            t.created_at = datetime.now(UTC) - timedelta(hours=2)
        db.commit()

    r_exp = client.post(
        f"/runs/{run_id}/approve",
        json={"approver": "arjun@example.com", "channel": "slack", "strategy": "restore"},
        headers={"X-API-Key": "test-api-key"},
    )
    assert r_exp.status_code == 410

    with get_session_factory()() as db:
        denied = db.query(Approval).filter(Approval.run_id == run_id, Approval.authorized.is_(False)).all()
        assert len(denied) == 2


def test_conflict_detection_blocks_restore_and_shows_diff(client, test_settings, monkeypatch):
    run_id = _drive_to_awaiting_ok(client, test_settings)
    # Flagsmith live state drifted to 75% after breach!
    fake_fs = FakeFlagsmithServer(initial_v2_pct=75)
    _patch_flagsmith(monkeypatch, fake_fs)

    r_conf = client.post(
        f"/runs/{run_id}/approve",
        json={"approver": "arjun@example.com", "channel": "dashboard", "strategy": "restore"},
        headers={"X-API-Key": "test-api-key"},
    )
    assert r_conf.status_code == 409
    diff = r_conf.json()
    assert diff["expected_hash"] != diff["current_hash"]
    assert diff["before_state"]["variants"][1]["percentage_allocation"] == 0
    assert diff["after_state"]["variants"][1]["percentage_allocation"] == 50
    assert diff["current_state"]["variants"][1]["percentage_allocation"] == 75
    assert fake_fs.write_count == 0


def test_successful_restore_idempotency_and_verification_resolved(client, test_settings, monkeypatch):
    run_id = _drive_to_awaiting_ok(client, test_settings)
    fake_fs = FakeFlagsmithServer(initial_v2_pct=50)
    _patch_flagsmith(monkeypatch, fake_fs)

    r1 = client.post(
        f"/runs/{run_id}/approve",
        json={
            "approver": "arjun@example.com",
            "channel": "slack",
            "strategy": "restore",
            "idempotency_key": "idem-123",
        },
        headers={"X-API-Key": "test-api-key"},
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["run"]["state"] == "VERIFYING"
    assert d1["recovery"]["config_verified"] is True
    assert fake_fs.v2_pct == 0
    assert fake_fs.write_count == 1

    # Retry with same idempotency_key -> no second write!
    r2 = client.post(
        f"/runs/{run_id}/approve",
        json={
            "approver": "arjun@example.com",
            "channel": "slack",
            "strategy": "restore",
            "idempotency_key": "idem-123",
        },
        headers={"X-API-Key": "test-api-key"},
    )
    assert r2.status_code == 200
    assert fake_fs.write_count == 1

    # Health verification passes -> RESOLVED
    pol = load_policy(test_settings.resolved_policy_path())
    good_prom = MockPromConnector(
        test_settings, counts={"new_checkout:v1": (14, 3600), "new_checkout:v2": (15, 3600)}
    )
    with get_session_factory()() as db:
        run = db.get(GuardrailRun, run_id)
        run = evaluate_run_step(
            db,
            run,
            policy=pol,
            prom=good_prom,
            flagsmith=FlagsmithClient(test_settings),
            settings=test_settings,
        )
        assert run.state == "RESOLVED"
        inc = client.get(f"/incidents/{run.incident_id}").json()
        assert inc["status"] == "RESOLVED"


def test_restore_ok_but_metrics_still_poor_escalates(client, test_settings, monkeypatch):
    run_id = _drive_to_awaiting_ok(client, test_settings)
    fake_fs = FakeFlagsmithServer(initial_v2_pct=50)
    _patch_flagsmith(monkeypatch, fake_fs)

    r1 = client.post(
        f"/runs/{run_id}/approve",
        json={"approver": "meera@example.com", "channel": "dashboard", "strategy": "restore"},
        headers={"X-API-Key": "test-api-key"},
    )
    assert r1.status_code == 200

    # Metrics STILL bad during verification -> ESCALATED, never auto-resolved
    pol = load_policy(test_settings.resolved_policy_path())
    still_bad_prom = MockPromConnector(
        test_settings, counts={"new_checkout:v1": (14, 3600), "new_checkout:v2": (240, 3600)}
    )
    with get_session_factory()() as db:
        run = db.get(GuardrailRun, run_id)
        run = evaluate_run_step(
            db,
            run,
            policy=pol,
            prom=still_bad_prom,
            flagsmith=FlagsmithClient(test_settings),
            settings=test_settings,
        )
        assert run.state == "ESCALATED"
        inc = client.get(f"/incidents/{run.incident_id}").json()
        assert inc["status"] == "ESCALATED"
        assert inc["closed_at"] is None


def test_rate_limit_blocks_second_recovery_within_10_minutes(client, test_settings, monkeypatch):
    run1_id = _drive_to_awaiting_ok(client, test_settings)
    fake_fs = FakeFlagsmithServer(initial_v2_pct=50)
    _patch_flagsmith(monkeypatch, fake_fs)

    r1 = client.post(
        f"/runs/{run1_id}/approve",
        json={"approver": "arjun@example.com", "strategy": "restore"},
        headers={"X-API-Key": "test-api-key"},
    )
    assert r1.status_code == 200

    # Second breach on same flag within 10 minutes
    b2 = make_flagsmith_webhook(flag="new_checkout", timestamp="2026-11-26T14:04:00Z", prev_v2=0, new_v2=50)
    r_hook2 = client.post("/hooks/flagsmith", content=b2, headers={"X-Flagsmith-Signature": sign_webhook(b2)})
    run2_id = r_hook2.json()["run_ids"][0]
    pol = load_policy(test_settings.resolved_policy_path())
    bad_prom = MockPromConnector(
        test_settings, counts={"new_checkout:v1": (14, 3600), "new_checkout:v2": (245, 3600)}
    )
    with get_session_factory()() as db:
        run2 = db.get(GuardrailRun, run2_id)
        for _ in range(3):
            run2 = evaluate_run_step(db, run2, policy=pol, prom=bad_prom, settings=test_settings)

    fake_fs.v2_pct = 50
    r2 = client.post(
        f"/runs/{run2_id}/approve",
        json={"approver": "arjun@example.com", "strategy": "restore"},
        headers={"X-API-Key": "test-api-key"},
    )
    assert r2.status_code == 429


def test_override_conflict_explicit_confirmation_and_auto_mode(client, test_settings, monkeypatch):
    # 1. Explicit override_conflict=True proceeds after 409 conflict
    run_id = _drive_to_awaiting_ok(client, test_settings)
    fake_fs = FakeFlagsmithServer(initial_v2_pct=75)
    _patch_flagsmith(monkeypatch, fake_fs)

    r_override = client.post(
        f"/runs/{run_id}/approve",
        json={
            "approver": "arjun@example.com",
            "channel": "dashboard",
            "strategy": "restore",
            "override_conflict": True,
        },
        headers={"X-API-Key": "test-api-key"},
    )
    assert r_override.status_code == 200
    assert fake_fs.v2_pct == 0

    # 2. mode=auto (staging-auto) automatically executes recovery on 3rd breach look
    b_auto = make_flagsmith_webhook(
        flag="staging_flag",
        env="staging",
        timestamp="2026-11-26T16:00:00Z",
        prev_v2=0,
        new_v2=50,
    )
    r_hook = client.post(
        "/hooks/flagsmith", content=b_auto, headers={"X-Flagsmith-Signature": sign_webhook(b_auto)}
    )
    auto_run_id = r_hook.json()["run_ids"][0]
    pol = load_policy(test_settings.resolved_policy_path())
    bad_prom = MockPromConnector(
        test_settings, counts={"staging_flag:v1": (10, 3000), "staging_flag:v2": (240, 3000)}
    )
    fake_fs_auto = FakeFlagsmithServer(initial_v2_pct=50)
    _patch_flagsmith(monkeypatch, fake_fs_auto)

    with get_session_factory()() as db:
        run = db.get(GuardrailRun, auto_run_id)
        for _ in range(3):
            run = evaluate_run_step(
                db,
                run,
                policy=pol,
                prom=bad_prom,
                flagsmith=FlagsmithClient(test_settings),
                settings=test_settings,
            )
        assert run.state == "VERIFYING"
        assert fake_fs_auto.v2_pct == 0
