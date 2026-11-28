"""Track 02 Flagsmith Copilot endpoints (Prompt -> Plan / Explain User Flags -> Human Execute)."""

from __future__ import annotations

import logging
import re

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from flagtrace_api.approvals.service import check_approver_authorized
from flagtrace_api.config import Settings, get_settings
from flagtrace_api.db import get_db
from flagtrace_api.policy.schema import load_policy
from flagtrace_api.rollouts.service import RolloutError, start_rollout
from flagtrace_api.routers.deps import require_api_key, rollout_to_out
from flagtrace_api.schemas import (
    CopilotExecuteOut,
    CopilotExecuteRequest,
    CopilotPromptOut,
    CopilotPromptRequest,
    RolloutStartRequest,
)
from flagtrace_api.snapshots.canonical import canonicalize_feature_state
from flagtrace_api.snapshots.flagsmith_client import FlagsmithClient, FlagsmithError

logger = logging.getLogger("flagtrace.copilot")
router = APIRouter(tags=["agent"])


def _offline_fallback_plan(prompt: str, env_name: str, settings: Settings) -> CopilotPromptOut:
    """Policy/Flagsmith deterministic fallback if the agent HTTP sidecar is unreachable."""
    text = prompt.strip()
    lower = text.lower()
    if any(k in lower for k in ("which flag", "what flag", "sees", "explain", "active")):
        ident_match = re.search(r"([a-zA-Z0-9_-]*\d+[a-zA-Z0-9_-]*)", text)
        ident = ident_match.group(1) if ident_match else "guest-demo-1"
        summary_lines = [f"Evaluated Flagsmith environment `{env_name}` for visitor `{ident}`:"]
        if settings.flagsmith_admin_token:
            try:
                fs = FlagsmithClient(settings)
                for feat in fs.list_features()[:10]:
                    fname = str(feat.get("name") or "")
                    if not fname:
                        continue
                    live, _ = fs.get_feature_state(env_name, fname)
                    canon = canonicalize_feature_state(live, [])
                    variants = ", ".join(
                        f"{v['value']}={v['percentage_allocation']}%"
                        for v in canon.get("variants", [])
                    )
                    detail = f"variants [{variants}]" if variants else f"value={canon.get('value')}"
                    summary_lines.append(
                        f"- `{fname}`: enabled={canon.get('enabled')} ({detail})"
                    )
            except FlagsmithError as exc:
                summary_lines.append(f"- Flagsmith lookup unavailable: {exc}")
        return CopilotPromptOut(
            kind="answer",
            model="api-fallback",
            summary=f"Flag evaluation summary for {ident} in {env_name}",
            answer_markdown="\n".join(summary_lines),
            requires_approval=False,
            action_type="none",
            env=env_name,
        )

    flag = "promo_banner" if "promo" in lower else "new_checkout"
    if "rollout" in lower or "canary" in lower or "stage" in lower or "experiment" in lower:
        return CopilotPromptOut(
            kind="proposal",
            model="api-fallback",
            summary=f"Start guarded canary rollout for `{flag}` v2 (5% -> 20% -> 50%)",
            answer_markdown=(
                f"Proposed Flagsmith Guarded Rollout on `{flag}` ({env_name}): stages `[5, 20, 50]` "
                "under guardrail `checkout-health`. Human approval required to begin."
            ),
            requires_approval=True,
            action_type="start_rollout",
            env=env_name,
            flag=flag,
            params={"variation": "v2", "stages": [5, 20, 50], "hold_s": 60, "gate": "checkout-health"},
        )

    if any(k in lower for k in ("enable", "turn on", "activate")):
        return CopilotPromptOut(
            kind="proposal",
            model="api-fallback",
            summary=f"Enable `{flag}` in Flagsmith `{env_name}`",
            answer_markdown=f"Ready to set `{flag}` enabled=true in `{env_name}` once approved.",
            requires_approval=True,
            action_type="toggle_flag",
            env=env_name,
            flag=flag,
            params={"enabled": True},
        )

    if any(k in lower for k in ("disable", "turn off", "rollback", "revert", "v1")):
        if flag == "new_checkout":
            return CopilotPromptOut(
                kind="proposal",
                model="api-fallback",
                summary="Restore `new_checkout` to v1=100%, v2=0%",
                answer_markdown="Ready to restore `new_checkout` to 100% v1 / 0% v2 once approved.",
                requires_approval=True,
                action_type="set_split",
                env=env_name,
                flag="new_checkout",
                params={"v2_percent": 0},
            )
        return CopilotPromptOut(
            kind="proposal",
            model="api-fallback",
            summary=f"Disable `{flag}` in Flagsmith `{env_name}`",
            answer_markdown=f"Ready to set `{flag}` enabled=false in `{env_name}` once approved.",
            requires_approval=True,
            action_type="toggle_flag",
            env=env_name,
            flag=flag,
            params={"enabled": False},
        )

    pct_match = re.search(r"(\d+)\s*%", text)
    v2_pct = min(100, max(0, int(pct_match.group(1)))) if pct_match else 20
    return CopilotPromptOut(
        kind="proposal",
        model="api-fallback",
        summary=f"Update `new_checkout` split to v1={100 - v2_pct}%, v2={v2_pct}%",
        answer_markdown=(
            f"Ready to update `new_checkout` in `{env_name}` to `v2={v2_pct}%` once approved."
        ),
        requires_approval=True,
        action_type="set_split",
        env=env_name,
        flag="new_checkout",
        params={"v2_percent": v2_pct},
    )


