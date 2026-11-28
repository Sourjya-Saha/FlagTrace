"""Unit tests for FlagTrace Slack Block Kit card builder."""

from __future__ import annotations

from flagtrace_bot.cards import build_approval_blocks, build_outcome_blocks, build_triage_blocks


def test_build_approval_blocks_complete_snapshot() -> None:
    run = {
        "id": 77,
        "incident_id": 42,
        "guardrail": "checkout-health",
        "flag": "new_checkout",
        "env": "production",
        "actor": "priya@example.com",
        "change_summary": "0% -> 50% v2",
        "evidence_summary": "error_rate v2 6.8% vs v1 0.4%, P(worse)=0.999, n=3612",
        "restore_preview": "new_checkout v2 -> 0%",
        "approval_expires_at": "2026-11-27T08:48:12Z",
        "exact_restore_allowed": True,
        "has_conflict": False,
        "attribution_coverage": 0.992,
        "before_snapshot": {"provenance": "webhook_previous", "completeness": "COMPLETE"},
        "alternatives_summary": [{"label": "promo_banner", "score": 47.9}],
        "grafana_url": "http://localhost:3001/explore",
    }
    blocks = build_approval_blocks(run)
    assert blocks[0]["type"] == "header"
    assert "LIKELY CONTRIBUTOR" in blocks[0]["text"]["text"]
    actions = blocks[-1]["elements"]
    assert actions[0]["action_id"] == "flagtrace_approve"
    assert actions[0]["text"]["text"] == "Approve revert"


def test_build_approval_blocks_partial_snapshot_offers_disable() -> None:
    run = {
        "id": 78,
        "incident_id": 43,
        "guardrail": "checkout-health",
        "flag": "new_checkout",
        "env": "production",
        "exact_restore_allowed": False,
        "before_snapshot": {"provenance": "unknown", "completeness": "PARTIAL"},
    }
    blocks = build_approval_blocks(run)
    actions = blocks[-1]["elements"]
    assert actions[0]["action_id"] == "flagtrace_disable"
    assert actions[0]["text"]["text"] == "Disable flag"


def test_build_outcome_blocks() -> None:
    blocks = build_outcome_blocks(77, "RECOVERY STARTED", "arjun@example.com")
    assert "RECOVERY STARTED" in blocks[0]["text"]["text"]
    assert "arjun@example.com" in blocks[0]["text"]["text"]


def test_build_triage_blocks() -> None:
    triage = {
        "model": "gpt-4o-mini",
        "source_mode": "openai+flagsmith-api",
        "code_path": "apps/shopkart/shopkart/main.py:111 (checkout)",
        "fault_mechanism": "v2 branch injects HTTP 500 timeout",
        "blast_radius": "50% checkout traffic; promo_banner only affects GET /",
        "conflict_status": "No conflict; COMPLETE snapshot",
        "recommendation": "Approve exact restore of new_checkout v2 -> 0%",
    }
    blocks = build_triage_blocks(42, triage)
    assert blocks[0]["type"] == "header"
    assert "Incident #42" in blocks[0]["text"]["text"]
    assert "READ-ONLY AGENT" in blocks[1]["elements"][0]["text"]
    assert "promo_banner" in blocks[2]["text"]["text"]
