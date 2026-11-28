"""Tests for Track 02 sandbox fix proposal endpoints and human-gated Flagsmith Copilot."""

from __future__ import annotations

import httpx
import respx

from flagtrace_api.routers import copilot as copilot_router
from tests.test_recovery_verification import _drive_to_awaiting_ok


def test_sandbox_fix_proposal_and_human_approval_gate(client, test_settings) -> None:
    run_id = _drive_to_awaiting_ok(client, test_settings)
    inc_id = client.get(f"/runs/{run_id}").json()["incident_id"]
    assert client.get(f"/incidents/{inc_id}").json()["fix_proposal"] is None

    # Create verified sandbox fix proposal
    resp = client.post(
        f"/incidents/{inc_id}/fix",
        headers={"X-FlagTrace-Key": "test-api-key"},
        json={
            "run_id": run_id,
            "model": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
            "target_file": "apps/checkout-service/backend/checkout_backend/payment_processor.py",
            "patch_diff": "--- a/payment_processor.py\n+++ b/payment_processor.py\n@@ -76,1 +76,2 @@\n-    return str(currency_info['symbol'])\n+    return _resolve_currency_symbol_v1(currency_info, currency)",
            "repro_output": "FAIL BEFORE FIX: HTTP 500 TypeError: 'NoneType' object is not subscriptable",
            "verify_output": "PASS AFTER FIX: HTTP 200 completed; pytest 1 passed",
            "verify_passed": True,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "PROPOSED"
    assert client.get(f"/incidents/{inc_id}/fix").json()["verify_passed"] is True
    assert client.get(f"/incidents/{inc_id}").json()["fix_proposal"]["status"] == "PROPOSED"

    # Unauthorized approver blocked
    bad = client.post(
        f"/incidents/{inc_id}/fix/approve",
        headers={"X-FlagTrace-Key": "test-api-key"},
        json={"approver": "stranger@example.com", "channel": "dashboard"},
    )
    assert bad.status_code == 403

    # Allow-listed approver succeeds
    ok = client.post(
        f"/incidents/{inc_id}/fix/approve",
        headers={"X-FlagTrace-Key": "test-api-key"},
        json={"approver": "arjun@example.com", "channel": "dashboard"},
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "APPROVED_APPLIED"
    assert "arjun@example.com" in ok.json()["applied_by"]

    # Postmortem includes sandbox verification section
    pm = client.get(f"/export/postmortem/{inc_id}").text
    assert "## Sandbox Fix Proposal" in pm
    assert "APPROVED_APPLIED" in pm


def test_copilot_prompt_and_human_execute(client, test_settings, monkeypatch) -> None:
    monkeypatch.setattr(test_settings, "flagsmith_url", "http://flagsmith.test")
    monkeypatch.setattr(test_settings, "flagsmith_admin_token", "fs-admin-tok")
    monkeypatch.setattr(test_settings, "flagsmith_project_id", 1)

    with respx.mock(assert_all_called=False) as router:
        router.post("http://agent:8082/copilot/ask").mock(
            side_effect=httpx.ConnectError("agent offline in unit test")
        )
        router.get("http://flagsmith.test/api/v1/projects/1/features/").respond(
            200,
            json=[
                {"id": 1, "name": "promo_banner", "type": "STANDARD"},
                {"id": 2, "name": "new_checkout", "type": "MULTIVARIATE"},
            ],
        )
        router.get("http://flagsmith.test/api/v1/environments/").respond(
            200, json=[{"id": 10, "name": "production", "api_key": "env_prod_key"}]
        )
        router.get("http://flagsmith.test/api/v1/features/featurestates/").respond(
            200,
            json=[
                {
                    "id": 99,
                    "enabled": False,
                    "feature": 1,
                    "environment": 10,
                    "feature_state_value": None,
                    "multivariate_feature_state_values": [],
                }
            ],
        )

        # Read-only question
        ans = client.post(
            "/agent/prompt",
            json={"prompt": "Which flags does guest-demo-1 see?", "env": "production"},
        )
        assert ans.status_code == 200
        assert ans.json()["kind"] == "answer"
        assert ans.json()["requires_approval"] is False
        assert "promo_banner" in ans.json()["answer_markdown"]

        # Mutation prompt -> requires_approval=True (does NOT write yet!)
        prop = client.post(
            "/agent/prompt",
            json={"prompt": "Enable promo_banner in production", "env": "production"},
        )
        assert prop.status_code == 200
        assert prop.json()["kind"] == "proposal"
        assert prop.json()["requires_approval"] is True
        assert prop.json()["action_type"] == "toggle_flag"
        assert prop.json()["flag"] == "promo_banner"

        # Execute rejected without key
        no_key = client.post(
            "/agent/execute",
            json={
                "approver": "arjun@example.com",
                "action_type": "toggle_flag",
                "env": "production",
                "flag": "promo_banner",
                "params": {"enabled": True},
            },
        )
        assert no_key.status_code == 401

        # Execute rejected for non-allow-listed approver
        denied = client.post(
            "/agent/execute",
            headers={"X-FlagTrace-Key": "test-api-key"},
            json={
                "approver": "nobody@example.com",
                "action_type": "toggle_flag",
                "env": "production",
                "flag": "promo_banner",
                "params": {"enabled": True},
            },
        )
        assert denied.status_code == 403

        # Mock Flagsmith PUT on approved execute
        router.put("http://flagsmith.test/api/v1/environments/env_prod_key/featurestates/99/").respond(
            200, json={"id": 99, "enabled": True}
        )
        exe = client.post(
            "/agent/execute",
            headers={"X-FlagTrace-Key": "test-api-key"},
            json={
                "approver": "arjun@example.com",
                "action_type": "toggle_flag",
                "env": "production",
                "flag": "promo_banner",
                "params": {"enabled": True},
            },
        )
        assert exe.status_code == 200
        assert exe.json()["status"] == "EXECUTED"
        assert exe.json()["flag"] == "promo_banner"
        assert copilot_router is not None
        assert httpx is not None
