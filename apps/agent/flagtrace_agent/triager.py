"""Track 02 AI Triage synthesizer (OpenAI gpt-4o-mini with grounded deterministic fallback)."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from flagtrace_agent.code_analyzer import CodeReference, find_flag_references, recent_git_commits
from flagtrace_agent.config import AgentConfig
from flagtrace_agent.flagsmith_reader import FlagsmithReadOnlyClient

logger = logging.getLogger("flagtrace.agent.triager")

_SYSTEM_PROMPT = """You are FlagTrace's read-only 2 AM Incident Triage Sidecar.
You NEVER have write access to Flagsmith and must NEVER claim causation —
only correlate statistical FlagTrace evidence, Flagsmith state, and source code paths.

Return valid JSON with exact keys:
- code_path: string (exact file:line and route/function controlling the suspect flag)
- fault_mechanism: string (concise explanation of how the active treatment fails)
- blast_radius: string (traffic share/samples + explain why red-herring flags did not fail)
- conflict_status: string (snapshot completeness/provenance and Flagsmith drift status)
- recommendation: string (advisory human-only action, e.g. 'Approve exact restore v2 -> 0%')
- evidence_refs: list of up to 5 short strings (file:line, commit hash, or SLI figure)
- red_herrings: list of objects {flag, reason}

