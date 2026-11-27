"""Change Collector service (F1 & F3)."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from flagtrace_api.config import Settings, get_settings
from flagtrace_api.metrics import WEBHOOK_PROCESSING_LATENCY, WEBHOOKS_RECEIVED
from flagtrace_api.models import (
    ExternalEvent,
    FlagEvent,
    GuardrailRun,
    Quarantine,
    Recovery,
    StateTransition,
)
from flagtrace_api.policy.schema import FlagTracePolicy, load_policy
from flagtrace_api.schemas import ExternalEventCreate, WebhookIngestResponse
from flagtrace_api.snapshots.canonical import canonicalize_feature_state, hash_canonical_state
from flagtrace_api.snapshots.flagsmith_client import FlagsmithClient
from flagtrace_api.snapshots.service import capture_event_snapshots


class WebhookRejectedError(Exception):
    """Raised when a webhook is quarantined due to invalid signature or malformed body."""

    def __init__(self, status_code: int, quarantine_id: int, reason: str):
        super().__init__(reason)
        self.status_code = status_code
        self.quarantine_id = quarantine_id
        self.reason = reason


def verify_flagsmith_signature(raw_body: bytes, signature: str | None, secret: str) -> bool:
    """Verify Flagsmith X-Flagsmith-Signature (HMAC-SHA256 hex digest)."""
    if not secret:
        return True
    if not signature:
        return False
    expected = hmac.new(key=secret.encode("utf-8"), msg=raw_body, digestmod=hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.lower(), signature.strip().lower())


def _parse_ts(raw_ts: Any) -> datetime | None:
    if not raw_ts or not isinstance(raw_ts, str):
        return None
    try:
        return datetime.fromisoformat(raw_ts.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return None


def _quarantine_webhook(
    db: Session,
    reason: str,
    headers: dict[str, str],
    raw_body: bytes,
) -> Quarantine:
    redacted_headers = {
        k: ("<redacted>" if k.lower() in ("authorization", "cookie") else v) for k, v in headers.items()
    }
    entry = Quarantine(
        reason=reason,
        raw_headers=redacted_headers,
        raw_body=raw_body.decode("utf-8", errors="replace"),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    WEBHOOKS_RECEIVED.labels(outcome="quarantined").inc()
    return entry


def _infer_target_variant(
    before_canon: dict[str, Any] | None,
    after_canon: dict[str, Any] | None,
    control: str,
) -> str:
    """Pick the non-control variant whose allocation increased (or first non-control)."""
    if not after_canon:
        return "v2"
    after_vars = after_canon.get("variants") or []
    before_map = {
        v["value"]: v["percentage_allocation"]
        for v in (before_canon.get("variants") or [] if before_canon else [])
    }
    best_variant: str | None = None
    best_delta = -1
    for v in after_vars:
        name = str(v["value"])
        if name == control:
            continue
        delta = int(v["percentage_allocation"]) - int(before_map.get(name, 0))
        if delta > best_delta:
            best_delta = delta
            best_variant = name
    if best_variant:
        return best_variant
    for v in after_vars:
        if str(v["value"]) != control:
            return str(v["value"])
    return "v2"


def ingest_flagsmith_webhook(
    db: Session,
    raw_body: bytes,
    headers: dict[str, str],
    settings: Settings | None = None,
    policy: FlagTracePolicy | None = None,
    flagsmith: FlagsmithClient | None = None,
    source: str = "webhook",
) -> WebhookIngestResponse:
    """Verify, normalize, dedupe, snapshot, and arm guardrails for a Flagsmith webhook."""
    t0 = time.perf_counter()
    cfg = settings or get_settings()
    pol = policy or load_policy(cfg.resolved_policy_path())

    sig = next((v for k, v in headers.items() if k.lower() == "x-flagsmith-signature"), None)
    if not verify_flagsmith_signature(raw_body, sig, cfg.flagsmith_webhook_secret):
        q = _quarantine_webhook(db, "Invalid or missing X-Flagsmith-Signature", headers, raw_body)
        raise WebhookRejectedError(401, q.id, q.reason)

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        q = _quarantine_webhook(db, f"Malformed JSON payload: {exc}", headers, raw_body)
        raise WebhookRejectedError(400, q.id, q.reason) from exc

    if not isinstance(payload, dict) or "event_type" not in payload or "data" not in payload:
        q = _quarantine_webhook(db, "Missing event_type or data in webhook payload", headers, raw_body)
        raise WebhookRejectedError(400, q.id, q.reason)

    event_type = str(payload["event_type"])
    data = payload["data"]
    if not isinstance(data, dict):
        q = _quarantine_webhook(db, "Webhook data field must be an object", headers, raw_body)
        raise WebhookRejectedError(400, q.id, q.reason)

    new_state = data.get("new_state")
    prev_state = data.get("previous_state")
    state_for_meta = (
        new_state if isinstance(new_state, dict) else (prev_state if isinstance(prev_state, dict) else None)
    )

    if not state_for_meta:
        q = _quarantine_webhook(db, f"No feature state in {event_type} webhook", headers, raw_body)
        raise WebhookRejectedError(400, q.id, q.reason)

    feature_meta = state_for_meta.get("feature") or {}
    env_meta = state_for_meta.get("environment") or {}
    flag_name = feature_meta.get("name")
    env_name = env_meta.get("name")
    if not flag_name or not env_name:
        q = _quarantine_webhook(db, "Missing feature.name or environment.name", headers, raw_body)
        raise WebhookRejectedError(400, q.id, q.reason)

    unknown_fields: list[str] = []
    actor_raw = data.get("changed_by")
    if actor_raw and isinstance(actor_raw, str) and actor_raw.strip():
        actor = actor_raw.strip()
    else:
        actor = "unknown"
        unknown_fields.append("actor")

    source_ts = _parse_ts(data.get("timestamp"))
    if source_ts is None:
        unknown_fields.append("source_ts")

    if prev_state is None:
        unknown_fields.append("previous_state")

    # Compute deterministic dedupe key
    after_canon = canonicalize_feature_state(new_state) if isinstance(new_state, dict) else None
    after_hash = hash_canonical_state(after_canon) if after_canon else "deleted"
    dedupe_basis = json.dumps(
        {
            "event_type": event_type,
            "env": env_name,
            "flag": flag_name,
            "source_ts": data.get("timestamp") or "",
            "after_hash": after_hash,
            "changed_by": actor,
        },
        sort_keys=True,
    )
    dedupe_key = hashlib.sha256(dedupe_basis.encode("utf-8")).hexdigest()

    existing = db.execute(select(FlagEvent).where(FlagEvent.dedupe_key == dedupe_key)).scalar_one_or_none()
    if existing is not None:
        WEBHOOKS_RECEIVED.labels(outcome="duplicate").inc()
        return WebhookIngestResponse(
            status="duplicate",
            event_id=existing.id,
            dedupe_key=dedupe_key,
            reason="Duplicate webhook ignored via dedupe_key",
        )

    project_meta = feature_meta.get("project") if isinstance(feature_meta.get("project"), dict) else {}
    event = FlagEvent(
        source_ts=source_ts,
        received_at=datetime.now(UTC),
        env=str(env_name),
        flag=str(flag_name),
        actor=actor,
        action=event_type,
        source=source,
        dedupe_key=dedupe_key,
        project_id=project_meta.get("id"),
        feature_id=feature_meta.get("id"),
        unknown_fields=unknown_fields,
        raw_payload=payload,
    )
    db.add(event)
    db.flush()

    fs_client = flagsmith or FlagsmithClient(cfg)
    before_snap, after_snap = capture_event_snapshots(
        db=db,
        event=event,
        new_state_raw=new_state if isinstance(new_state, dict) else None,
        previous_state_raw=prev_state if isinstance(prev_state, dict) else None,
        flagsmith=fs_client,
        snapshot_max_age_s=pol.defaults.snapshot_max_age_s(),
    )

    # Skip arming a new guardrail run if this webhook is the echo of FlagTrace's own recent restore
    now = datetime.now(UTC)
    recent_matching_recovery = (
        db.execute(
            select(Recovery.id)
            .join(GuardrailRun, Recovery.run_id == GuardrailRun.id)
            .where(
                GuardrailRun.env == event.env,
                GuardrailRun.flag == event.flag,
                Recovery.to_hash == (after_snap.state_hash if after_snap else ""),
                Recovery.created_at >= now - timedelta(seconds=120),
            )
            .limit(1)
        ).scalar_one_or_none()
        if after_snap is not None
        else None
    )

    # Arm matching guardrails -> WATCHING -> CHANGE_SEEN -> OBSERVING
    run_ids: list[int] = []
    if recent_matching_recovery is None:
        for guardrail in pol.match_guardrails(event.flag, event.env):
            params = pol.effective_params(guardrail)
            variant = _infer_target_variant(
                before_snap.state_json if before_snap else None,
                after_snap.state_json if after_snap else None,
                guardrail.control,
            )
            run = GuardrailRun(
                event_id=event.id,
                guardrail=guardrail.name,
                env=event.env,
                flag=event.flag,
                variant=variant,
                state="OBSERVING",
                policy_version=pol.version,
                looks=0,
                consecutive_breaches=0,
                next_check_at=now + timedelta(seconds=params["grace_s"]),
                started_at=now,
            )
            db.add(run)
            db.flush()

            # Persist explicit state transitions matching Figure 5
            db.add_all(
                [
                    StateTransition(
                        run_id=run.id,
                        from_state="WATCHING",
                        to_state="CHANGE_SEEN",
                        actor=f"system:{source}",
                        policy_version=pol.version,
                        reason=f"Event #{event.id} captured ({before_snap.provenance if before_snap else 'unknown'})",
                        evidence_json={
                            "event_id": event.id,
                            "before_completeness": before_snap.completeness if before_snap else "PARTIAL",
                            "before_hash": before_snap.state_hash if before_snap else None,
                            "after_hash": after_snap.state_hash if after_snap else None,
                        },
                    ),
                    StateTransition(
                        run_id=run.id,
                        from_state="CHANGE_SEEN",
                        to_state="OBSERVING",
                        actor=f"system:{source}",
                        policy_version=pol.version,
                        reason=f"Armed guardrail '{guardrail.name}' (grace={params['grace']}, mode={params['mode']})",
                        evidence_json={"variant": variant, "grace_s": params["grace_s"]},
                    ),
                ]
            )
            run_ids.append(run.id)

    db.commit()
    WEBHOOKS_RECEIVED.labels(outcome="accepted").inc()
    WEBHOOK_PROCESSING_LATENCY.observe(max(0.0, time.perf_counter() - t0))

    return WebhookIngestResponse(
        status="accepted",
        event_id=event.id,
        dedupe_key=dedupe_key,
        snapshot_completeness=before_snap.completeness if before_snap else None,
        snapshot_provenance=before_snap.provenance if before_snap else None,
        run_ids=run_ids,
    )


def create_external_event(db: Session, payload: ExternalEventCreate) -> ExternalEvent:
    """Record a deploy or external event on the unified timeline."""
    ext = ExternalEvent(
        ts=payload.ts or datetime.now(UTC),
        kind=payload.kind,
        service=payload.service,
        env=payload.env,
        ref=payload.ref,
        actor=payload.actor,
        details_json=payload.details,
    )
    db.add(ext)
    db.commit()
    db.refresh(ext)
    return ext


def reconcile_audit_logs(
    db: Session,
    flagsmith: FlagsmithClient,
    policy: FlagTracePolicy,
) -> int:
    """Poll Flagsmith Audit Log and backfill any missed flag change events."""
    logs = flagsmith.list_audit_logs(page_size=30)
    if not logs:
        return 0

    inserted = 0
    for entry in logs:
        rel_type = str(entry.get("related_object_type") or "")
        if rel_type not in ("FEATURE", "FEATURE_STATE", "FLAG", "ENVIRONMENT"):
            continue
        env_obj = entry.get("environment") or {}
        env_name = env_obj.get("name") if isinstance(env_obj, dict) else None
        if not env_name:
            continue

        log_text = str(entry.get("log") or "")
        # Extract flag name from standard Flagsmith audit log string when possible
        flag_name = None
        for g in policy.guardrails:
            for pattern in g.flags:
                clean = pattern.rstrip("*")
                if clean and clean in log_text:
                    flag_name = clean
                    break
        if not flag_name:
            continue

        created_dt = _parse_ts(entry.get("created_date")) or datetime.now(UTC)
        author_obj = entry.get("author") or {}
        actor = (
            author_obj.get("email") if isinstance(author_obj, dict) and author_obj.get("email") else "unknown"
        )
        audit_id = entry.get("id")
        dedupe_key = hashlib.sha256(
            f"audit:{audit_id}:{env_name}:{flag_name}:{entry.get('created_date')}".encode()
        ).hexdigest()

        exists = db.execute(select(FlagEvent).where(FlagEvent.dedupe_key == dedupe_key)).scalar_one_or_none()
        if exists:
            continue

        # Also skip if a webhook event arrived within +/- 10s for the same env+flag
        recent = db.execute(
            select(FlagEvent)
            .where(FlagEvent.env == env_name, FlagEvent.flag == flag_name)
            .order_by(desc(FlagEvent.received_at))
            .limit(1)
        ).scalar_one_or_none()
        if recent is not None:
            ref_ts = recent.source_ts or recent.received_at
            if ref_ts.tzinfo is None:
                ref_ts = ref_ts.replace(tzinfo=UTC)
            if abs((created_dt - ref_ts).total_seconds()) <= 15:
                continue

        ev = FlagEvent(
            source_ts=created_dt,
            received_at=datetime.now(UTC),
            env=env_name,
            flag=flag_name,
            actor=actor,
            action="AUDIT_RECONCILED",
            source="audit_reconcile",
            dedupe_key=dedupe_key,
            unknown_fields=["previous_state"] if actor != "unknown" else ["actor", "previous_state"],
            raw_payload=entry,
        )
        db.add(ev)
        db.flush()
        capture_event_snapshots(
            db=db,
            event=ev,
            new_state_raw=None,
            previous_state_raw=None,
            flagsmith=flagsmith,
            snapshot_max_age_s=policy.defaults.snapshot_max_age_s(),
        )
        inserted += 1

    if inserted:
        db.commit()
    return inserted
