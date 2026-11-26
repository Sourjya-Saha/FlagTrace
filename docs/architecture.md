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

### 4. API Authentication & Seed Script
- Operator mutating routes (`POST /external-events`, `POST /runs/{id}/notified`, `POST /runs/{id}/approve`, `POST /runs/{id}/dismiss`, `POST /rollouts*`) accept either `X-FlagTrace-Key` or `X-API-Key` matching `FLAGTRACE_API_KEY` (default `dev-flagtrace-api-key`).
- Webhook route `POST /hooks/flagsmith` verifies `X-Flagsmith-Signature` (HMAC-SHA256 hex digest using `FLAGSMITH_WEBHOOK_SECRET`).
- `make seed` runs `scripts/seed_demo.py` to populate every UI/Slack state (awaiting approval, healthy, inconclusive, conflict, resolved, escalated, paused rollout).

### 5. Key UI & Bot Endpoints (`docs/openapi.json`)
- **Slack Bot (`apps/bot/`)**: poll `GET /runs?state=awaiting_approval&notified=false` (also accepts `AWAITING_OK`; includes `change_summary`, `restore_preview`, `evidence_summary`, `alternatives_summary`, `approval_expires_at`, `attribution_coverage`, `grafana_url`), ack with `POST /runs/{id}/notified`, and submit decisions via `POST /runs/{id}/approve` (`confirm_conflict` or `override_conflict`) or `/dismiss`.
- **Dashboard (`apps/ui/`)**:
  - Incidents & Suspects: `GET /incidents`, `GET /incidents/{id}`, `GET /incidents/{id}/series`
  - Timeline & Flag Explorer: `GET /events`, `GET /series`, `GET /flags`, `GET /flags/{flag}/history`
  - Recovery Center: `GET /incidents/{id}` exposes `latest_conflict` (`before_state`, `after_state`, `current_state`) and `POST /runs/{id}/approve` returns HTTP `409` with the 3-way diff on conflict
  - Rollout Runner & Experiments: `GET/POST /rollouts`, `/pause`, `/resume`, `/abort`, `POST /preflight` (accepts `to_percent` or `target_percentage`), `GET /experiments`, `GET /flags/{flag}/reliability`
  - Policy & Export: `GET /policy`, `GET /guardrails`, `POST /policy/validate`, `POST /policy/dry-run`, `GET /export/postmortem/{id}`, `GET /export/audit`

### 6. Prism Mocking for Parallel Frontend/Bot Work
```bash
npx @stoplight/prism-cli mock docs/openapi.json -p 4010
```
