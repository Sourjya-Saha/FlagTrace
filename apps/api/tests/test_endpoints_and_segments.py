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
