# FlagTrace

**Record. Understand. Guard. Recover.**

FlagTrace is an open-source, self-hosted reliability layer for **Flagsmith**. It records every Flagsmith change with provenance-aware before/after snapshots, correlates per-variation telemetry via Prometheus & OpenTelemetry, evaluates regressions with a sequential-safe Bayesian rule, ranks suspects honestly (*"causality not established"*), and executes conflict-checked, human-approved rollbacks with post-restore health verification.

## Architecture

```mermaid
flowchart LR
  FS[Flagsmith] -->|Webhooks + Audit Poll| COL[Change Collector + Snapshotter]
  CI[CI/CD Deploys] -->|POST /external-events| COL
  APP[Your Service + FlagTrace Shim] -->|Metrics| PROM[Prometheus]
  COL --> PG[(PostgreSQL 16)]
  PROM --> ENG[Evidence + Guardrail Engine]
  ENG -->|Awaiting Approval| BOT[Slack Bot]
  ENG -->|API| UI[Next.js Dashboard]
  COL -->|Events| ANN[Grafana Annotator]
  BOT -->|Approve| REV[Safe Revert + Verify]
  UI -->|Approve| REV
  REV -->|Admin API PUT| FS
```

## Quickstart (One-Command Stack)

```bash
# 1. Start Flagsmith, Postgres, Prometheus, Grafana, FlagTrace API, ShopKart, Locust, UI, Annotator & Bot
make up

# 2. Bootstrap Flagsmith project/flags/webhook and seed sample incident states
make demo

# 3. Open the interfaces
# - FlagTrace Dashboard: http://localhost:3000
# - FlagTrace API Docs:  http://localhost:8080/docs
# - Flagsmith Console:   http://localhost:8000
# - Grafana:             http://localhost:3001
```

## Repository Layout

- `apps/api/` — Core Engine (FastAPI, SQLAlchemy 2, PostgreSQL 16 JSONB, APScheduler, NumPy Bayesian engine, Safe Revert Executor, Guarded Rollout Runner, Offline Simulator)
- `apps/ui/` — Next.js App Router dashboard (Incidents, Recovery Center 3-way diff, Timeline, Flag Explorer, Experiment Reliability Lens, Rollouts, Policy Validator, Markdown Postmortem)
- `apps/bot/` — Slack Bolt (Socket Mode) approval bot
- `apps/annotator/` — Grafana annotation marker service
- `apps/shopkart/` & `apps/loadgen/` — Deterministic demo app & Locust 40-user sticky load generator
- `apps/scenarios/cli/` — `flagtrace-scenarios` deterministic CLI & evaluation runner
- `sdk/python/flagtrace/` — Two-line Flagsmith SDK shim & ASGI middleware
- `deploy/{prometheus,grafana}/` — Provisioned Prometheus & Grafana datasource/dashboard
- `docs/` — [architecture.md](docs/architecture.md), [policy-reference.md](docs/policy-reference.md), [bring-your-own-service.md](docs/bring-your-own-service.md), [evaluation.md](docs/evaluation.md), [openapi.json](docs/openapi.json)

## Evaluation Summary

Every figure is explicitly labelled as **Simulation** or **Target** (see [docs/evaluation.md](docs/evaluation.md)):

| Metric | Type | Result | Notes |
| --- | --- | --- | --- |
| A/A false-alarm rate (200 trials, 40 rps) | Simulation | `0.00%` (0 / 200) | `P(worse) >= 0.99`, 3 consecutive looks |
| Large fault detection (0.4% -> 6.8%, 100 trials) | Simulation | `100.0%`, median `120 s` | Includes 30 s grace period |
| Smaller fault detection (0.4% -> 1.2%, 100 trials) | Simulation | `100.0%`, median `120 s` | Worst case `270 s` |
| Low-traffic safety (3 rps, 50 trials) | Simulation | `0.0%` alarms (`INCONCLUSIVE`) | Never fires below `min_samples = 1000` |
| Live Scenario 1 & conflict-block runs | Target | `<= 0.1%` A/A, `~120 s` detect | Verified via `flagtrace-scenarios` |

## Limitations & Roadmap

- **Instrumentation dependency**: Per-variation Bayesian comparison requires the `flagtrace` shim and Prometheus metrics; without them, teams fall back to before/after or `INCONCLUSIVE`.
- **Causality**: FlagTrace reports statistical evidence and heuristic suspect scores, never claiming causation.
- **Roadmap**: Environment drift & diff CLI, multi-service trace context propagation map.