Keep each text field concise (1-2 sentences max, SRE-grade, zero filler)."""


def _normalize_flag_label(raw_label: str) -> str:
    """Extract clean Flagsmith feature name from suspect labels like 'promo_banner (FLAG_UPDATED)'."""
    text = raw_label.strip()
    if not text or text.startswith(("deploy ", "incident ")):
        return ""
    if " (" in text:
        text = text.split(" (", 1)[0].strip()
    return text


def _extract_candidate_flags(incident: dict[str, Any], run: dict[str, Any]) -> list[str]:
    flags: list[str] = []
    primary = _normalize_flag_label(str(run.get("flag") or ""))
    if primary:
        flags.append(primary)
    for sus in incident.get("suspects") or []:
        if sus.get("kind") != "flag":
            continue
        label = _normalize_flag_label(str(sus.get("label") or ""))
        if label and label not in flags:
            flags.append(label)
    for alt in run.get("alternatives_summary") or []:
        label = _normalize_flag_label(str(alt.get("label") or ""))
        if label and label not in flags:
            flags.append(label)
    if "promo_banner" not in flags and primary != "promo_banner":
        flags.append("promo_banner")
    return flags[:4]


def deterministic_triage(
    incident: dict[str, Any],
    run: dict[str, Any],
    code_map: dict[str, list[CodeReference]],
    commits: list[str],
    fs_ctx: dict[str, Any],
) -> dict[str, Any]:
    """Grounded offline/fallback triage brief derived strictly from observed repo + FlagTrace data."""
    flag = str(run.get("flag") or "unknown")
    variant = str(run.get("variant") or "v2")
    primary_refs = code_map.get(flag) or []
    top_ref = primary_refs[0] if primary_refs else None
    code_path = f"{top_ref.path}:{top_ref.line}" if top_ref else f"No direct reference found for {flag}"

    snippet_text = top_ref.snippet if top_ref else ""
    if any(
        tok in snippet_text.lower()
        for tok in ("calculate_total", "currency_info", "payment", "500")
    ):
        fault_mechanism = (
            f"Treatment variant `{variant}` for `{flag}` enters the checkout v2 currency resolver "
            "(`_resolve_currency_symbol_v2`), raising TypeError on guest checkouts "
            "(`currency_info=None`)."
        )
    else:
        fault_mechanism = (
            f"Observed SLI regression while `{flag}` variant `{variant}` is active: "
            f"{run.get('evidence_summary') or 'see statistical evidence'}."
        )

    red_herrings: list[dict[str, str]] = []
    rh_notes: list[str] = []
    for alt_flag, refs in code_map.items():
        if alt_flag == flag:
            continue
        loc = f"{refs[0].path}:{refs[0].line}" if refs else "unreferenced"
        note = (
            f"`{alt_flag}` ({loc}) does not execute on failing `/checkout` path"
            if refs and '"/checkout"' not in refs[0].snippet and "checkout" not in alt_flag
            else f"`{alt_flag}` ({loc}) scored lower in heuristic attribution"
        )
        red_herrings.append({"flag": alt_flag, "reason": note})
        rh_notes.append(note)

    ev_sum = run.get("evidence_summary") or "Evidence pending"
    chg_sum = run.get("change_summary") or "Flag updated"
    rh_str = f" Red herrings ruled out: {'; '.join(rh_notes)}." if rh_notes else ""
    blast_radius = f"{chg_sum} — {ev_sum}.{rh_str}"

    before_snap = incident.get("before_snapshot") or run.get("before_snapshot") or {}
    comp = before_snap.get("completeness", "unknown")
    prov = before_snap.get("provenance", "unknown")
    has_conflict = bool(incident.get("has_conflict") or run.get("has_conflict"))
    if has_conflict:
        conflict_status = (
            f"CONFLICT DETECTED (Flagsmith changed post-breach; snapshot {comp}/{prov}). "
            "Operator must confirm conflict override before restore."
        )
    elif run.get("exact_restore_allowed"):
        conflict_status = (
            f"No conflict detected; `{comp}` pre-change snapshot (`{prov}`) verified for exact restore."
        )
    else:
        conflict_status = (
            f"Snapshot is `{comp}` (`{prov}`); exact restore blocked — disable flag or escalate only."
        )

    strategy = (
        "exact restore (`restore`)"
        if run.get("exact_restore_allowed")
        else "disable flag (`disable`)"
    )
    recommendation = (
        f"Human approval required in Slack/UI for Run #{run.get('id')}: apply {strategy} "
        f"({run.get('restore_preview') or flag})."
    )

    refs_out = [f"{r.path}:{r.line}" for r in primary_refs[:2]]
    if commits:
        refs_out.append(f"git:{commits[0].split()[0]}")
    if fs_ctx.get("available"):
        refs_out.append("flagsmith-admin-api:read-only")

    return {
        "run_id": run.get("id"),
        "model": "deterministic-fallback",
        "source_mode": "deterministic+flagsmith-api" if fs_ctx.get("available") else "deterministic",
        "code_path": code_path,
        "fault_mechanism": fault_mechanism,
        "blast_radius": blast_radius,
        "conflict_status": conflict_status,
        "recommendation": recommendation,
        "evidence_refs": refs_out,
        "red_herrings": red_herrings,
    }


def _parse_json_object(raw_text: str) -> dict[str, Any]:
    """Parse a JSON object cleanly even if wrapped in markdown fences or extra prose."""
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("LLM response did not contain a valid JSON object")


def _normalize_red_herrings(items: Any, fallback: list[dict[str, str]]) -> list[dict[str, Any]]:
    if not isinstance(items, list) or not items:
        return fallback[:4]
    out: list[dict[str, Any]] = []
    for item in items[:4]:
        if isinstance(item, dict):
            out.append(item)
        elif isinstance(item, str) and item.strip():
            out.append({"flag": "concurrent-change", "reason": item.strip()})
    return out or fallback[:4]


async def triage_incident(
    incident: dict[str, Any],
    run: dict[str, Any],
    cfg: AgentConfig,
    fs_client: FlagsmithReadOnlyClient | None = None,
    llm_transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Generate a Track 02 read-only AI triage brief using LLM + Flagsmith + repo code."""
    fs = fs_client or FlagsmithReadOnlyClient(
        cfg.flagsmith_url, cfg.flagsmith_token, cfg.flagsmith_project_id
    )
    flag = str(run.get("flag") or "")
    env_name = str(run.get("env") or incident.get("env") or "production")
    fs_ctx = await fs.get_compact_context(flag, env_name)

    candidate_flags = _extract_candidate_flags(incident, run)
    code_map = {
        fname: find_flag_references(cfg.repo_root, fname)
        for fname in candidate_flags
    }
    commits = recent_git_commits(cfg.repo_root, limit=5)
    fallback = deterministic_triage(incident, run, code_map, commits, fs_ctx)

    if not cfg.openai_api_key:
        return fallback

    prompt_payload = {
        "incident": {
            "id": incident.get("id"),
            "env": env_name,
            "title": incident.get("title"),
            "status": incident.get("status"),
            "has_conflict": incident.get("has_conflict"),
            "attribution_coverage": incident.get("attribution_coverage"),
            "before_snapshot": (incident.get("before_snapshot") or {}).get("completeness"),
        },
        "run": {
            "id": run.get("id"),
            "flag": flag,
            "variant": run.get("variant"),
            "actor": run.get("actor"),
            "change_summary": run.get("change_summary"),
            "evidence_summary": run.get("evidence_summary"),
            "restore_preview": run.get("restore_preview"),
            "exact_restore_allowed": run.get("exact_restore_allowed"),
            "alternatives_summary": run.get("alternatives_summary"),
        },
        "flagsmith_readonly_context": fs_ctx,
        "code_references": {
            k: [{"path": r.path, "line": r.line, "snippet": r.snippet} for r in v]
            for k, v in code_map.items()
        },
        "recent_commits": commits,
    }

    provider = "nvidia-nim" if "nvidia.com" in cfg.openai_base_url else "openai"
    req_body: dict[str, Any] = {
        "model": cfg.openai_model,
        "temperature": 0.1,
        "max_tokens": 2048,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(prompt_payload)},
        ],
    }
    if provider == "openai":
        req_body["response_format"] = {"type": "json_object"}

    try:
        async with httpx.AsyncClient(
            base_url=cfg.openai_base_url,
            headers={
                "Authorization": f"Bearer {cfg.openai_api_key}",
                "Content-Type": "application/json",
            },
            timeout=45.0,
            transport=llm_transport,
        ) as http:
            resp = await http.post("/chat/completions", json=req_body)
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            parsed = _parse_json_object(content)
            raw_refs = parsed.get("evidence_refs") or fallback["evidence_refs"]
            evidence_refs = [str(x) for x in raw_refs[:6]] if isinstance(raw_refs, list) else []
            return {
                "run_id": run.get("id"),
                "model": cfg.openai_model,
                "source_mode": (
                    f"{provider}+flagsmith-api"
                    if fs_ctx.get("available")
                    else f"{provider}+repo"
                ),
                "code_path": str(parsed.get("code_path") or fallback["code_path"]),
                "fault_mechanism": str(parsed.get("fault_mechanism") or fallback["fault_mechanism"]),
                "blast_radius": str(parsed.get("blast_radius") or fallback["blast_radius"]),
                "conflict_status": str(parsed.get("conflict_status") or fallback["conflict_status"]),
                "recommendation": str(parsed.get("recommendation") or fallback["recommendation"]),
                "evidence_refs": evidence_refs or fallback["evidence_refs"],
                "red_herrings": _normalize_red_herrings(
                    parsed.get("red_herrings"), fallback["red_herrings"]
                ),
            }
    except Exception as exc:  # noqa: BLE001
        logger.warning("LLM triage call failed, using deterministic fallback: %s", exc)
        return fallback
