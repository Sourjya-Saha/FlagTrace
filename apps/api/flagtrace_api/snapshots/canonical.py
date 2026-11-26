"""Canonical flag configuration normalization and SHA-256 hashing."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def _extract_value(raw_state: dict[str, Any]) -> Any:
    """Extract scalar feature_state_value across Flagsmith webhook & Admin API shapes."""
    if "feature_state_value" in raw_state:
        val = raw_state["feature_state_value"]
        if isinstance(val, dict):
            # Admin API nested FeatureStateValueSerializer
            vtype = val.get("type")
            if vtype == "int":
                return val.get("integer_value")
            if vtype == "bool":
                return val.get("boolean_value")
            return val.get("string_value")
        return val
    return raw_state.get("value")


def _extract_mv_variants(raw_state: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize multivariate allocations sorted deterministically by variant value."""
    raw_mvs = raw_state.get("multivariate_feature_state_values") or raw_state.get("variants") or []
    normalized: list[dict[str, Any]] = []
    for item in raw_mvs:
        if not isinstance(item, dict):
            continue
        opt = item.get("multivariate_feature_option")
        if isinstance(opt, dict):
            val = opt.get("value") or opt.get("string_value")
            opt_id = opt.get("id")
        else:
            val = item.get("value")
            opt_id = item.get("multivariate_feature_option") if isinstance(opt, int) else None
        pct = int(item.get("percentage_allocation", 0))
        entry: dict[str, Any] = {
            "value": str(val) if val is not None else "",
            "percentage_allocation": pct,
        }
        if opt_id is not None:
            entry["option_id"] = int(opt_id)
        normalized.append(entry)
    normalized.sort(key=lambda x: (x["value"], x["percentage_allocation"]))
    return normalized


def canonicalize_feature_state(
    raw_state: dict[str, Any],
    segment_overrides: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Produce a deterministic canonical dict for hashing and exact restore.

    Works identically for:
    - Flagsmith webhook `new_state` / `previous_state`
    - Flagsmith Admin API `FeatureState` objects
    - Already-canonicalized dicts stored in FlagTrace `snapshots.state_json`
    """
    if "canonical_version" in raw_state and segment_overrides is None:
        return raw_state

    enabled = bool(raw_state.get("enabled", False))
    value = _extract_value(raw_state)
    variants = _extract_mv_variants(raw_state)

    overrides_list: list[dict[str, Any]] = []
    if segment_overrides:
        for ov in segment_overrides:
            raw_seg = ov.get("feature_segment")
            seg = raw_seg if isinstance(raw_seg, dict) else {}
            seg_info = seg.get("segment") if isinstance(seg.get("segment"), dict) else {}
            seg_id = (
                seg_info.get("id")
                or (seg.get("segment") if isinstance(seg.get("segment"), int) else None)
                or ov.get("segment_id")
                or (raw_seg if isinstance(raw_seg, int) else None)
            )
            seg_name = (
                seg_info.get("name") or seg.get("segment_name") or ov.get("segment_name") or str(seg_id or "")
            )
            overrides_list.append(
                {
                    "segment_id": seg_id,
                    "segment_name": seg_name,
                    "priority": seg.get("priority", ov.get("priority", 0)),
                    "enabled": bool(ov.get("enabled", False)),
                    "value": _extract_value(ov),
                    "variants": _extract_mv_variants(ov),
                }
            )
    elif isinstance(raw_state.get("feature_segment"), dict):
        seg = raw_state["feature_segment"]
        seg_info = seg.get("segment") if isinstance(seg.get("segment"), dict) else {}
        overrides_list.append(
            {
                "segment_id": seg_info.get("id") or seg.get("segment"),
                "segment_name": seg_info.get("name") or "",
                "priority": seg.get("priority", 0),
                "enabled": enabled,
                "value": value,
                "variants": variants,
            }
        )
    elif isinstance(raw_state.get("segment_overrides"), list):
        overrides_list = list(raw_state["segment_overrides"])

    overrides_list.sort(key=lambda o: (int(o.get("priority") or 0), str(o.get("segment_name") or "")))

    # Strip internal option_id from the semantic hash payload so webhook vs Admin API match cleanly
    hash_variants = [
        {"value": v["value"], "percentage_allocation": v["percentage_allocation"]} for v in variants
    ]
    hash_overrides = [
        {
            "segment_name": o.get("segment_name", ""),
            "priority": o.get("priority", 0),
            "enabled": o.get("enabled", False),
            "value": o.get("value"),
            "variants": [
                {"value": v["value"], "percentage_allocation": v["percentage_allocation"]}
                for v in o.get("variants", [])
            ],
        }
        for o in overrides_list
    ]

    return {
        "canonical_version": 1,
        "enabled": enabled,
        "value": value,
        "variants": hash_variants,
        "segment_overrides": hash_overrides,
        "_admin_refs": {
            "feature_state_id": raw_state.get("id"),
            "feature_id": (
                raw_state["feature"].get("id")
                if isinstance(raw_state.get("feature"), dict)
                else raw_state.get("feature")
            ),
            "environment_id": (
                raw_state["environment"].get("id")
                if isinstance(raw_state.get("environment"), dict)
                else raw_state.get("environment")
            ),
            "mv_values_raw": raw_state.get("multivariate_feature_state_values", []),
        },
    }


def hash_canonical_state(canonical_state: dict[str, Any]) -> str:
    """Compute SHA-256 hex digest over the semantic configuration (excluding _admin_refs)."""
    semantic = {k: v for k, v in canonical_state.items() if k != "_admin_refs"}
    encoded = json.dumps(semantic, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
