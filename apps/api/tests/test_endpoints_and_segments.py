"""Tests for segment-override snapshots, series endpoint, dismiss, notified, and healthz/metrics."""

from __future__ import annotations

from flagtrace_api.snapshots.canonical import canonicalize_feature_state, hash_canonical_state
from tests.conftest import make_flagsmith_webhook, sign_webhook
from tests.test_recovery_verification import _drive_to_awaiting_ok


def test_segment_override_canonical_hash_preserved():
    raw_a = {
        "enabled": True,
        "feature_state_value": "v1",
        "feature_segment": {"segment": {"id": 9, "name": "beta_users"}, "priority": 1},
        "multivariate_feature_state_values": [
            {"multivariate_feature_option": {"id": 202, "value": "v2"}, "percentage_allocation": 100},
            {"multivariate_feature_option": {"id": 201, "value": "v1"}, "percentage_allocation": 0},
        ],
    }
    raw_b = {
        "enabled": True,
        "feature_state_value": "v1",
        "feature_segment": {"segment": {"id": 9, "name": "beta_users"}, "priority": 1},
        "multivariate_feature_state_values": [
            {"multivariate_feature_option": {"id": 999, "value": "v1"}, "percentage_allocation": 0},
            {"multivariate_feature_option": {"id": 888, "value": "v2"}, "percentage_allocation": 100},
        ],
    }
    ca = canonicalize_feature_state(raw_a)
    cb = canonicalize_feature_state(raw_b)
    assert ca["segment_overrides"][0]["segment_name"] == "beta_users"
    assert hash_canonical_state(ca) == hash_canonical_state(cb)


def test_notified_dismiss_series_guardrails_healthz_metrics(client, test_settings):
    run_id = _drive_to_awaiting_ok(client, test_settings)

    # Slack bot polling before notified
    unnotified = client.get("/runs?state=AWAITING_OK&notified=false").json()
    assert len(unnotified) == 1
    assert unnotified[0]["id"] == run_id

    notified_resp = client.post(f"/runs/{run_id}/notified", headers={"X-API-Key": "test-api-key"})
    assert notified_resp.status_code == 200
    assert notified_resp.json()["notified"] is True

    assert client.get("/runs?state=AWAITING_OK&notified=false").json() == []

    # Incident series (Prometheus down -> BLIND)
    inc_id = notified_resp.json()["incident_id"]
    series = client.get(f"/incidents/{inc_id}/series?sli=error_rate&minutes=30").json()
    assert series["telemetry_status"] == "BLIND"
    assert len(series["markers"]) >= 2

    # Dismiss run
    dis = client.post(
        f"/runs/{run_id}/dismiss",
        json={"approver": "arjun@example.com", "channel": "slack", "reason": "Expected load test"},
        headers={"X-API-Key": "test-api-key"},
    )
    assert dis.status_code == 200
    assert dis.json()["state"] == "DISMISSED"

    # Guardrails, healthz, metrics
    gr = client.get("/guardrails").json()
    assert gr["policy_version"] == 3
    assert len(gr["guardrails"]) == 2

    hz = client.get("/healthz").json()
    assert hz["database"] is True
    assert hz["policy_version"] == 3

    met = client.get("/metrics")
    assert met.status_code == 200
    assert "flagtrace_webhooks_received_total" in met.text

    # Segment override webhook accepted cleanly
    seg_body = make_flagsmith_webhook(
        flag="new_checkout",
        timestamp="2026-11-26T14:50:00Z",
        segment_override={"segment": {"id": 9, "name": "beta_users"}, "priority": 1},
    )
    seg_resp = client.post(
        "/hooks/flagsmith",
        content=seg_body,
        headers={"X-Flagsmith-Signature": sign_webhook(seg_body)},
    )
    assert seg_resp.status_code == 200


def test_canonical_handles_integer_feature_segment_from_admin_api():
    base = {"enabled": True, "feature_state_value": "v1", "multivariate_feature_state_values": []}
    overrides = [
        {
            "id": 2,
            "enabled": True,
            "feature_state_value": {"type": "unicode", "string_value": "v2"},
            "feature_segment": 1,
            "multivariate_feature_state_values": [],
        }
    ]
    canon = canonicalize_feature_state(base, segment_overrides=overrides)
    assert len(canon["segment_overrides"]) == 1
    assert canon["segment_overrides"][0]["segment_name"] == "1"
    assert canon["segment_overrides"][0]["value"] == "v2"


