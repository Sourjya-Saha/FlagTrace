"""Provenance-aware snapshot capture and hash-chain integrity verification."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from flagtrace_api.models import FlagEvent, Snapshot
from flagtrace_api.snapshots.canonical import canonicalize_feature_state, hash_canonical_state
from flagtrace_api.snapshots.flagsmith_client import FlagsmithClient, FlagsmithError


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def capture_event_snapshots(
    db: Session,
    event: FlagEvent,
    new_state_raw: dict[str, Any] | None,
    previous_state_raw: dict[str, Any] | None,
    flagsmith: FlagsmithClient | None = None,
    snapshot_max_age_s: int = 300,
) -> tuple[Snapshot | None, Snapshot | None]:
    """Store provenance-tagged before and after snapshots for a flag change event.

    Hash-chain rule (Section 7.1):
    The before-hash of each event must equal the after-hash of the previous event
    for the same environment and flag. A mismatch marks the before-snapshot PARTIAL
    and disables exact restore.
    """
    now = datetime.now(UTC)

    # 1. Determine previous event's after-snapshot (or latest rolling snapshot)
    prev_after_snap = db.execute(
        select(Snapshot)
        .where(
            Snapshot.env == event.env,
            Snapshot.flag == event.flag,
            Snapshot.phase.in_(["after", "rolling", "verify"]),
            Snapshot.event_id != event.id,
        )
        .order_by(desc(Snapshot.created_at), desc(Snapshot.id))
        .limit(1)
    ).scalar_one_or_none()

    # 2. Build BEFORE snapshot with provenance + completeness
    before_snap: Snapshot | None = None
    if previous_state_raw is not None:
        canon_before = canonicalize_feature_state(previous_state_raw)
        before_hash = hash_canonical_state(canon_before)
        completeness = "COMPLETE"
        chain_note: str | None = None

        # Hash-chain verification against prior after-snapshot if one exists
        if prev_after_snap is not None and prev_after_snap.state_hash != before_hash:
            # When webhook_previous lacks unrelated segment_overrides that were enriched via Admin API
            base_match = (
                not canon_before.get("segment_overrides")
                and bool(prev_after_snap.state_json.get("segment_overrides"))
                and {
                    "enabled": canon_before.get("enabled"),
                    "value": canon_before.get("value"),
                    "variants": canon_before.get("variants"),
                }
                == {
                    "enabled": prev_after_snap.state_json.get("enabled"),
                    "value": prev_after_snap.state_json.get("value"),
                    "variants": prev_after_snap.state_json.get("variants"),
                }
            )
            if not base_match:
                completeness = "PARTIAL"
                chain_note = (
                    f"Hash chain gap: prior snapshot {prev_after_snap.state_hash[:12]} "
                    f"!= webhook previous {before_hash[:12]}"
                )

        before_snap = Snapshot(
            event_id=event.id,
            env=event.env,
            flag=event.flag,
            phase="before",
            state_json=canon_before,
            state_hash=before_hash,
            provenance="webhook_previous",
            completeness=completeness,
            age_s=0.0,
            chain_note=chain_note,
        )
    elif prev_after_snap is not None:
        age_s = max(0.0, (now - _ensure_utc(prev_after_snap.created_at)).total_seconds())
        completeness = "COMPLETE" if age_s <= snapshot_max_age_s else "PARTIAL"
        chain_note = (
            None
            if completeness == "COMPLETE"
            else f"Rolling/prior snapshot age {age_s:.0f}s exceeded max {snapshot_max_age_s}s"
        )
        before_snap = Snapshot(
            event_id=event.id,
            env=event.env,
            flag=event.flag,
            phase="before",
            state_json=prev_after_snap.state_json,
            state_hash=prev_after_snap.state_hash,
            provenance="rolling_snapshot",
            completeness=completeness,
            age_s=age_s,
            chain_note=chain_note,
        )
    else:
        # No trustworthy before-state -> explicit unknown / PARTIAL (never guess!)
        unknown_state = {"canonical_version": 1, "unknown": True}
        before_snap = Snapshot(
            event_id=event.id,
            env=event.env,
            flag=event.flag,
            phase="before",
            state_json=unknown_state,
            state_hash=hash_canonical_state(unknown_state),
            provenance="unknown",
            completeness="PARTIAL",
            age_s=None,
            chain_note="No webhook previous_state or prior rolling snapshot available",
        )

    db.add(before_snap)

    # 3. Build AFTER snapshot (prefer webhook new_state, enriched/confirmed by Admin API if available)
    after_canon: dict[str, Any] | None = None
    after_provenance = "webhook_new"
    after_completeness = "COMPLETE"
    after_note: str | None = None

    if new_state_raw is not None:
        after_canon = canonicalize_feature_state(new_state_raw)
    elif flagsmith is not None:
        try:
            live, overrides = flagsmith.get_feature_state(event.env, event.flag, event.project_id)
            after_canon = canonicalize_feature_state(live, overrides)
            after_provenance = "admin_api"
        except FlagsmithError as exc:
            after_note = f"Admin API read failed: {exc}"

    after_snap: Snapshot | None = None
    if after_canon is not None:
        # Optionally enrich with full segment overrides from Admin API if configured
        if flagsmith is not None and flagsmith.settings.flagsmith_admin_token and new_state_raw is not None:
            try:
                live, overrides = flagsmith.get_feature_state(event.env, event.flag, event.project_id)
                after_canon = canonicalize_feature_state(live, overrides)
                after_provenance = "admin_api_verified"
            except FlagsmithError:
                pass  # Webhook state still valid

        after_snap = Snapshot(
            event_id=event.id,
            env=event.env,
            flag=event.flag,
            phase="after",
            state_json=after_canon,
            state_hash=hash_canonical_state(after_canon),
            provenance=after_provenance,
            completeness=after_completeness,
            age_s=0.0,
            chain_note=after_note,
        )
        db.add(after_snap)

    db.flush()
    return before_snap, after_snap


def capture_rolling_snapshot(
    db: Session,
    env: str,
    flag: str,
    flagsmith: FlagsmithClient,
) -> Snapshot | None:
    """Periodically fetch live state from Flagsmith to seed the hash chain."""
    try:
        live, overrides = flagsmith.get_feature_state(env, flag)
    except FlagsmithError:
        return None
    canon = canonicalize_feature_state(live, overrides)
    snap = Snapshot(
        event_id=None,
        env=env,
        flag=flag,
        phase="rolling",
        state_json=canon,
        state_hash=hash_canonical_state(canon),
        provenance="rolling_snapshot",
        completeness="COMPLETE",
        age_s=0.0,
    )
    db.add(snap)
    db.flush()
    return snap


def get_event_snapshots(db: Session, event_id: int) -> tuple[Snapshot | None, Snapshot | None]:
    """Return (before_snapshot, after_snapshot) for an event."""
    snaps = (
        db.execute(select(Snapshot).where(Snapshot.event_id == event_id).order_by(Snapshot.id.asc()))
        .scalars()
        .all()
    )
    before = next((s for s in snaps if s.phase == "before"), None)
    after = next((s for s in snaps if s.phase == "after"), None)
    return before, after
