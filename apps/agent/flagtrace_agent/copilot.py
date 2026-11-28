"""Track 02 Natural-Language Flagsmith Copilot (Read-Only Analysis + Human-Gated Proposals)."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from flagtrace_agent.config import AgentConfig
from flagtrace_agent.flagsmith_reader import FlagsmithReadOnlyClient
from flagtrace_agent.triager import _parse_json_object

logger = logging.getLogger("flagtrace.agent.copilot")

_COPILOT_SYSTEM_PROMPT = """You are FlagTrace's Flagsmith Copilot (Track 02).
You analyze the live read-only Flagsmith environment state and visitor flag
evaluations to help developers.
CRITICAL BOUNDARY: You NEVER execute Flagsmith mutations directly.
For read-only questions ("which flags does user X see", "explain active flags"),
set `kind: "answer"`, `requires_approval: false`, `action_type: "none"`.
For ANY change request (enable/disable flag, set traffic split %,
start guarded canary rollout/experiment, promote winning version, revert to v1),
set `kind: "proposal"`, `requires_approval: true`, and choose one of:
- `action_type: "toggle_flag"`, `params: {"enabled": true|false}`
- `action_type: "set_split"`, `params: {"v2_percent": 0..100}`
- `action_type: "start_rollout"`, `params`:
  `{"variation": "v2", "stages": [5, 20, 50], "hold_s": 60, "gate": "checkout-health"}`

