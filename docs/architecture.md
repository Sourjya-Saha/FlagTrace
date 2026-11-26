# FlagTrace Architecture & Shared Contract (Frozen for Dev A & Dev B)

## Role Split
- **Core Engine (Srinjoy / Dev A)**: `apps/api/` (collector, provenance snapshots, Prometheus connector, Bayesian evidence & suspect ranking, policy engine, state machine, approval & conflict-safe revert, recovery verification, Guarded Rollout Runner, offline simulator), `docs/openapi.json`, `flagtrace.yaml`.
- **Platform & Experience (Sourjya / Dev B)**: `sdk/python/flagtrace/` shim, `apps/shopkart/` + `apps/loadgen/`, `apps/annotator/`, `apps/bot/` (Slack Socket Mode), `apps/ui/` (Next.js dashboard), `apps/scenarios/` CLI, Grafana provisioning.

## Frozen Shared Contracts

### 1. Metric Contract (Shim emits -> Prometheus -> Engine queries)
```promql
http_requests_total{route, method, status, flag, variant, service}
http_request_duration_seconds_bucket{route, le, flag, variant, service}
flagtrace_attribution_total{flag, attributed="true|false"}
```

### 2. State Machine States (`guardrail_runs.state`)
`WATCHING` -> `CHANGE_SEEN` -> `OBSERVING` -> `HEALTHY` | `INCONCLUSIVE` | `BREACHED` -> `AWAITING_OK` -> `DISMISSED` | `RECOVERING` -> `VERIFYING` -> `RESOLVED` | `ESCALATED`

### 3. Snapshot Trust Metadata
- `provenance`: `webhook_previous` | `rolling_snapshot` | `audit_history` | `unknown`
- `completeness`: `COMPLETE` | `PARTIAL`
- Exact restore (`strategy: "restore"`) is allowed **only** when `before_snapshot.completeness == "COMPLETE"` and `provenance != "unknown"`.

### 4. API Authentication
- Operator mutating routes (`POST /external-events`, `POST /runs/{id}/notified`, `POST /runs/{id}/approve`, `POST /runs/{id}/dismiss`, `POST /rollouts*`) require `X-API-Key` matching `FLAGTRACE_API_KEY` (when set; default `dev-flagtrace-api-key`).
- Webhook route `POST /hooks/flagsmith` verifies `X-Flagsmith-Signature` (HMAC-SHA256 hex digest using `FLAGSMITH_WEBHOOK_SECRET`).

### 5. Prism Mocking for Parallel Frontend/Bot Work
```bash
npx @stoplight/prism-cli mock docs/openapi.json -p 4010
```
