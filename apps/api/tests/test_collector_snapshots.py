"""Tests for F1 Change Collector, F2 Provenance Snapshots, and F3 Timeline."""

from __future__ import annotations

from flagtrace_api.collector.service import reconcile_audit_logs
from flagtrace_api.db import get_session_factory
from flagtrace_api.models import FlagEvent, Quarantine
from flagtrace_api.policy.schema import load_policy
from flagtrace_api.snapshots.flagsmith_client import FlagsmithClient
from tests.conftest import make_flagsmith_webhook, sign_webhook


def test_real_flagsmith_change_and_duplicate_dedupe(client):
    body = make_flagsmith_webhook(flag="new_checkout", prev_v2=0, new_v2=50)
    sig = sign_webhook(body)

    r1 = client.post("/hooks/flagsmith", content=body, headers={"X-Flagsmith-Signature": sig})
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["status"] == "accepted"
    assert d1["snapshot_completeness"] == "COMPLETE"
    assert d1["snapshot_provenance"] == "webhook_previous"
    assert len(d1["run_ids"]) == 1

    # Duplicate webhook must not create a second event or guardrail run
    r2 = client.post("/hooks/flagsmith", content=body, headers={"X-Flagsmith-Signature": sig})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["status"] == "duplicate"
    assert d2["event_id"] == d1["event_id"]

    ev_resp = client.get("/events?env=production&flag=new_checkout")
    assert ev_resp.status_code == 200
    events = ev_resp.json()["events"]
    assert len(events) == 1
    assert events[0]["actor"] == "priya@example.com"
    assert events[0]["source_ts"] is not None
    assert events[0]["received_at"] is not None


def test_invalid_signature_is_quarantined_and_not_processed(client):
    body = make_flagsmith_webhook(flag="new_checkout", prev_v2=0, new_v2=50)
    r = client.post(
        "/hooks/flagsmith",
        content=body,
        headers={"X-Flagsmith-Signature": "deadbeef"},
    )
    assert r.status_code == 401
    assert r.json()["status"] == "quarantined"

    with get_session_factory()() as db:
        assert db.query(FlagEvent).count() == 0
        assert db.query(Quarantine).count() == 1

    q_list = client.get("/quarantine").json()
    assert len(q_list) == 1
    assert "Signature" in q_list[0]["reason"]


def test_missing_fields_stay_unknown_and_partial_snapshot_disables_exact_restore(client):
    body = make_flagsmith_webhook(
        flag="new_checkout",
        actor=None,
        timestamp=None,
        include_previous=False,
    )
    sig = sign_webhook(body)
    r = client.post("/hooks/flagsmith", content=body, headers={"X-Flagsmith-Signature": sig})
    assert r.status_code == 200
    d = r.json()
    assert d["snapshot_completeness"] == "PARTIAL"
    assert d["snapshot_provenance"] == "unknown"

    ev = client.get("/events").json()["events"][0]
    assert ev["actor"] == "unknown"
    assert "actor" in ev["unknown_fields"]
    assert "source_ts" in ev["unknown_fields"]
    assert "previous_state" in ev["unknown_fields"]

    run = client.get(f"/runs/{d['run_ids'][0]}").json()
    assert run["exact_restore_allowed"] is False


def test_hash_chain_gap_marks_snapshot_partial(client):
    # Event 1: 0 -> 20
    b1 = make_flagsmith_webhook(
        flag="new_checkout", timestamp="2026-11-26T14:00:00Z", prev_v2=0, new_v2=20
    )
    r1 = client.post("/hooks/flagsmith", content=b1, headers={"X-Flagsmith-Signature": sign_webhook(b1)})
    assert r1.json()["snapshot_completeness"] == "COMPLETE"

    # Event 2: out-of-band edit happened (previous_state says 35%, not 20%!) -> hash chain gap!
    b2 = make_flagsmith_webhook(
        flag="new_checkout", timestamp="2026-11-26T14:05:00Z", prev_v2=35, new_v2=50
    )
    r2 = client.post("/hooks/flagsmith", content=b2, headers={"X-Flagsmith-Signature": sign_webhook(b2)})
    d2 = r2.json()
    assert d2["snapshot_completeness"] == "PARTIAL"

    run2 = client.get(f"/runs/{d2['run_ids'][0]}").json()
    assert run2["exact_restore_allowed"] is False
    assert "Hash chain gap" in (run2["before_snapshot"]["chain_note"] or "")


def test_external_events_and_audit_log_reconciliation(client, test_settings):
    # External deploy event
    ext_r = client.post(
        "/external-events",
        json={"kind": "deploy", "service": "shopkart", "env": "production", "ref": "v2026.11.26"},
        headers={"X-API-Key": "test-api-key"},
    )
    assert ext_r.status_code == 201

    # Mock Flagsmith audit log polling when webhook was missed
    class StubFlagsmith(FlagsmithClient):
        def list_audit_logs(self, project_id=None, page_size=50):
            return [
                {
                    "id": 999,
                    "created_date": "2026-11-26T15:00:00Z",
                    "log": "Flag state updated for feature new_checkout",
                    "related_object_type": "FEATURE_STATE",
                    "environment": {"id": 2, "name": "production"},
                    "author": {"email": "meera@example.com"},
                }
            ]

    pol = load_policy(test_settings.resolved_policy_path())
    with get_session_factory()() as db:
        added = reconcile_audit_logs(db, StubFlagsmith(test_settings), pol)
        assert added == 1
        # Running again is idempotent
        assert reconcile_audit_logs(db, StubFlagsmith(test_settings), pol) == 0

    ev_resp = client.get("/events?env=production").json()
    assert len(ev_resp["events"]) == 1
    assert ev_resp["events"][0]["source"] == "audit_reconcile"
    assert len(ev_resp["external_events"]) == 1
    assert ev_resp["external_events"][0]["ref"] == "v2026.11.26"
