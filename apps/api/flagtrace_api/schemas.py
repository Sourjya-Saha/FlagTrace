"""Pydantic v2 API request and response schemas (single source of truth for OpenAPI)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class SnapshotOut(BaseModel):
    id: int
    event_id: int | None = None
    env: str
    flag: str
    phase: str
    state_json: dict[str, Any]
    state_hash: str
    provenance: str
    completeness: str
    age_s: float | None = None
    chain_note: str | None = None
    created_at: datetime


class WebhookIngestResponse(BaseModel):
    status: Literal["accepted", "duplicate", "quarantined"]
    event_id: int | None = None
    quarantine_id: int | None = None
    dedupe_key: str | None = None
    snapshot_completeness: str | None = None
    snapshot_provenance: str | None = None
    run_ids: list[int] = Field(default_factory=list)
    reason: str | None = None


class QuarantineItemOut(BaseModel):
    id: int
    received_at: datetime
    reason: str
    raw_headers: dict[str, Any]
    raw_body: str


class ExternalEventCreate(BaseModel):
    kind: Literal["deploy", "incident", "annotation"] = "deploy"
    service: str
    env: str = "production"
    ref: str
    actor: str = "ci"
    ts: datetime | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class ExternalEventOut(BaseModel):
    id: int
    ts: datetime
    kind: str
    service: str
    env: str
    ref: str
    actor: str
    details_json: dict[str, Any]
    created_at: datetime


class FlagEventOut(BaseModel):
    id: int
    source_ts: datetime | None = None
    received_at: datetime
    env: str
    flag: str
    actor: str
    action: str
    source: str
    dedupe_key: str
    unknown_fields: list[str]
    snapshots: list[SnapshotOut] = Field(default_factory=list)


class EventListResponse(BaseModel):
    events: list[FlagEventOut]
    external_events: list[ExternalEventOut] = Field(default_factory=list)
    next_after_id: int | None = None


class AssessmentOut(BaseModel):
    id: int
    run_id: int
    sli: str
    variant: str
    n: int
    errors: int
    value: float | None = None
    control_n: int
    control_errors: int
    control_value: float | None = None
    p_worse: float | None = None
    verdict: str
    coverage: float | None = None
    window: str
    reason: str | None = None
    created_at: datetime


class StateTransitionOut(BaseModel):
    id: int
    run_id: int
    from_state: str
    to_state: str
    actor: str
    policy_version: int
    reason: str | None = None
    evidence_json: dict[str, Any]
    created_at: datetime


class SuspectOut(BaseModel):
    id: int
    incident_id: int
    event_id: int | None = None
    external_event_id: int | None = None
    label: str
    kind: str
    score: float
    p_worse: float | None = None
    proximity: float
    exposure: float
    reading: str
    reasons_json: list[str]
    alternatives_json: list[dict[str, Any]]
    causality_note: str = "Causality not established; heuristic ranking only."


class TriageBriefCreate(BaseModel):
    run_id: int | None = None
    model: str = "gpt-4o-mini"
    source_mode: str = "openai+flagsmith-api"
    code_path: str
    fault_mechanism: str
    blast_radius: str
    conflict_status: str
    recommendation: str
    evidence_refs: list[str] = Field(default_factory=list)
    red_herrings: list[dict[str, Any]] = Field(default_factory=list)


class TriageBriefOut(BaseModel):
    id: int
    incident_id: int
    run_id: int | None = None
    model: str
    source_mode: str
    code_path: str
    fault_mechanism: str
    blast_radius: str
    conflict_status: str
    recommendation: str
    evidence_refs: list[str] = Field(default_factory=list)
    red_herrings: list[dict[str, Any]] = Field(default_factory=list)
    slack_notified: bool = False
    created_at: datetime
    updated_at: datetime


class FixProposalCreate(BaseModel):
    run_id: int | None = None
    model: str = "deterministic-fallback"
    target_file: str
    patch_diff: str
    repro_output: str
    verify_output: str
    verify_passed: bool = False


class FixProposalOut(BaseModel):
    id: int
    incident_id: int
    run_id: int | None = None
    model: str
    target_file: str
    patch_diff: str
    repro_output: str
    verify_output: str
    verify_passed: bool
    status: str
    applied_by: str | None = None
    applied_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class FixApproveRequest(BaseModel):
    approver: str
    channel: str = "dashboard"


class CopilotPromptRequest(BaseModel):
    prompt: str
    env: str = "production"


class CopilotPromptOut(BaseModel):
    kind: Literal["answer", "proposal"]
    model: str
    summary: str
    answer_markdown: str
    requires_approval: bool = False
    action_type: Literal["none", "toggle_flag", "set_split", "start_rollout"] = "none"
    env: str = "production"
    flag: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class CopilotExecuteRequest(BaseModel):
    approver: str
    action_type: Literal["toggle_flag", "set_split", "start_rollout"]
    env: str = "production"
    flag: str
    params: dict[str, Any] = Field(default_factory=dict)


class CopilotExecuteOut(BaseModel):
    status: Literal["EXECUTED"]
    approver: str
    action_type: str
    env: str
    flag: str
    detail: str
    result: dict[str, Any] = Field(default_factory=dict)


class GuardrailRunOut(BaseModel):
    id: int
    event_id: int
    incident_id: int | None = None
    guardrail: str
    env: str
    flag: str
    control: str = "v1"
    variant: str
    state: str
    policy_version: int
    looks: int
    consecutive_breaches: int
    notified: bool
    notified_at: datetime | None = None
    reason: str | None = None
    actor: str | None = None
    event_action: str | None = None
    source_ts: datetime | None = None
    change_summary: str = ""
    restore_preview: str = ""
    evidence_summary: str = ""
    attribution_coverage: float | None = None
    approval_expires_at: datetime | None = None
    has_conflict: bool = False
    started_at: datetime
    ended_at: datetime | None = None
    updated_at: datetime
    exact_restore_allowed: bool = False
    before_snapshot: SnapshotOut | None = None
    after_snapshot: SnapshotOut | None = None
    latest_assessments: list[AssessmentOut] = Field(default_factory=list)
    suspects: list[SuspectOut] = Field(default_factory=list)
    alternatives_summary: list[dict[str, Any]] = Field(default_factory=list)
    grafana_url: str | None = None
    causality_note: str = "Causality not established"
    triage: TriageBriefOut | None = None


class IncidentSummaryOut(BaseModel):
    id: int
    env: str
    title: str
    opened_at: datetime
    closed_at: datetime | None = None
    status: str
    resolution: str | None = None
    guardrail: str | None = None
    flag: str | None = None
    actor: str | None = None
    has_conflict: bool = False
    approval_expires_at: datetime | None = None
    attribution_coverage: float | None = None
    top_suspect: SuspectOut | None = None
    run_count: int = 0
    causality_note: str = "Causality not established"


class ApprovalOut(BaseModel):
    id: int
    run_id: int
    decision: str
    strategy: str
    approver: str
    channel: str
    expires_at: datetime | None = None
    ts: datetime
    reason: str | None = None
    authorized: bool
    override_conflict: bool


class RecoveryOut(BaseModel):
    id: int
    approval_id: int | None = None
    run_id: int
    idempotency_key: str
    from_hash: str | None = None
    to_hash: str | None = None
    strategy: str
    result: str
    config_verified: bool
    health_verified: bool | None = None
    policy_version: int
    details_json: dict[str, Any]
    created_at: datetime


class ConflictDiffOut(BaseModel):
    detail: str
    expected_hash: str | None = None
    current_hash: str | None = None
    before_state: dict[str, Any] | None = None
    after_state: dict[str, Any] | None = None
    current_state: dict[str, Any] | None = None
    options: list[str] = Field(
        default_factory=lambda: [
            "reconcile manually in Recovery Center",
            "disable flag (needs approval)",
            "escalate",
        ]
    )


class IncidentDetailOut(BaseModel):
    id: int
    env: str
    title: str
    opened_at: datetime
    closed_at: datetime | None = None
    status: str
    resolution: str | None = None
    summary: str | None = None
    causality_note: str = "Causality not established"
    grafana_url: str | None = None
    has_conflict: bool = False
    latest_conflict: ConflictDiffOut | None = None
    approval_expires_at: datetime | None = None
    attribution_coverage: float | None = None
    runs: list[GuardrailRunOut]
    suspects: list[SuspectOut]
    assessments: list[AssessmentOut]
    approvals: list[ApprovalOut]
    recoveries: list[RecoveryOut]
    transitions: list[StateTransitionOut]
    before_snapshot: SnapshotOut | None = None
    after_snapshot: SnapshotOut | None = None
    current_snapshot: dict[str, Any] | None = None
    external_events: list[ExternalEventOut] = Field(default_factory=list)
    triage: TriageBriefOut | None = None
    fix_proposal: FixProposalOut | None = None


class SeriesPoint(BaseModel):
    ts: datetime
    value: float


class VariantSeries(BaseModel):
    variant: str
    points: list[SeriesPoint]


class TimelineMarker(BaseModel):
    ts: datetime
    kind: Literal["flag_change", "deploy", "breach", "revert", "recovery", "conflict"]
    label: str
    actor: str | None = None


class IncidentSeriesOut(BaseModel):
    incident_id: int
    sli: str
    minutes: int
    telemetry_status: Literal["OK", "BLIND"]
    series: list[VariantSeries]
    markers: list[TimelineMarker]
    grafana_url: str | None = None


class TelemetrySeriesOut(BaseModel):
    flag: str
    env: str
    sli: str
    minutes: int
    telemetry_status: Literal["OK", "BLIND"]
    series: list[VariantSeries]
    markers: list[TimelineMarker]
    grafana_url: str | None = None


class ApproveRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    approver: str
    channel: str = "dashboard"
    strategy: Literal["restore", "disable", "escalate"] = "restore"
    idempotency_key: str | None = None
    override_conflict: bool = Field(
        default=False,
        validation_alias=AliasChoices("override_conflict", "confirm_conflict"),
    )
    reason: str | None = None


class DismissRequest(BaseModel):
    approver: str
    channel: str = "dashboard"
    reason: str = "Dismissed by operator"


class RecoveryActionOut(BaseModel):
    run: GuardrailRunOut
    approval: ApprovalOut
    recovery: RecoveryOut | None = None


class PreflightRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    flag: str
    env: str = "production"
    variation: str = "v2"
    target_percentage: int = Field(
        ge=1,
        le=100,
        validation_alias=AliasChoices("target_percentage", "to_percent"),
    )
    guardrail: str | None = None


class PreflightCheckItem(BaseModel):
    check: str
    passed: bool
    severity: Literal["ok", "warn", "refuse"]
    message: str


class PreflightResultOut(BaseModel):
    flag: str
    env: str
    variation: str
    target_percentage: int
    can_proceed: bool
    advisory_note: str = "Advisory preflight only; FlagTrace cannot block direct edits inside Flagsmith."
    checks: list[PreflightCheckItem]


class RolloutStartRequest(BaseModel):
    flag: str
    env: str = "production"
    variation: str = "v2"
    stages: list[int] | None = None
    hold_s: int | None = None
    gate: str | None = None
    started_by: str = "operator"
    skip_warnings: bool = False


class RolloutStageOut(BaseModel):
    id: int
    stage_idx: int
    percentage: int
    state: str
    preflight_json: dict[str, Any]
    run_id: int | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None


class RolloutOut(BaseModel):
    id: int
    flag: str
    env: str
    variation: str
    stages_json: list[int]
    hold_s: int
    gate: str
    on_breach: str
    state: str
    stage_idx: int
    started_by: str
    policy_version: int
    reason: str | None = None
    next_advance_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    stages: list[RolloutStageOut] = Field(default_factory=list)


class RolloutActionRequest(BaseModel):
    actor: str = "operator"
    reason: str | None = None


class PolicyValidateRequest(BaseModel):
    yaml_content: str


class PolicyValidateResponse(BaseModel):
    valid: bool
    version: int | None = None
    errors: list[str] = Field(default_factory=list)
    guardrail_count: int = 0
    rollout_count: int = 0


class PolicyDryRunRequest(BaseModel):
    yaml_content: str | None = None
    flag: str
    env: str = "production"
    control_errors: int
    control_total: int
    treatment_errors: int
    treatment_total: int
    consecutive_looks: int = 3
    attribution_coverage: float = 1.0


class PolicyDryRunResponse(BaseModel):
    matched_guardrails: list[str]
    verdict: str
    p_worse: float | None = None
    control_rate: float
    treatment_rate: float
    reason: str


class GuardrailStatusItem(BaseModel):
    name: str
    flags: list[str]
    environments: list[str]
    control: str
    mode: str
    policy_version: int
    active_runs: int


class GuardrailsStatusOut(BaseModel):
    policy_version: int
    approvers: list[str]
    guardrails: list[GuardrailStatusItem]


class ExperimentVariationMetrics(BaseModel):
    variation: str
    is_control: bool
    n: int
    errors: int
    error_rate: float | None = None
    p_worse: float | None = None
    p95_latency_ms: float | None = None
    conversion_rate: float | None = None
    reliability_status: Literal["CONTROL", "OK", "WORSE", "INCONCLUSIVE", "BLIND"]
    note: str


class ExperimentLensOut(BaseModel):
    flag: str
    environment: str
    guardrail: str
    recommendation: str
    variations: list[ExperimentVariationMetrics]


class AuditExportOut(BaseModel):
    exported_at: datetime
    policy_version: int
    events: list[FlagEventOut]
    external_events: list[ExternalEventOut]
    incidents: list[IncidentSummaryOut]
    approvals: list[ApprovalOut]
    recoveries: list[RecoveryOut]


class FlagExplorerItemOut(BaseModel):
    env: str
    flag: str
    guardrail: str | None = None
    mode: str | None = None
    latest_event: FlagEventOut | None = None
    latest_snapshot: SnapshotOut | None = None
    latest_run_id: int | None = None
    latest_run_state: str | None = None
    active_rollout_id: int | None = None


class FlagHistoryOut(BaseModel):
    flag: str
    env: str | None = None
    events: list[FlagEventOut]
    runs: list[GuardrailRunOut] = Field(default_factory=list)


class PolicyDocumentOut(BaseModel):
    version: int
    raw_yaml: str
    parsed: dict[str, Any]


class HealthzOut(BaseModel):
    status: Literal["ok", "degraded"]
    database: bool
    prometheus: bool
    flagsmith: bool
    policy_version: int
    scheduler_running: bool
