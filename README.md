# FlagTrace

**Record. Understand. Guard. Recover.**

FlagTrace is an open-source, self-hosted reliability layer for Flagsmith. It records every Flagsmith change with provenance-aware before/after snapshots, correlates per-variation telemetry via Prometheus & OpenTelemetry, evaluates regressions with a sequential-safe Bayesian rule, ranks suspects honestly ("causality not established"), and executes conflict-checked, human-approved rollbacks with post-restore health verification.

## Repository Layout

- `apps/api/` — **Core Engine** (FastAPI, SQLAlchemy 2, PostgreSQL 16 JSONB, APScheduler, NumPy Bayesian engine, Safe Revert Executor, Guarded Rollout Runner, Offline Simulator)
- `flagtrace.yaml` — Policy-as-code configuration (`version`, `defaults`, `approvers`, `guardrails`, `rollouts`, `experiments`)
- `docs/openapi.json` — Frozen OpenAPI 3.1 contract (use with Stoplight Prism for parallel UI/bot development)
- `docs/architecture.md` — Shared contracts (metric names, state machine states, provenance/completeness flags, auth headers)
- `docs/spike-notes.md` — Day 0 Flagsmith source & API verification notes
- `docs/policy-reference.md` — Policy YAML reference
- `docs/evaluation.md` — Offline simulation results & live benchmark plan

## Quickstart (Core Engine)

```bash
# 1. Start PostgreSQL 16, Prometheus, and FlagTrace API
docker compose up -d --build flagtrace-postgres prometheus flagtrace-api

# 2. Check health & OpenAPI docs
curl http://localhost:8080/healthz
# Interactive API docs at http://localhost:8080/docs

# 3. Run unit/integration tests and linter
make setup
make test
make lint

# 4. Run offline A/A and fault-detection evaluation
make eval
```

To run the full stack including self-hosted Flagsmith:
```bash
docker compose up -d --build
```

## Parallel Development with Mock API (Sourjya / Platform & Experience)

```bash
npx @stoplight/prism-cli mock docs/openapi.json -p 4010
```
