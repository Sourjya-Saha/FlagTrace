"""Unit & integration tests for the Track 02 read-only AI Triage Sidecar."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import httpx
import respx

from flagtrace_agent.code_analyzer import find_flag_references
from flagtrace_agent.config import AgentConfig
from flagtrace_agent.copilot import handle_copilot_prompt
from flagtrace_agent.flagsmith_reader import ALLOW_FLAGSMITH_WRITES, FlagsmithReadOnlyClient
from flagtrace_agent.main import process_pending_incidents
from flagtrace_agent.sandbox_fixer import generate_and_verify_sandbox_fix
from flagtrace_agent.triager import triage_incident

REPO_ROOT = Path(__file__).resolve().parents[3]


def _make_config(openai_api_key: str = "") -> AgentConfig:
    return AgentConfig(
        flagtrace_api_url="http://flagtrace-api:8080",
        flagtrace_api_key="test-key",
        flagsmith_url="http://flagsmith:8000",
        flagsmith_token="fs-test-token",
        flagsmith_server_key="ser.test",
        flagsmith_project_id=1,
        openai_api_key=openai_api_key,
        openai_model="gpt-4o-mini",
        openai_base_url="https://api.openai.com/v1",
        repo_root=REPO_ROOT,
        poll_interval_s=1.0,
        agent_port=8082,
    )


def test_flagsmith_reader_has_zero_write_methods() -> None:
    assert ALLOW_FLAGSMITH_WRITES is False
    src = Path(FlagsmithReadOnlyClient.__module__.replace(".", "/") + ".py")
    if not src.exists():
        src = Path(__file__).resolve().parents[1] / "flagtrace_agent" / "flagsmith_reader.py"
    tree = ast.parse(src.read_text(encoding="utf-8"))
    http_methods = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    for forbidden in ("post", "put", "patch", "delete"):
        assert forbidden not in http_methods


def test_find_flag_references_identifies_checkout_service_and_promo() -> None:
    nc_refs = find_flag_references(REPO_ROOT, "new_checkout")
    pb_refs = find_flag_references(REPO_ROOT, "promo_banner")
    assert nc_refs and any("checkout_backend/main.py" in r.path for r in nc_refs)
    assert pb_refs and any("checkout_backend/main.py" in r.path for r in pb_refs)
    assert any("calculate_total" in r.snippet or "currency_info" in r.snippet for r in nc_refs)


async def test_triage_deterministic_fallback_handles_red_herring() -> None:
    cfg = _make_config(openai_api_key="")
    incident = {
        "id": 7,
        "env": "production",
        "title": "checkout 5xx",
        "status": "OPEN",
        "has_conflict": False,
        "before_snapshot": {"completeness": "COMPLETE", "provenance": "webhook_previous"},
        "suspects": [
            {"label": "new_checkout", "kind": "flag", "score": 88.0},
            {"label": "promo_banner", "kind": "flag", "score": 31.0},
        ],
    }
    run = {
        "id": 15,
        "incident_id": 7,
        "flag": "new_checkout",
        "variant": "v2",
        "env": "production",
        "change_summary": "new_checkout (production) v2 0% -> 50%",
        "evidence_summary": "error_rate v2 7.1% vs v1 0.0%, P(v2 worse) 1.000",
        "restore_preview": "new_checkout v2 = 0%",
        "exact_restore_allowed": True,
        "alternatives_summary": [
            {"label": "new_checkout (FLAG_UPDATED)", "score": 91.0},
            {"label": "promo_banner (FLAG_UPDATED)", "score": 31.0},
            {"label": "deploy checkout-service release-2026.11.26", "score": 49.1},
        ],
    }
    with respx.mock(assert_all_called=False) as router:
        router.get("http://flagsmith:8000/api/v1/projects/1/features/").respond(
            200, json=[{"id": 1, "name": "new_checkout", "type": "MULTIVARIATE"}]
        )
        router.get("http://flagsmith:8000/api/v1/environments/").respond(
            200, json=[{"id": 1, "name": "production"}]
        )
        router.get("http://flagsmith:8000/api/v1/projects/1/audit/").respond(200, json=[])
        brief = await triage_incident(incident, run, cfg)

    assert brief["model"] == "deterministic-fallback"
    assert "checkout_backend/main.py" in brief["code_path"]
    assert "promo_banner" in brief["blast_radius"]
    assert "checkout_backend/main.py" in brief["blast_radius"]
    assert "new_checkout (FLAG_UPDATED)" not in brief["blast_radius"]
    assert "No conflict" in brief["conflict_status"]
    assert "Human approval required" in brief["recommendation"]


async def test_process_pending_incidents_uses_openai_and_posts_triage() -> None:
    cfg = _make_config(openai_api_key="sk-test-fake")
    posted: list[dict] = []

    with respx.mock(assert_all_called=False) as router:
        router.get("http://flagtrace-api:8080/runs").respond(
            200,
            json=[
                {
                    "id": 99,
                    "incident_id": 12,
                    "flag": "new_checkout",
                    "variant": "v2",
                    "env": "production",
                    "state": "AWAITING_OK",
                    "triage": None,
                    "exact_restore_allowed": True,
                }
            ],
        )
        router.get("http://flagtrace-api:8080/incidents/12").respond(
            200,
            json={
                "id": 12,
                "env": "production",
                "title": "checkout spike",
                "status": "OPEN",
                "has_conflict": False,
                "triage": None,
                "suspects": [{"label": "new_checkout", "kind": "flag", "score": 91.0}],
            },
        )
        router.get("http://flagsmith:8000/api/v1/projects/1/features/").respond(200, json=[])
        router.get("http://flagsmith:8000/api/v1/environments/").respond(200, json=[])
        router.get("http://flagsmith:8000/api/v1/projects/1/audit/").respond(200, json=[])

        router.post("https://api.openai.com/v1/chat/completions").respond(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "code_path": (
                                        "apps/checkout-service/backend/"
                                        "checkout_backend/main.py:258 (POST /checkout)"
                                    ),
                                    "fault_mechanism": "v2 guest currency TypeError path",
                                    "blast_radius": (
                                        "50% checkout traffic; promo_banner only GET /storefront"
                                    ),
                                    "conflict_status": "Clean snapshot, zero Flagsmith drift",
                                    "recommendation": "Approve restore of new_checkout v2 -> 0%",
                                    "evidence_refs": [
                                        "apps/checkout-service/backend/checkout_backend/main.py:258"
                                    ],
                                    "red_herrings": [
                                        {"flag": "promo_banner", "reason": "GET /storefront only"}
                                    ],
                                }
                            )
                        }
                    }
                ]
            },
        )

        def _capture_triage(request: httpx.Request) -> httpx.Response:
            posted.append(json.loads(request.content))
            return httpx.Response(200, json={"id": 1, "incident_id": 12, **posted[-1]})

        router.post("http://flagtrace-api:8080/incidents/12/triage").mock(side_effect=_capture_triage)

        count = await process_pending_incidents(cfg, enable_sandbox_fix=False)

    assert count == 1
    assert len(posted) == 1
    assert posted[0]["model"] == "gpt-4o-mini"
    assert "promo_banner" in posted[0]["blast_radius"]


async def test_sandbox_fixer_reproduces_bug_patches_and_verifies_pytest() -> None:
    cfg = _make_config(openai_api_key="")
    fix = await generate_and_verify_sandbox_fix(
        {"id": 99, "env": "production"},
        {"id": 55, "flag": "new_checkout", "variant": "v2"},
        cfg,
    )
    assert fix is not None
    assert fix["verify_passed"] is True
    assert "HTTP 500" in fix["repro_output"]
    assert "TypeError" in fix["repro_output"]
    assert "HTTP 200" in fix["verify_output"]
    assert "passed" in fix["verify_output"]
    assert "_resolve_currency_symbol_v2" in fix["patch_diff"]
    assert "_resolve_currency_symbol_v1" in fix["patch_diff"]


async def test_copilot_explains_flags_and_requires_approval_for_rollout() -> None:
    cfg = _make_config(openai_api_key="")
    with respx.mock(assert_all_called=False) as router:
        router.get("http://flagsmith:8000/api/v1/projects/1/features/").respond(
            200, json=[{"id": 1, "name": "promo_banner"}, {"id": 2, "name": "new_checkout"}]
        )
        router.get("http://flagsmith:8000/api/v1/environments/").respond(
            200, json=[{"id": 1, "name": "production", "api_key": "env_prod"}]
        )
        router.get("http://flagsmith:8000/api/v1/environments/env_prod/featurestates/").respond(
            200, json=[]
        )
        router.get("http://flagsmith:8000/api/v1/projects/1/audit/").respond(200, json=[])
        router.get("http://flagsmith:8000/api/v1/identities/").respond(
            200,
            json={
                "flags": [
                    {"feature": {"name": "promo_banner"}, "enabled": False, "feature_state_value": None},
                    {"feature": {"name": "new_checkout"}, "enabled": True, "feature_state_value": "v2"},
                ]
            },
        )

        ans = await handle_copilot_prompt("Which flags does guest-demo-1 see?", "production", cfg)
        assert ans["kind"] == "answer"
        assert ans["requires_approval"] is False
        assert "new_checkout" in ans["answer_markdown"]

        prop = await handle_copilot_prompt(
            "Start guarded canary rollout on new_checkout at 5% and 20%", "production", cfg
        )
        assert prop["kind"] == "proposal"
        assert prop["requires_approval"] is True
        assert prop["action_type"] == "start_rollout"
        assert prop["flag"] == "new_checkout"
        assert prop["params"]["stages"] == [5, 20]
