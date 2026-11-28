export interface SnapshotOut {
  id: number;
  event_id: number | null;
  env: string;
  flag: string;
  phase: string;
  state_json: Record<string, unknown>;
  state_hash: string;
  provenance: string;
  completeness: string;
  age_s: number | null;
  chain_note: string | null;
  created_at: string;
}

export interface FlagEventOut {
  id: number;
  source_ts: string | null;
  received_at: string;
  env: string;
  flag: string;
  actor: string;
  action: string;
  source: string;
  dedupe_key: string;
  unknown_fields: string[];
  snapshots: SnapshotOut[];
}

export interface ExternalEventOut {
  id: number;
  ts: string;
  kind: string;
  service: string;
  env: string;
  ref: string;
  actor: string;
  details_json: Record<string, unknown>;
  created_at: string;
}

export interface EventListResponse {
  events: FlagEventOut[];
  external_events: ExternalEventOut[];
  next_after_id: number | null;
}

export interface AssessmentOut {
  id: number;
  run_id: number;
  sli: string;
  variant: string;
  n: number;
  errors: number;
  value: number | null;
  control_n: number;
  control_errors: number;
  control_value: number | null;
  p_worse: number | null;
  verdict: string;
  coverage: number | null;
  window: string;
  reason: string | null;
  created_at: string;
}

export interface SuspectOut {
  id: number;
  incident_id: number;
  event_id: number | null;
  external_event_id: number | null;
  label: string;
  kind: string;
  score: number;
  p_worse: number | null;
  proximity: number;
  exposure: number;
  reading: string;
  reasons_json: string[];
  alternatives_json: Array<Record<string, unknown>>;
  causality_note: string;
}

export interface GuardrailRunOut {
  id: number;
  event_id: number;
  incident_id: number | null;
  guardrail: string;
  env: string;
  flag: string;
  control: string;
  variant: string;
  state: string;
  policy_version: number;
  looks: number;
  consecutive_breaches: number;
  notified: boolean;
  reason: string | null;
  actor: string | null;
  event_action: string | null;
  source_ts: string | null;
  change_summary: string;
  restore_preview: string;
  evidence_summary: string;
  attribution_coverage: number | null;
  approval_expires_at: string | null;
  has_conflict: boolean;
  started_at: string;
  ended_at: string | null;
  updated_at: string;
  exact_restore_allowed: boolean;
  before_snapshot: SnapshotOut | null;
  after_snapshot: SnapshotOut | null;
  latest_assessments: AssessmentOut[];
  suspects: SuspectOut[];
  alternatives_summary: Array<Record<string, unknown>>;
  grafana_url: string | null;
  causality_note: string;
  triage?: TriageBriefOut | null;
}

export interface TriageBriefOut {
  id: number;
  incident_id: number;
  run_id: number | null;
  model: string;
  source_mode: string;
  code_path: string;
  fault_mechanism: string;
  blast_radius: string;
  conflict_status: string;
  recommendation: string;
  evidence_refs: string[];
  red_herrings: Array<Record<string, unknown>>;
  slack_notified: boolean;
  created_at: string;
  updated_at: string;
}

export interface IncidentSummaryOut {
  id: number;
  env: string;
  title: string;
  opened_at: string;
  closed_at: string | null;
  status: string;
  resolution: string | null;
  guardrail: string | null;
  flag: string | null;
  actor: string | null;
  has_conflict: boolean;
  approval_expires_at: string | null;
  attribution_coverage: number | null;
  top_suspect: SuspectOut | null;
  run_count: number;
  causality_note: string;
}

export interface ConflictDiffOut {
  detail: string;
  expected_hash: string | null;
  current_hash: string | null;
  before_state: Record<string, unknown> | null;
  after_state: Record<string, unknown> | null;
  current_state: Record<string, unknown> | null;
  options: string[];
}

export interface ApprovalOut {
  id: number;
  run_id: number;
  decision: string;
  strategy: string;
  approver: string;
  channel: string;
  expires_at: string | null;
  ts: string;
  reason: string | null;
  authorized: boolean;
  override_conflict: boolean;
}

export interface RecoveryOut {
  id: number;
  approval_id: number | null;
  run_id: number;
  idempotency_key: string;
  from_hash: string | null;
  to_hash: string | null;
  strategy: string;
  result: string;
  config_verified: boolean;
  health_verified: boolean | null;
  policy_version: number;
  details_json: Record<string, unknown>;
  created_at: string;
}

