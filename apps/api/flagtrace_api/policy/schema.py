"""Policy-as-code YAML loader, validator, duration parser, and dry-run evaluator."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

_DURATION_RE = re.compile(r"^(\d+)\s*([smhd])$")
_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_duration(value: str | int | float) -> int:
    """Parse human duration strings like '30s', '5m', '15m', '1h' into integer seconds."""
    if isinstance(value, (int, float)):
        if value < 0:
            raise ValueError("Duration must be non-negative")
        return int(value)
    if not isinstance(value, str):
        raise ValueError(f"Invalid duration: {value!r}")
    match = _DURATION_RE.match(value.strip().lower())
    if not match:
        raise ValueError(
            f"Invalid duration '{value}'. Expected integer followed by s, m, h, or d (e.g. '30s', '5m')."
        )
    amount, unit = int(match.group(1)), match.group(2)
    return amount * _UNIT_SECONDS[unit]


ActionMode = Literal["observe", "notify", "approve", "auto"]


class DefaultsPolicy(BaseModel):
    grace: str = "30s"
    window: str = "5m"
    looks: int = Field(default=3, ge=1, le=20)
    step: str = "30s"
    min_samples: int = Field(default=1000, ge=10)
    mode: ActionMode = "approve"
    lookback: str = "60m"
    min_attribution_coverage: float = Field(default=0.90, ge=0.0, le=1.0)
    snapshot_max_age: str = "300s"

    @field_validator("grace", "window", "step", "lookback", "snapshot_max_age")
    @classmethod
    def _valid_duration(cls, v: str) -> str:
        parse_duration(v)
        return v

    def grace_s(self) -> int:
        return parse_duration(self.grace)

    def window_s(self) -> int:
        return parse_duration(self.window)

    def step_s(self) -> int:
        return parse_duration(self.step)

    def lookback_s(self) -> int:
        return parse_duration(self.lookback)

    def snapshot_max_age_s(self) -> int:
        return parse_duration(self.snapshot_max_age)


class BreachCriteria(BaseModel):
    p_worse: float | None = Field(default=0.99, ge=0.5, le=0.9999)
    rel_increase: float = Field(default=0.25, ge=0.0)
    abs_increase: float | None = Field(default=None, ge=0.0)
    abs_increase_ms: float | None = Field(default=None, ge=0.0)


class SliPolicy(BaseModel):
    name: str
    errors_query: str | None = None
    total_query: str | None = None
    latency_query: str | None = None
    threshold_only: bool = False
    boolean_mode: bool = False
    breach: BreachCriteria = Field(default_factory=BreachCriteria)

    @model_validator(mode="after")
    def _check_queries(self) -> SliPolicy:
        if not self.threshold_only:
            if not self.errors_query or not self.total_query:
                raise ValueError(
                    f"SLI '{self.name}': Bayesian SLIs require both errors_query and total_query"
                )
        return self


class GuardrailActionPolicy(BaseModel):
    mode: ActionMode = "approve"
    notify: str = "#incidents"
    approval_expiry: str = "15m"
    verify_after: str = "90s"

    @field_validator("approval_expiry", "verify_after")
    @classmethod
    def _valid_duration(cls, v: str) -> str:
        parse_duration(v)
        return v

    def approval_expiry_s(self) -> int:
        return parse_duration(self.approval_expiry)

    def verify_after_s(self) -> int:
        return parse_duration(self.verify_after)


class GuardrailPolicy(BaseModel):
    name: str
    flags: list[str] = Field(min_length=1)
    environments: list[str] = Field(min_length=1)
    control: str = "v1"
    slis: list[SliPolicy] = Field(min_length=1)
    action: GuardrailActionPolicy = Field(default_factory=GuardrailActionPolicy)
    grace: str | None = None
    window: str | None = None
    looks: int | None = Field(default=None, ge=1, le=20)
    step: str | None = None
    min_samples: int | None = Field(default=None, ge=10)

    def matches(self, flag: str, env: str) -> bool:
        """Return True if this guardrail governs the given flag & environment."""
        env_match = any(fnmatch.fnmatch(env, pattern) for pattern in self.environments)
        flag_match = any(fnmatch.fnmatch(flag, pattern) for pattern in self.flags)
        return env_match and flag_match


class RolloutPolicy(BaseModel):
    flag: str
    environment: str = "production"
    variation: str = "v2"
    stages: list[int] = Field(min_length=1)
    hold: str = "10m"
    gate: str
    on_breach: Literal["pause_and_ask", "revert_previous", "revert_zero"] = "pause_and_ask"

    @field_validator("stages")
    @classmethod
    def _valid_stages(cls, v: list[int]) -> list[int]:
        if any(s <= 0 or s > 100 for s in v):
            raise ValueError("Rollout stages must be between 1 and 100")
        if v != sorted(v):
            raise ValueError("Rollout stages must be strictly non-decreasing")
        return v

    @field_validator("hold")
    @classmethod
    def _valid_hold(cls, v: str) -> str:
        parse_duration(v)
        return v

    def hold_s(self) -> int:
        return parse_duration(self.hold)


class ExperimentPolicy(BaseModel):
    flag: str
    environment: str = "production"
    control: str = "v1"
    treatments: list[str] = Field(min_length=1)
    guardrail: str
    conversion_query: str | None = None


class FlagTracePolicy(BaseModel):
    version: int = Field(ge=1)
    defaults: DefaultsPolicy = Field(default_factory=DefaultsPolicy)
    approvers: list[str] = Field(default_factory=list)
    guardrails: list[GuardrailPolicy] = Field(default_factory=list)
    rollouts: list[RolloutPolicy] = Field(default_factory=list)
    experiments: list[ExperimentPolicy] = Field(default_factory=list)

    @field_validator("experiments", mode="before")
    @classmethod
    def _coerce_string_experiments(cls, value: Any, info: Any) -> Any:
        if not isinstance(value, list):
            return value
        guardrails_raw = info.data.get("guardrails") or []
        out: list[Any] = []
        for item in value:
            if isinstance(item, str):
                matched_gr = next(
                    (
                        g
                        for g in guardrails_raw
                        if isinstance(g, dict)
                        and any(fnmatch.fnmatch(item, pat) for pat in g.get("flags", []))
                    ),
                    guardrails_raw[0] if guardrails_raw and isinstance(guardrails_raw[0], dict) else None,
                )
                out.append(
                    {
                        "flag": item,
                        "environment": (matched_gr.get("environments") or ["production"])[0]
                        if matched_gr
                        else "production",
                        "control": matched_gr.get("control", "v1") if matched_gr else "v1",
                        "treatments": ["v2"],
                        "guardrail": matched_gr.get("name", "checkout-health")
                        if matched_gr
                        else "checkout-health",
                    }
                )
            else:
                out.append(item)
        return out

    @model_validator(mode="after")
    def _validate_references(self) -> FlagTracePolicy:
        guardrail_names = {g.name for g in self.guardrails}
        if len(guardrail_names) != len(self.guardrails):
            raise ValueError("Duplicate guardrail names are not allowed")
        for r in self.rollouts:
            if r.gate not in guardrail_names:
                raise ValueError(f"Rollout for '{r.flag}' references unknown gate guardrail '{r.gate}'")
        for exp in self.experiments:
            if exp.guardrail not in guardrail_names:
                raise ValueError(
                    f"Experiment for '{exp.flag}' references unknown guardrail '{exp.guardrail}'"
                )
        if not self.approvers and any(g.action.mode == "approve" for g in self.guardrails):
            raise ValueError(
                "At least one approver must be configured when any guardrail uses mode 'approve'"
            )
        return self

    def match_guardrails(self, flag: str, env: str) -> list[GuardrailPolicy]:
        """Return all guardrails matching the flag and environment."""
        return [g for g in self.guardrails if g.matches(flag, env)]

    def get_guardrail(self, name: str) -> GuardrailPolicy | None:
        return next((g for g in self.guardrails if g.name == name), None)

    def effective_params(self, guardrail: GuardrailPolicy) -> dict[str, Any]:
        """Resolve effective timing & sample parameters combining defaults + guardrail overrides."""
        return {
            "grace": guardrail.grace or self.defaults.grace,
            "grace_s": parse_duration(guardrail.grace or self.defaults.grace),
            "window": guardrail.window or self.defaults.window,
            "window_s": parse_duration(guardrail.window or self.defaults.window),
            "looks": guardrail.looks or self.defaults.looks,
            "step": guardrail.step or self.defaults.step,
            "step_s": parse_duration(guardrail.step or self.defaults.step),
            "min_samples": guardrail.min_samples or self.defaults.min_samples,
            "lookback_s": self.defaults.lookback_s(),
            "min_attribution_coverage": self.defaults.min_attribution_coverage,
            "snapshot_max_age_s": self.defaults.snapshot_max_age_s(),
            "mode": guardrail.action.mode,
            "approval_expiry_s": guardrail.action.approval_expiry_s(),
            "verify_after_s": guardrail.action.verify_after_s(),
        }


def parse_policy_yaml(yaml_text: str) -> FlagTracePolicy:
    """Parse and validate a flagtrace.yaml string, raising readable ValueError on errors."""
    try:
        raw = yaml.safe_load(yaml_text)
    except yaml.YAMLError as exc:
        raise ValueError(f"YAML syntax error: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError("Policy YAML root must be a mapping")
    return FlagTracePolicy.model_validate(raw)


def load_policy(path: str | Path) -> FlagTracePolicy:
    """Load and validate flagtrace.yaml from disk."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Policy file not found: {p}")
    return parse_policy_yaml(p.read_text(encoding="utf-8"))
