"""Policy-as-code status, schema validation, and dry-run endpoints."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from flagtrace_api.config import Settings, get_settings
from flagtrace_api.db import get_db
from flagtrace_api.models import GuardrailRun
from flagtrace_api.policy.schema import load_policy, parse_policy_yaml
from flagtrace_api.schemas import (
    GuardrailsStatusOut,
    GuardrailStatusItem,
    PolicyDocumentOut,
    PolicyDryRunRequest,
    PolicyDryRunResponse,
    PolicyValidateRequest,
    PolicyValidateResponse,
)
from flagtrace_api.stats.bayesian import evaluate_error_rate_sli

router = APIRouter(tags=["policy"])


@router.get("/guardrails", response_model=GuardrailsStatusOut)
def get_guardrails_status(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> GuardrailsStatusOut:
    """Return active policy guardrails, approvers, and counts of active runs."""
    pol = load_policy(settings.resolved_policy_path())
    items: list[GuardrailStatusItem] = []
    for g in pol.guardrails:
        active_cnt = db.execute(
            select(func.count(GuardrailRun.id)).where(
                GuardrailRun.guardrail == g.name,
                GuardrailRun.state.in_(["OBSERVING", "BREACHED", "AWAITING_OK", "RECOVERING", "VERIFYING"]),
            )
        ).scalar_one()
        items.append(
            GuardrailStatusItem(
                name=g.name,
                flags=g.flags,
                environments=g.environments,
                control=g.control,
                mode=g.action.mode,
                policy_version=pol.version,
                active_runs=int(active_cnt or 0),
            )
        )
    return GuardrailsStatusOut(
        policy_version=pol.version,
        approvers=pol.approvers,
        guardrails=items,
    )


@router.get("/policy", response_model=PolicyDocumentOut)
def get_policy_document(settings: Settings = Depends(get_settings)) -> PolicyDocumentOut:
    """Return the active flagtrace.yaml raw text and parsed representation."""
    p = settings.resolved_policy_path()
    raw_yaml = p.read_text(encoding="utf-8")
    pol = load_policy(p)
    return PolicyDocumentOut(
        version=pol.version,
        raw_yaml=raw_yaml,
        parsed=pol.model_dump(mode="json"),
    )


@router.post("/policy/validate", response_model=PolicyValidateResponse)
def validate_policy(payload: PolicyValidateRequest) -> PolicyValidateResponse:
    """Validate candidate flagtrace.yaml content and return readable errors."""
    try:
        pol = parse_policy_yaml(payload.yaml_content)
        return PolicyValidateResponse(
            valid=True,
            version=pol.version,
            errors=[],
            guardrail_count=len(pol.guardrails),
            rollout_count=len(pol.rollouts),
        )
    except ValidationError as exc:
        errs = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]
        return PolicyValidateResponse(valid=False, errors=errs)
    except ValueError as exc:
        return PolicyValidateResponse(valid=False, errors=[str(exc)])


@router.post("/policy/dry-run", response_model=PolicyDryRunResponse)
def dry_run_policy(
    payload: PolicyDryRunRequest,
    settings: Settings = Depends(get_settings),
) -> PolicyDryRunResponse:
    """Simulate a policy evaluation against hypothetical counts without modifying state."""
    try:
        pol = (
            parse_policy_yaml(payload.yaml_content)
            if payload.yaml_content
            else load_policy(settings.resolved_policy_path())
        )
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    matched = pol.match_guardrails(payload.flag, payload.env)
    ctrl_rate = payload.control_errors / max(1, payload.control_total)
    trt_rate = payload.treatment_errors / max(1, payload.treatment_total)

    if not matched:
        return PolicyDryRunResponse(
            matched_guardrails=[],
            verdict="UNMATCHED",
            p_worse=None,
            control_rate=ctrl_rate,
            treatment_rate=trt_rate,
            reason=f"No guardrail in policy v{pol.version} matches {payload.env}/{payload.flag}",
        )

    g = matched[0]
    params = pol.effective_params(g)
    err_sli = next((s for s in g.slis if not s.threshold_only), None)
    if err_sli is None:
        return PolicyDryRunResponse(
            matched_guardrails=[m.name for m in matched],
            verdict="OK",
            p_worse=None,
            control_rate=ctrl_rate,
            treatment_rate=trt_rate,
            reason="Matched guardrail has no Bayesian error-rate SLI",
        )

    res = evaluate_error_rate_sli(
        err_a=payload.control_errors,
        n_a=payload.control_total,
        err_b=payload.treatment_errors,
        n_b=payload.treatment_total,
        p_min=err_sli.breach.p_worse or 0.99,
        rel=err_sli.breach.rel_increase,
        absd=err_sli.breach.abs_increase or 0.005,
        min_n=params["min_samples"],
        coverage=payload.attribution_coverage,
        min_coverage=params["min_attribution_coverage"],
        draws=settings.flagtrace_bayesian_draws,
        seed=settings.flagtrace_bayesian_seed,
    )

    verdict = res.verdict
    if verdict == "BREACH" and payload.consecutive_looks < params["looks"]:
        verdict = f"OBSERVING ({payload.consecutive_looks}/{params['looks']} looks)"

    return PolicyDryRunResponse(
        matched_guardrails=[m.name for m in matched],
        verdict=verdict,
        p_worse=res.p_worse,
        control_rate=ctrl_rate,
        treatment_rate=trt_rate,
        reason=res.reason,
    )