export interface StateTransitionOut {
  id: number;
  run_id: number;
  from_state: string;
  to_state: string;
  actor: string;
  policy_version: number;
  reason: string | null;
  evidence_json: Record<string, unknown>;
  created_at: string;
}

export interface IncidentDetailOut {
  id: number;
  env: string;
  title: string;
  opened_at: string;
  closed_at: string | null;
  status: string;
  resolution: string | null;
  summary: string | null;
  causality_note: string;
  grafana_url: string | null;
  has_conflict: boolean;
  latest_conflict: ConflictDiffOut | null;
  approval_expires_at: string | null;
  attribution_coverage: number | null;
  runs: GuardrailRunOut[];
  suspects: SuspectOut[];
  assessments: AssessmentOut[];
  approvals: ApprovalOut[];
  recoveries: RecoveryOut[];
  transitions: StateTransitionOut[];
  before_snapshot: SnapshotOut | null;
  after_snapshot: SnapshotOut | null;
  current_snapshot: Record<string, unknown> | null;
  external_events: ExternalEventOut[];
  triage?: TriageBriefOut | null;
  fix_proposal?: FixProposalOut | null;
}

export interface FixProposalOut {
  id: number;
  incident_id: number;
  run_id: number | null;
  model: string;
  target_file: string;
  patch_diff: string;
  repro_output: string;
  verify_output: string;
  verify_passed: boolean;
  status: string;
  applied_by: string | null;
  applied_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface CopilotPromptOut {
  kind: "answer" | "proposal";
  model: string;
  summary: string;
  answer_markdown: string;
  requires_approval: boolean;
  action_type: "none" | "toggle_flag" | "set_split" | "start_rollout";
  env: string;
  flag: string | null;
  params: Record<string, unknown>;
}

export interface CopilotExecuteOut {
  status: string;
  approver: string;
  action_type: string;
  env: string;
  flag: string;
  detail: string;
  result: Record<string, unknown>;
}

export interface IncidentSeriesOut {
  incident_id: number;
  sli: string;
  minutes: number;
  telemetry_status: "OK" | "BLIND";
  series: Array<{ variant: string; points: Array<{ ts: string; value: number }> }>;
  markers: Array<{ ts: string; kind: string; label: string; actor: string | null }>;
  grafana_url: string | null;
}

export interface GuardrailsStatusOut {
  policy_version: number;
  approvers: string[];
  guardrails: Array<{
    name: string;
    flags: string[];
    environments: string[];
    control: string;
    mode: string;
    policy_version: number;
    active_runs: number;
  }>;
}

export interface FlagExplorerItemOut {
  env: string;
  flag: string;
  guardrail: string | null;
  mode: string | null;
  latest_event: FlagEventOut | null;
  latest_snapshot: SnapshotOut | null;
  latest_run_id: number | null;
  latest_run_state: string | null;
  active_rollout_id: number | null;
}

export interface FlagHistoryOut {
  flag: string;
  env: string | null;
  events: FlagEventOut[];
  runs: GuardrailRunOut[];
}

export interface ExperimentLensOut {
  flag: string;
  environment: string;
  guardrail: string;
  recommendation: string;
  variations: Array<{
    variation: string;
    is_control: boolean;
    n: number;
    errors: number;
    error_rate: number | null;
    p_worse: number | null;
    p95_latency_ms: number | null;
    conversion_rate: number | null;
    reliability_status: "CONTROL" | "OK" | "WORSE" | "INCONCLUSIVE" | "BLIND";
    note: string;
  }>;
}

export interface RolloutOut {
  id: number;
  flag: string;
  env: string;
  variation: string;
  stages_json: number[];
  hold_s: number;
  gate: string;
  on_breach: string;
  state: string;
  stage_idx: number;
  started_by: string;
  policy_version: number;
  reason: string | null;
  next_advance_at: string | null;
  created_at: string;
  updated_at: string;
  stages: Array<{
    id: number;
    stage_idx: number;
    percentage: number;
    state: string;
    preflight_json: Record<string, unknown>;
    run_id: number | null;
    started_at: string | null;
    ended_at: string | null;
  }>;
}

export interface PreflightResultOut {
  flag: string;
  env: string;
  variation: string;
  target_percentage: number;
  can_proceed: boolean;
  advisory_note: string;
  checks: Array<{
    check: string;
    passed: boolean;
    severity: "ok" | "warn" | "refuse";
    message: string;
  }>;
}
