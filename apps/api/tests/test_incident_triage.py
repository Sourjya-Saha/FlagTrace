"""Tests for Track 02 AI triage brief persistence, endpoints, and postmortem integration."""

from __future__ import annotations

from tests.test_recovery_verification import _drive_to_awaiting_ok


def test_incident_triage_upsert_get_notified_and_postmortem(client, test_settings) -> None:
    run_id = _drive_to_awaiting_ok(client, test_settings)
    run_data = client.get(f"/runs/{run_id}").json()
    inc_id = run_data["incident_id"]
    assert run_data["triage"] is None

    # Unauthenticated write rejected
    unauth = client.post(
        f"/incidents/{inc_id}/triage",
        json={
            "run_id": run_id,
            "model": "gpt-4o-mini",
            "source_mode": "openai+flagsmith-api",
            "code_path": "apps/shopkart/shopkart/main.py:111 (checkout)",
            "fault_mechanism": "v2 branch injects HTTP 500 when BUG_RATE triggers",
            "blast_radius": "50% checkout traffic; promo_banner only affects GET / banner text",
            "conflict_status": "No conflict; COMPLETE before snapshot available",
            "recommendation": "Approve exact restore of new_checkout v2 -> 0%",
            "evidence_refs": ["apps/shopkart/shopkart/main.py:111", "POST /checkout"],
            "red_herrings": [{"flag": "promo_banner", "reason": "GET / only, 0 errors"}],
        },
    )
    assert unauth.status_code == 401

    created = client.post(
        f"/incidents/{inc_id}/triage",
        headers={"X-FlagTrace-Key": "test-api-key"},
        json={
            "run_id": run_id,
            "model": "gpt-4o-mini",
            "source_mode": "openai+flagsmith-api",
            "code_path": "apps/shopkart/shopkart/main.py:111 (checkout)",
            "fault_mechanism": "v2 branch injects HTTP 500 when BUG_RATE triggers",
            "blast_radius": "50% checkout traffic; promo_banner only affects GET / banner text",
            "conflict_status": "No conflict; COMPLETE before snapshot available",
            "recommendation": "Approve exact restore of new_checkout v2 -> 0%",
            "evidence_refs": ["apps/shopkart/shopkart/main.py:111", "POST /checkout"],
            "red_herrings": [{"flag": "promo_banner", "reason": "GET / only, 0 errors"}],
        },
    )
    assert created.status_code == 200
    triage = created.json()
    assert triage["incident_id"] == inc_id
    assert triage["slack_notified"] is False
    assert "shopkart/main.py" in triage["code_path"]

    # Exposed on GET /incidents/{id}/triage, GET /incidents/{id}, and GET /runs/{id}
    assert client.get(f"/incidents/{inc_id}/triage").json()["id"] == triage["id"]
    assert client.get(f"/incidents/{inc_id}").json()["triage"]["model"] == "gpt-4o-mini"
    assert client.get(f"/runs/{run_id}").json()["triage"]["id"] == triage["id"]

    # Upsert updates cleanly
    updated = client.post(
        f"/incidents/{inc_id}/triage",
        headers={"X-FlagTrace-Key": "test-api-key"},
        json={
            "run_id": run_id,
            "model": "gpt-4o-mini",
            "source_mode": "openai+flagsmith-mcp",
            "code_path": "apps/shopkart/shopkart/main.py:111-129",
            "fault_mechanism": "v2 branch injects HTTP 500 payment timeout",
            "blast_radius": "50% checkout traffic; promo_banner ruled out",
            "conflict_status": "No conflict",
            "recommendation": "Human approval needed to restore v2 -> 0%",
            "evidence_refs": ["git:82f590b"],
            "red_herrings": [],
        },
    )
    assert updated.status_code == 200
    assert updated.json()["id"] == triage["id"]
    assert updated.json()["source_mode"] == "openai+flagsmith-mcp"

    # Ack Slack notification
    acked = client.post(
        f"/incidents/{inc_id}/triage/notified",
        headers={"X-FlagTrace-Key": "test-api-key"},
    )
    assert acked.status_code == 200
    assert acked.json()["slack_notified"] is True

    # Postmortem includes AI Triage section
    pm = client.get(f"/export/postmortem/{inc_id}").text
    assert "## AI Triage Brief" in pm
    assert "v2 branch injects HTTP 500 payment timeout" in pm
