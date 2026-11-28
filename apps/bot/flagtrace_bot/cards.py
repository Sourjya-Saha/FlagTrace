"""Slack Block Kit card builder for FlagTrace guardrail breach approvals."""

from __future__ import annotations

from typing import Any


def build_approval_blocks(
    run: dict[str, Any],
    ui_base_url: str = "http://localhost:3000",
    grafana_base_url: str = "http://localhost:3001",
) -> list[dict[str, Any]]:
    run_id = run["id"]
    incident_id = run.get("incident_id") or run_id
    guardrail = run.get("guardrail", "guardrail")
    flag = run.get("flag", "unknown")
    env = run.get("env", "production")
    actor = run.get("actor") or "unknown"
    change_summary = run.get("change_summary") or run.get("event_action") or "flag updated"
    evidence_summary = run.get("evidence_summary") or "Evidence pending"
    restore_preview = run.get("restore_preview") or "Restore preview unavailable"
    expires_at = run.get("approval_expires_at") or "15m"
    exact_restore = bool(run.get("exact_restore_allowed", False))
    has_conflict = bool(run.get("has_conflict", False))
    coverage = run.get("attribution_coverage")
    cov_text = f"{coverage * 100:.1f}%" if isinstance(coverage, (int, float)) else "unknown"

    before_snap = run.get("before_snapshot") or {}
    provenance = before_snap.get("provenance", "unknown")
    completeness = before_snap.get("completeness", "unknown")

    alts = run.get("alternatives_summary") or []
    alt_text = (
        ", ".join(f"{a.get('label', '?')} ({a.get('score', '?')})" for a in alts[:3])
        if alts
        else "none"
    )

    incident_url = f"{ui_base_url.rstrip('/')}/incidents/{incident_id}"
    grafana_url = run.get("grafana_url") or grafana_base_url

    action_buttons: list[dict[str, Any]] = []
    if exact_restore:
        action_buttons.append(
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "Approve revert"},
                "style": "primary",
                "action_id": "flagtrace_approve",
                "value": str(run_id),
            }
        )
    else:
        action_buttons.append(
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "Disable flag"},
                "style": "danger",
                "action_id": "flagtrace_disable",
                "value": str(run_id),
            }
        )

    action_buttons.extend(
        [
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "Dismiss"},
                "action_id": "flagtrace_dismiss",
                "value": str(run_id),
            },
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "Open incident"},
                "url": incident_url,
            },
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "Open in Grafana"},
                "url": grafana_url,
            },
        ]
    )

    conflict_line = (
        "\n:warning: *Conflict detected:* flag state changed after breach."
        if has_conflict
        else ""
    )

    triage = run.get("triage")
    triage_sections: list[dict[str, Any]] = []
    if isinstance(triage, dict):
        triage_sections.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*AI Triage Brief* (`{triage.get('model', 'gpt-4o-mini')}` · READ-ONLY)\n"
                        f"• *Code Path:* {triage.get('code_path', '—')}\n"
                        f"• *Fault Mechanism:* {triage.get('fault_mechanism', '—')}\n"
                        f"• *Blast Radius / Red Herrings:* {triage.get('blast_radius', '—')}\n"
                        f"• *Conflict & Safety:* {triage.get('conflict_status', '—')}"
                    ),
                },
            }
        )

    return [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"FlagTrace | Guardrail breach: {guardrail} | LIKELY CONTRIBUTOR",
            },
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Change:*\n`{flag}` ({env}) — {change_summary}"},
                {"type": "mrkdwn", "text": f"*Actor:*\n{actor}"},
                {
                    "type": "mrkdwn",
                    "text": f"*Snapshot:*\n{completeness} (provenance: `{provenance}`)",
                },
                {"type": "mrkdwn", "text": f"*Attribution coverage:*\n{cov_text}"},
            ],
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Evidence:* {evidence_summary}\n"
                    f"*Alternatives considered:* {alt_text}\n"
                    f"*Causality:* NOT ESTABLISHED (heuristic ranking only)\n"
                    f"*Restore preview:* {restore_preview}\n"
                    f"*Approval expires:* {expires_at}{conflict_line}"
                ),
            },
        },
        *triage_sections,
        {
            "type": "actions",
            "elements": action_buttons,
        },
    ]


def build_triage_blocks(
    incident_id: int,
    triage: dict[str, Any],
    ui_base_url: str = "http://localhost:3000",
) -> list[dict[str, Any]]:
    """Build a standalone Slack Block Kit 2 AM AI Triage Brief card (read-only)."""
    incident_url = f"{ui_base_url.rstrip('/')}/incidents/{incident_id}"
    model = triage.get("model", "gpt-4o-mini")
    source_mode = triage.get("source_mode", "openai+flagsmith-api")
    return [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"FlagTrace AI Triage Brief | Incident #{incident_id}",
            },
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": (
                        f"*READ-ONLY AGENT (0 Flagsmith write permissions)* · "
                        f"`{model}` via `{source_mode}`"
                    ),
                }
            ],
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"• *Code Path:* {triage.get('code_path', '—')}\n"
                    f"• *Fault Mechanism:* {triage.get('fault_mechanism', '—')}\n"
                    f"• *Blast Radius & Red Herrings:* {triage.get('blast_radius', '—')}\n"
                    f"• *Conflict & Safety:* {triage.get('conflict_status', '—')}\n"
                    f"• *Suggested Human Action:* {triage.get('recommendation', '—')}"
                ),
            },
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Review & Approve in UI"},
                    "url": incident_url,
                }
            ],
        },
    ]


def build_outcome_blocks(
    run_id: int,
    outcome: str,
    approver: str,
    detail: str = "",
) -> list[dict[str, Any]]:
    return [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*FlagTrace Run #{run_id} — {outcome}*\nBy `{approver}`\n{detail}".strip(),
            },
        }
    ]