def test_ui_and_slack_convenience_fields_and_flag_explorer_policy_series(client, test_settings):
    run_id = _drive_to_awaiting_ok(client, test_settings)

    run = client.get(f"/runs/{run_id}").json()
    assert run["control"] == "v1"
    assert run["actor"] == "priya@example.com"
    assert "0% -> 50%" in run["change_summary"]
    assert "new_checkout v2 = 0%" in run["restore_preview"]
    assert "P(v2 worse)" in run["evidence_summary"]
    assert run["approval_expires_at"] is not None
    assert run["attribution_coverage"] == 0.99

    inc = client.get(f"/incidents/{run['incident_id']}").json()
    assert inc["has_conflict"] is False
    assert inc["approval_expires_at"] is not None

    flags = client.get("/flags").json()
    assert any(f["flag"] == "new_checkout" and f["latest_run_state"] == "AWAITING_OK" for f in flags)

    pol = client.get("/policy").json()
    assert pol["version"] == 3
    assert "checkout-health" in pol["raw_yaml"]

    series = client.get("/series?flag=new_checkout&env=production&minutes=30").json()
    assert series["flag"] == "new_checkout"
    assert len(series["markers"]) >= 1


def test_promql_render_preserves_braces_from_policy(test_settings):
    from flagtrace_api.connectors.prometheus import PrometheusConnector
    from flagtrace_api.policy.schema import load_policy

    pol = load_policy(test_settings.resolved_policy_path())
    prom = PrometheusConnector(test_settings)
    for sli in pol.guardrails[0].slis:
        if sli.errors_query and sli.total_query:
            eq = prom.render_query(sli.errors_query, "new_checkout", "v2", "5m")
            tq = prom.render_query(sli.total_query, "new_checkout", "v2", "5m")
            assert 'flag="new_checkout"' in eq and 'variant="v2"' in eq and "[5m]" in eq
            assert 'route="/checkout"' in tq
        if sli.latency_query:
            lq = prom.render_query(sli.latency_query, "new_checkout", "v2", "5m")
            assert 'flag="new_checkout"' in lq and 'variant="v2"' in lq


def test_team_build_plan_compat_aliases_history_reliability_and_seed(client, test_settings):
    import sys
    from pathlib import Path

    from flagtrace_api.policy.schema import parse_policy_yaml

    # 1. String experiments list in YAML parses cleanly
    pol = parse_policy_yaml(
        """
version: 3
approvers: ["arjun@example.com"]
guardrails:
  - name: checkout-health
    flags: ["new_checkout"]
    environments: ["production"]
    control: "v1"
    slis:
      - name: error_rate
        errors_query: 'err{flag="{flag}",variant="{variant}"}[{window}]'
        total_query: 'tot{flag="{flag}",variant="{variant}"}[{window}]'
experiments: ["new_checkout"]
"""
    )
    assert pol.experiments[0].flag == "new_checkout"
    assert pol.experiments[0].guardrail == "checkout-health"

    # 2. seed_demo populates all states cleanly
    scripts_dir = Path(__file__).resolve().parents[3] / "scripts"
    sys.path.insert(0, str(scripts_dir))
    from seed_demo import seed_demo

    seeded = seed_demo(clear_existing=True)
    assert seeded["events"] >= 6
    assert seeded["incidents"] >= 4
    assert seeded["rollouts"] == 1

    # 3. GET /runs?state=awaiting_approval&notified=false works with lowercase alias
    runs = client.get("/runs?state=awaiting_approval&notified=false").json()
    assert len(runs) >= 1

    # 4. GET /flags/{flag}/history and /flags/{flag}/reliability
    hist = client.get("/flags/new_checkout/history").json()
    assert hist["flag"] == "new_checkout"
    assert len(hist["events"]) >= 1

    rel = client.get("/flags/new_checkout/reliability?minutes=5").json()
    assert rel["flag"] == "new_checkout"

    # 5. X-FlagTrace-Key and to_percent alias on /preflight
    pre = client.post(
        "/preflight",
        json={"flag": "new_checkout", "env": "production", "to_percent": 20},
        headers={"X-FlagTrace-Key": "test-api-key"},
    )
    assert pre.status_code == 200
    assert "checks" in pre.json()