@router.post("/agent/prompt", response_model=CopilotPromptOut)
def ask_flagsmith_copilot(
    body: CopilotPromptRequest,
    settings: Settings = Depends(get_settings),
) -> CopilotPromptOut:
    """Ask the Track 02 Copilot to explain flags or draft a human-gated Flagsmith plan."""
    agent_url = f"{settings.flagtrace_agent_url.rstrip('/')}/copilot/ask"
    try:
        resp = httpx.post(
            agent_url,
            json={"prompt": body.prompt, "env": body.env},
            timeout=45.0,
        )
        if resp.status_code == 200:
            return CopilotPromptOut(**resp.json())
    except httpx.HTTPError as exc:
        logger.debug("Agent sidecar HTTP unavailable (%s), using API fallback", exc)

    return _offline_fallback_plan(body.prompt, body.env, settings)


@router.post(
    "/agent/execute",
    response_model=CopilotExecuteOut,
    dependencies=[Depends(require_api_key)],
)
def execute_flagsmith_copilot_plan(
    body: CopilotExecuteRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> CopilotExecuteOut:
    """Human approval gate executing a Copilot-proposed Flagsmith change or rollout."""
    pol = load_policy(settings.resolved_policy_path())
    if not check_approver_authorized(pol, body.approver):
        raise HTTPException(
            status_code=403,
            detail=f"Approver '{body.approver}' is not on the FlagTrace allow-list",
        )

    if body.action_type == "start_rollout":
        raw_stages = body.params.get("stages") or [5, 20, 50]
        stages = [int(s) for s in raw_stages]
        req = RolloutStartRequest(
            flag=body.flag,
            env=body.env,
            variation=str(body.params.get("variation") or "v2"),
            stages=stages,
            hold_s=int(body.params.get("hold_s") or 60),
            gate=str(body.params.get("gate") or "checkout-health"),
            started_by=body.approver,
        )
        try:
            rollout = start_rollout(db=db, req=req, settings=settings)
        except RolloutError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        out = rollout_to_out(rollout)
        return CopilotExecuteOut(
            status="EXECUTED",
            approver=body.approver,
            action_type=body.action_type,
            env=body.env,
            flag=body.flag,
            detail=f"Started Guarded Rollout #{rollout.id} on {body.flag} ({stages}%)",
            result=out.model_dump(mode="json"),
        )

    fs = FlagsmithClient(settings)
    try:
        live, overrides = fs.get_feature_state(body.env, body.flag)
    except FlagsmithError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    canonical = canonicalize_feature_state(live, overrides)
    if body.action_type == "toggle_flag":
        desired = bool(body.params.get("enabled", True))
        canonical["enabled"] = desired
        detail = f"Set {body.flag} ({body.env}) enabled={desired} in Flagsmith"
    elif body.action_type == "set_split":
        v2_pct = max(0, min(100, int(body.params.get("v2_percent", 0))))
        canonical["enabled"] = True
        variants = list(canonical.get("variants") or [])
        if variants:
            for item in variants:
                val = str(item.get("value") or "")
                if val == "v2":
                    item["percentage_allocation"] = v2_pct
                elif val == "v1":
                    item["percentage_allocation"] = 100 - v2_pct
        else:
            variants = [
                {"value": "v1", "percentage_allocation": 100 - v2_pct},
                {"value": "v2", "percentage_allocation": v2_pct},
            ]
        canonical["variants"] = variants
        detail = f"Updated {body.flag} ({body.env}) split to v1={100 - v2_pct}%, v2={v2_pct}%"
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported action_type '{body.action_type}'")

    try:
        fs_resp = fs.write_feature_state(body.env, body.flag, canonical)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Flagsmith update failed: {exc}") from exc

    return CopilotExecuteOut(
        status="EXECUTED",
        approver=body.approver,
        action_type=body.action_type,
        env=body.env,
        flag=body.flag,
        detail=detail,
        result={"flagsmith_response": fs_resp},
    )