Return ONLY valid JSON with exact keys:
{
  "kind": "answer" | "proposal",
  "summary": "short 1-line title",
  "answer_markdown": "clear 1-4 line response referencing actual Flagsmith flags/states",
  "requires_approval": true | false,
  "action_type": "none" | "toggle_flag" | "set_split" | "start_rollout",
  "flag": "new_checkout" | "promo_banner" | null,
  "params": {}
}"""


def _deterministic_copilot(
    prompt: str,
    env_name: str,
    fs_ctx: dict[str, Any],
    identity_id: str | None,
    identity_flags: list[dict[str, Any]],
) -> dict[str, Any]:
    text = prompt.strip()
    lower = text.lower()

    if any(k in lower for k in ("which flag", "what flag", "sees", "explain", "active", "status")):
        ident = identity_id or "guest-demo-1"
        lines = [f"**Live Flagsmith evaluation (`{env_name}`, visitor `{ident}`):**"]
        if identity_flags:
            for item in identity_flags:
                flag_name = item.get("flag")
                enabled = item.get("enabled")
                val = item.get("value")
                lines.append(f"- `{flag_name}`: enabled=`{enabled}`, value=`{val}`")
        elif fs_ctx.get("environment_states"):
            for st in fs_ctx["environment_states"]:
                mv_desc = ", ".join(
                    f"opt={m.get('percentage_allocation')}%"
                    for m in (st.get("mv") or [])
                )
                extra = f" [{mv_desc}]" if mv_desc else f" value=`{st.get('value')}`"
                lines.append(f"- `{st.get('flag')}`: enabled=`{st.get('enabled')}`{extra}")
        else:
            lines.append("- Flagsmith environment states read-only check returned empty.")
        return {
            "kind": "answer",
            "model": "deterministic-fallback",
            "summary": f"Flagsmith state & user visibility for {ident}",
            "answer_markdown": "\n".join(lines),
            "requires_approval": False,
            "action_type": "none",
            "env": env_name,
            "flag": None,
            "params": {},
        }

    flag = "promo_banner" if "promo" in lower else "new_checkout"
    if any(k in lower for k in ("rollout", "canary", "stage", "experiment")):
        stages = [int(n) for n in re.findall(r"(\d+)\s*%", text)] or [5, 20, 50]
        return {
            "kind": "proposal",
            "model": "deterministic-fallback",
            "summary": f"Start guarded rollout on `{flag}` ({stages}%)",
            "answer_markdown": (
                f"Prepared Flagsmith Guarded Rollout for `{flag}` (`{env_name}`): "
                f"variation `v2`, stages `{stages}`, gate `checkout-health`. "
                "Human approval required to start."
            ),
            "requires_approval": True,
            "action_type": "start_rollout",
            "env": env_name,
            "flag": flag,
            "params": {"variation": "v2", "stages": stages, "hold_s": 60, "gate": "checkout-health"},
        }

    if any(k in lower for k in ("enable", "turn on", "activate")):
        return {
            "kind": "proposal",
            "model": "deterministic-fallback",
            "summary": f"Enable `{flag}` in Flagsmith ({env_name})",
            "answer_markdown": (
                f"Prepared Flagsmith change: set `{flag}` `enabled=true` in `{env_name}`. "
                "Waiting for your approval."
            ),
            "requires_approval": True,
            "action_type": "toggle_flag",
            "env": env_name,
            "flag": flag,
            "params": {"enabled": True},
        }

    if any(k in lower for k in ("disable", "turn off", "rollback", "revert", "v1")):
        if flag == "new_checkout":
            return {
                "kind": "proposal",
                "model": "deterministic-fallback",
                "summary": "Restore `new_checkout` to v1=100% / v2=0%",
                "answer_markdown": (
                    f"Prepared Flagsmith rollback on `{flag}` ({env_name}): v1=100%, v2=0%. "
                    "Waiting for human approval."
                ),
                "requires_approval": True,
                "action_type": "set_split",
                "env": env_name,
                "flag": "new_checkout",
                "params": {"v2_percent": 0},
            }
        return {
            "kind": "proposal",
            "model": "deterministic-fallback",
            "summary": f"Disable `{flag}` in Flagsmith ({env_name})",
            "answer_markdown": (
                f"Prepared Flagsmith change: set `{flag}` `enabled=false` in `{env_name}`. "
                "Waiting for human approval."
            ),
            "requires_approval": True,
            "action_type": "toggle_flag",
            "env": env_name,
            "flag": flag,
            "params": {"enabled": False},
        }

    pct_match = re.search(r"(\d+)\s*%", text)
    v2_pct = min(100, max(0, int(pct_match.group(1)))) if pct_match else 20
    return {
        "kind": "proposal",
        "model": "deterministic-fallback",
        "summary": f"Set `new_checkout` split to v1={100 - v2_pct}%, v2={v2_pct}%",
        "answer_markdown": (
            f"Prepared Flagsmith variation split on `new_checkout` ({env_name}): "
            f"`v1={100 - v2_pct}%`, `v2={v2_pct}%`. Waiting for human approval."
        ),
        "requires_approval": True,
        "action_type": "set_split",
        "env": env_name,
        "flag": "new_checkout",
        "params": {"v2_percent": v2_pct},
    }


async def handle_copilot_prompt(
    prompt: str,
    env_name: str,
    cfg: AgentConfig,
    fs_client: FlagsmithReadOnlyClient | None = None,
    llm_transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Answer Flagsmith visibility questions or draft human-gated Flagsmith rollout plans."""
    fs = fs_client or FlagsmithReadOnlyClient(
        cfg.flagsmith_url,
        cfg.flagsmith_token,
        cfg.flagsmith_project_id,
        server_key=cfg.flagsmith_server_key,
    )
    fs_ctx = await fs.get_compact_context("new_checkout", env_name)

    id_match = re.search(r"([a-zA-Z0-9_-]*\d+[a-zA-Z0-9_-]*)", prompt)
    ident = id_match.group(1) if id_match else None
    ident_flags = await fs.evaluate_identity_flags(ident) if ident else []

    fallback = _deterministic_copilot(prompt, env_name, fs_ctx, ident, ident_flags)
    if not cfg.openai_api_key:
        return fallback

    provider = "nvidia-nim" if "nvidia.com" in cfg.openai_base_url else "openai"
    user_payload = {
        "prompt": prompt,
        "env": env_name,
        "flagsmith_readonly_context": fs_ctx,
        "identity_evaluated": {"identifier": ident, "flags": ident_flags},
    }
    req_body: dict[str, Any] = {
        "model": cfg.openai_model,
        "temperature": 0.1,
        "max_tokens": 1024,
        "messages": [
            {"role": "system", "content": _COPILOT_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(user_payload)},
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
            timeout=35.0,
            transport=llm_transport,
        ) as http:
            resp = await http.post("/chat/completions", json=req_body)
            resp.raise_for_status()
            parsed = _parse_json_object(resp.json()["choices"][0]["message"]["content"])
            action_type = str(parsed.get("action_type") or fallback["action_type"])
            if action_type not in ("none", "toggle_flag", "set_split", "start_rollout"):
                action_type = fallback["action_type"]
            kind = "proposal" if action_type != "none" else "answer"
            return {
                "kind": kind,
                "model": cfg.openai_model,
                "summary": str(parsed.get("summary") or fallback["summary"]),
                "answer_markdown": str(parsed.get("answer_markdown") or fallback["answer_markdown"]),
                "requires_approval": kind == "proposal",
                "action_type": action_type,
                "env": env_name,
                "flag": parsed.get("flag") or fallback.get("flag"),
                "params": dict(parsed.get("params") or fallback.get("params") or {}),
            }
    except Exception as exc:  # noqa: BLE001
        logger.warning("Copilot LLM call failed, using fallback: %s", exc)
        return fallback
