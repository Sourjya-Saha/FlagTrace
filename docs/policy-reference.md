# FlagTrace Policy-as-Code Reference (`flagtrace.yaml`)

Every action taken by FlagTrace (guardrail transitions, notifications, approvals, reverts, rollouts) records the active `policy_version`.

## Top-level Schema
```yaml
version: 3
defaults:
  grace: 30s                      # Wait after flag change before look 1
  window: 5m                      # PromQL sliding window
  looks: 3                        # Consecutive agreeing looks required for BREACH
  step: 30s                       # Interval between looks
  min_samples: 1000               # Minimum samples per variation before evaluating Bayesian breach
  mode: approve                   # observe | notify | approve (default) | auto
  lookback: 60m                   # Lookback window for suspect ranking
  min_attribution_coverage: 0.90  # Minimum flagtrace_attribution_total ratio
  snapshot_max_age: 300s          # Max age for rolling snapshot fallback

approvers:
  - "arjun@example.com"
  - "meera@example.com"
```

## Guardrails
- `flags`: glob patterns matched via `fnmatch` (e.g. `["new_checkout", "checkout_*"]`).
- `environments`: glob patterns (e.g. `["production"]`).
- `control`: baseline variant name (default `"v1"`).
- `slis`:
  - Bayesian SLI (`threshold_only: false`): requires `errors_query`, `total_query`, and `breach` (`p_worse`, `rel_increase`, `abs_increase`).
  - Threshold SLI (`threshold_only: true`): `latency_query` with `rel_increase` and `abs_increase_ms`.
- `action`: `mode` (`observe`, `notify`, `approve`, `auto`), `notify`, `approval_expiry`, `verify_after`.

## Validation & Dry-Run
- `POST /policy/validate`: validates YAML syntax, durations (`s|m|h|d`), rollout gate references, and approver presence for `approve` mode.
- `POST /policy/dry-run`: evaluates hypothetical control/treatment counts against matched guardrails without mutating DB state.
