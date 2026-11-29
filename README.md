![FlagTrace Landing Page](docs/Screenshot%202026-11-29%20153044.png)

# FlagTrace

**Record. Understand. Guard. Recover.**

FlagTrace is an open-source, self-hosted reliability control plane for **Flagsmith**. Feature flags let engineering teams change production behavior without deploying code; FlagTrace makes every flag change observable, isolates per-variation regressions with sequential Bayesian statistics, blocks unsafe rollbacks via SHA-256 snapshot conflict checks, pairs human-gated recovery with an AI triage and sandbox-fix sidecar, and verifies that live service health actually recovered.


Demo Video Link - https://youtu.be/xEHFBTEHsLQ
---

## Table of Contents

1. [The Problem FlagTrace Solves](#the-problem-flagtrace-solves)
2. [System Architecture](#system-architecture)
3. [Toggle Wars Multi-Track Coverage](#toggle-wars-multi-track-coverage)
4. [Quickstart and Commands](#quickstart-and-commands)
5. [Testing on Your Own Application (Bring Your Own Service)](#testing-on-your-own-application-bring-your-own-service)
6. [Real Incident Case Study: `new_checkout` v2 Regression](#real-incident-case-study-new_checkout-v2-regression)
7. [Complete Live Walkthrough (All 31 Screenshots)](#complete-live-walkthrough-all-31-screenshots)
8. [Evaluation and Test Results](#evaluation-and-test-results)
9. [Repository Layout](#repository-layout)
10. [Limitations and Roadmap](#limitations-and-roadmap)

---

## The Problem FlagTrace Solves

At 2 AM, checkout error rates spike while deployment logs show zero code releases. A teammate shifted a Flagsmith multivariate split (`new_checkout` `v2` from `0%` to `50%`), but:

1. **Flag changes are invisible to observability tooling:** Audit logs live in Flagsmith while metrics live in Prometheus and Grafana.
2. **Aggregate metrics hide variation-level regressions:** When `v2` fails at `7%` on `50%` of traffic, total error rate looks like a minor `3.5%` bump instead of an isolated `v2` failure.
3. **Manual rollbacks are lossy and unsafe:** Turning a flag off discards multivariate weights and segment overrides, can overwrite a teammate's newer edit, and never verifies that live error rates returned to baseline.

FlagTrace sits between **Flagsmith** and **Prometheus/Grafana**:

- **Record:** Verified webhooks + 30-second audit-log reconciliation + SHA-256 provenance snapshots (`COMPLETE`, `PARTIAL`, `UNKNOWN`) + unified timeline with CI/CD deploys + 2-line Python SDK shim.
- **Understand:** Sequential-safe Bayesian comparison (`P(worse) >= 0.99` across 3 consecutive looks, `min_samples = 1000`), first-class `INCONCLUSIVE` and `BLIND` states, and heuristic suspect ranking (`0-100`) that filters harmless concurrent changes while stating `"Causality not established"`.
- **Guard:** Policy-as-code (`flagtrace.yaml`), allow-listed human approvals (`403` enforcement, `15m` expiry), 10-minute recovery rate limit (`429`), Guarded Rollout Runner (`5% -> 20% -> 50%`), Experiment Reliability Lens, and a read-only Flagsmith Copilot.
- **Recover:** Optimistic SHA-256 conflict detection (`409 Conflict` with 3-Way Diff), Flagsmith Admin API restore, automated config hash + 90-second post-revert health verification (`RESOLVED` vs `ESCALATED`), and Markdown postmortem export.

---

## System Architecture

```mermaid
flowchart LR
  subgraph Storefront_and_Telemetry["Track 03: Live Storefront & Flag-Attributed Telemetry"]
    STORE["Atelier Storefront (Next.js :3002)"] -->|Checkout API| APP["Checkout Backend + 2-Line Shim (FastAPI :8081)"]
    LOAD["Locust Loadgen"] -->|Traffic| APP
    APP -->|Per-Variant Metrics| PROM["Prometheus :9090"]
  end

  subgraph Core_Control_Plane["Track 03: FlagTrace Reliability Control Plane"]
    FS["Self-Hosted Flagsmith :8000"] -->|Webhooks + Audit Poll| COL["Change Collector + SHA-256 Snapshotter"]
    CI["CI/CD Deploys (/external-events)"] --> COL
    COL --> PG[("PostgreSQL 16 :5433")]
    PROM --> ENG["Bayesian Evidence & Guardrail Engine :8080"]
    PG --> ENG
    COL -->|Flag & Deploy Events| ANN["Grafana Annotator"]
    ANN -->|Annotations| GRAF["Grafana :3001"]
    ENG -->|Awaiting Approval| BOT["Slack Socket Mode Bot (#incidents)"]
    ENG -->|REST API| UI["Next.js Game HUD Dashboard :3000"]
    BOT -->|Approve Revert| REV["Conflict-Checked Revert + 90s Verifier"]
    UI -->|Approve Revert| REV
    REV -->|Admin API PUT| FS
  end

  subgraph Track02_AI_Agents["Track 02: AI Agents & Autonomous Sandbox Fixer"]
    UI -->|NL Prompt| COP["Flagsmith Copilot (NL -> Plan -> Human Gate)"]
    COP -->|Read-Only Eval / Approved Exec| FS
    ENG -->|Read-Only Incident Context| TRI["AI Triage Sidecar (Nemotron + git/code)"]
    TRI -->|2 AM Triage Brief| ENG
    TRI -->|Reproduce 500 + Patch| SBX["Isolated /tmp Sandbox Fixer (pytest)"]
    SBX -->|Verified Unified Diff + Allow-Listed Gate| UI
  end

  subgraph Track04_Agent_Skill["Track 04: Portable Agent Skill"]
    SKL["skills/put-out-the-fire (Flagsmith CLI + jq + git)"] -->|Compact Blame & 3-Way Hash Diff| ENG
    SKL -->|Read-Only CLI Queries| FS
  end
```

---

## Toggle Wars Multi-Track Coverage

- **Track 03 — Build on Open Source Flagsmith (Core Platform):** Self-hosted Flagsmith in Docker Compose, live Next.js + FastAPI checkout storefront (`Atelier Store`, `:3002` / `:8081`), two-line Python SDK shim (`instrument()`), provenance-aware SHA-256 snapshots, sequential Bayesian guardrail engine (`P(worse) >= 0.99` over 3 consecutive looks after a 30s grace period), 3-way conflict-checked restore, 90-second post-revert health verification, Grafana annotations (`:3001`), and Slack Socket Mode approval workflow (`#incidents`).
- **Track 02 — AI Agents and Feature Flags (`apps/agent/`):**
  - **Flagsmith Copilot (`copilot.py`):** Evaluates live Flagsmith state in plain English with zero writes (`ZERO WRITES · SAFE READ`), and turns mutation prompts (such as enabling `promo_banner` in production) into gated execution plans (`REQUIRES HUMAN APPROVAL`) that wait for an allow-listed human to click **Approve & Execute in Flagsmith**.
  - **Read-Only AI Triage Sidecar (`triager.py`, `code_analyzer.py`, `flagsmith_reader.py`):** Strictly read-only agent (zero Flagsmith write permissions) powered by NVIDIA Nemotron (`nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` with deterministic fallback) + Flagsmith Admin API read-only context + `git`/code correlation to pinpoint the regression (`payment_processor.py`) and rule out red herrings (`promo_banner`).
  - **Isolated `/tmp` Sandbox Fixer (`sandbox_fixer.py`):** Clones the backend into an isolated `/tmp` sandbox, reproduces the live `HTTP 500 TypeError`, generates a null-safe patch, proves `HTTP 200` + `pytest` pass, and surfaces `BEFORE`, `AFTER`, and `PROPOSED UNIFIED DIFF` in the UI under an allow-listed human gate (**Approve Fix Patch**).
- **Track 04 — Flagsmith Agent Skills (`skills/put-out-the-fire/`):** Portable `SKILL.md` and `scripts/triage_helper.sh` packaging the incident workflow for coding agents using Flagsmith CLI (`--json` + `jq` compaction under 400 tokens per step), `git`/`grep` blame correlation (`blame`), 3-way snapshot hash inspection (`diff`), and a mandatory human approval gate.

---

## Quickstart and Commands

### Prerequisites

- Docker Desktop (running)
- Python 3.12+ (or `uv`)
- Git Bash and `jq` (for running the Track 04 Agent Skill helper on Windows)

### 1. Start the Full Stack

```powershell
cd "your-disk-location"
docker compose up -d --build --remove-orphans
```

### 2. Bootstrap Flagsmith (Project, Environments, Flags, Webhook, Keys)

```powershell
python scripts\bootstrap_flagsmith.py
```

Restart the dependent application services so they pick up any newly generated `.env` keys:

```powershell
docker compose up -d --build checkout-backend checkout-frontend loadgen ui annotator bot agent flagtrace-api grafana
```

### 3. Service Endpoints

| Service | URL | Purpose |
| :--- | :--- | :--- |
| FlagTrace Landing & Dashboard | `http://localhost:3000` | Pixel toggle entry, Dashboard, Incidents, Timeline, Flag Explorer, Rollouts, Policy |
| Atelier Storefront | `http://localhost:3002` | Live Next.js + FastAPI e-commerce checkout app controlled by Flagsmith |
| Checkout Backend API | `http://localhost:8081` | FastAPI backend instrumented with the FlagTrace Python SDK shim (`/metrics`) |
| Flagsmith Console | `http://localhost:8000` | Self-hosted Flagsmith flag management (`admin@flagtrace.local`) |
| FlagTrace Core API & OpenAPI | `http://localhost:8080/docs` | FastAPI guardrail engine, snapshots, approvals, and recovery endpoints |
| Grafana | `http://localhost:3001` | Provisioned `FlagTrace - ShopKart Reliability` dashboard with variation curves |
| Prometheus | `http://localhost:9090` | Raw `http_requests_total`, latency histograms, and `flagtrace_attribution_total` |

### 4. Run the Track 04 Flagsmith Agent Skill (Git Bash)

```bash
cd "your-disk-location"
head -n 30 skills/put-out-the-fire/SKILL.md
bash skills/put-out-the-fire/scripts/triage_helper.sh blame new_checkout promo_banner
bash skills/put-out-the-fire/scripts/triage_helper.sh diff 1 | jq '{incident_id, status, has_conflict, before_hash: .before.hash, after_hash: .after.hash}'
```

---

## Testing on Your Own Application (Bring Your Own Service)

FlagTrace is **language-agnostic** and is not tied to Atelier Store (`checkout-service`). Its core guardrail engine (`apps/api`) reads Prometheus metrics, Flagsmith webhooks/API, and Git — so **any** application (Python, Node.js, Go, Java, Rust) can connect to FlagTrace (see [docs/bring-your-own-service.md](docs/bring-your-own-service.md)).

### Option A: Python Applications (FastAPI / Starlette)

1. **Install the FlagTrace Python SDK shim:**
   ```bash
   pip install -e sdk/python
   ```
2. **Wrap your Flagsmith client and add the ASGI middleware:**
   ```python
   from fastapi import FastAPI
   from flagsmith import Flagsmith
   from flagtrace import FlagTraceMiddleware, instrument

   fs = instrument(
       Flagsmith(environment_key=KEY, enable_local_evaluation=True),
       watch=["my_flag_*"],  # allow-listed to keep Prometheus cardinality bounded
   )

   app = FastAPI()
   app.add_middleware(FlagTraceMiddleware, service="my-service")
   ```
3. **Expose `/metrics`** (`prometheus_client.generate_latest()`), add your service to `deploy/prometheus/prometheus.yml`, and add a guardrail rule in `flagtrace.yaml` (Steps 1–2 of Option B below).

### Option B: Node.js, Go, Java, or Any Other Application

1. **Emit the FlagTrace Prometheus counter on your `/metrics` endpoint** with labels `service`, `status`, `flag`, and `variant` (zero changes to FlagTrace required). Example in **Node.js (Express + `prom-client`)**:
   ```js
   const client = require("prom-client");
   const httpRequestsTotal = new client.Counter({
     name: "http_requests_total",
     help: "Total HTTP requests attributed to Flagsmith flags",
     labelNames: ["service", "status", "flag", "variant"],
   });

   app.post("/checkout", async (req, res) => {
     const flags = await flagsmith.getIdentityFlags(req.userId);
     const variant = flags.getFeatureValue("new_checkout") || "v1";
     // ... handle request and set res.statusCode ...
     httpRequestsTotal.inc({
       service: "my-node-app",
       status: String(res.statusCode),
       flag: "new_checkout",
       variant,
     });
   });
   ```
2. **Add a Prometheus scrape target** in `deploy/prometheus/prometheus.yml` (use `host.docker.internal:<PORT>` if your app runs on the host outside Docker):
   ```yaml
     - job_name: my-service
       static_configs:
         - targets: ["host.docker.internal:8001"]
   ```
3. **Add a guardrail rule in `flagtrace.yaml`** with `service="my-service"` and `flags: ["my_flag_*"]`, then restart Prometheus and `flagtrace-api`:
   ```bash
   docker compose up -d --build prometheus flagtrace-api
   ```

Once connected, **Bayesian regression detection, Flagsmith SHA-256 snapshots, Slack `#incidents` and UI human-gated rollbacks, 3-way conflict checks, 90-second health verification, Flagsmith Copilot, AI Triage, and the Track 4 `put-out-the-fire` skill** all work automatically on your application. *(Note: the automated `/tmp` sandbox `pytest` fixer in `sandbox_fixer.py` currently targets Python `pytest` repositories.)*

---

## Real Incident Case Study: `new_checkout` v2 Regression

All screenshots and metrics below come from our live end-to-end execution on November 29, 2026:

1. **Baseline (`v1 = 100%`, `v2 = 0%`):** Guest checkouts on Atelier Store (`http://localhost:3002`) succeed with `HTTP 200 Payment Authorized`. Grafana shows `v1` p95 latency at `~4.8 ms`, request rate at `~125 req/s`, and `100%` attribution coverage, while FlagTrace starts at `TOTAL INCIDENTS: 0`.
2. **Flagsmith Copilot and Harmless Flag (`promo_banner`):** Asking Flagsmith Copilot *"Which flags does guest-demo-1 see?"* executes immediately with `ZERO WRITES · SAFE READ`. Asking *"Enable promo_banner in production"* stops at an amber `REQUIRES HUMAN APPROVAL` gate until clicked (`Approve & Execute in Flagsmith`). Applying `SUMMER20` on Atelier Store succeeds cleanly, and FlagTrace creates `0` false-alarm incidents.
3. **Buggy Rollout (`new_checkout` `v2 = 50%`):** Splitting `new_checkout` to `50%` `v2` in Flagsmith introduces a real null-dereference bug on guest checkouts (`HTTP 500 TypeError: 'NoneType' object is not subscriptable` in `apps/checkout-service/backend/checkout_backend/payment_processor.py`, `_resolve_currency_symbol_v2`).
4. **Isolation & Sequential Bayesian Detection:** Grafana (`http://localhost:3001`) isolates the `~7%` `HTTP 500` spike and `487.5 ms` p95 latency exclusively to `v2` while `v1` stays at `0.00%` errors and `4.8 ms`. After a 30-second grace period and 3 consecutive agreeing looks (`P(v2 worse) = 1.000`, `n = 7,024`), FlagTrace opens Incident `#1` (`AWAITING_OK`), ranks `new_checkout` at the top, and rules out `promo_banner` as a red herring.
5. **Slack 2 AM Brief, Sandbox Fix Diff, and Human Revert:** Slack `#incidents` receives both the Guardrail Breach card and the read-only NVIDIA Nemotron 2 AM Triage Brief (`READ-ONLY AGENT`). Inside Incident `#1`, the agent clones the backend into `/tmp`, reproduces the `HTTP 500`, generates a null-safe patch, proves `HTTP 200` + `pytest` pass (`SANDBOX PYTEST PASSED`), and awaits `Approve Fix Patch`. Clicking `Approve revert` in Slack restores Flagsmith to `100% v1` in under 2 seconds with SHA-256 snapshot conflict checks, and Atelier Store guest checkouts immediately recover to `HTTP 200 Payment Authorized`.
6. **Track 04 Agent Skill & Verified `RESOLVED` Postmortem:** During the 90-second post-revert verification window, `skills/put-out-the-fire/scripts/triage_helper.sh` runs `jq`-compacted `blame` and 3-way `diff` checks (`before_hash: 83ea2219bc10`, `after_hash: c261426ed353`) — totaling **1,490 tokens** (`tiktoken cl100k_base`) across the full 3-command demo run (`34` tokens for the `jq`-compacted `diff 1` output). FlagTrace confirms `0.00%` live errors over 90 seconds, marks Incident `#1` `RESOLVED`, and exports the Markdown postmortem including the sandbox patch diff.

---

## Complete Live Walkthrough (All 31 Screenshots)

### Phase 1: Landing Page, Control Plane, Storefront Baseline, and Grafana

| Landing Page (`localhost:3000`) | Reliability Dashboard Baseline |
| :---: | :---: |
| ![FlagTrace Landing Page](docs/Screenshot%202026-11-29%20153044.png) | ![Reliability Dashboard Baseline](docs/Screenshot%202026-11-29%20153052.png) |

| Grafana Baseline (`v1` 4.8ms, 100% Attribution) | Atelier Storefront (`v1` Guest Checkout) |
| :---: | :---: |
| ![Grafana Baseline](docs/Screenshot%202026-11-29%20153240.png) | ![Atelier Storefront Checkout](docs/Screenshot%202026-11-29%20153247.png) |

| Guest Checkout `HTTP 200` Payment Authorized | Flagsmith Copilot Read-Only Query (`ZERO WRITES`) |
| :---: | :---: |
| ![Guest Checkout Payment Authorized](docs/Screenshot%202026-11-29%20153817.png) | ![Flagsmith Copilot Read Query](docs/Screenshot%202026-11-29%20153847.png) |

### Phase 2: Human-Gated Harmless Flag (`promo_banner`), `v2` Rollout, and `HTTP 500` Crash

| Flagsmith Copilot Human Approval Gate | `SUMMER20` Promo Banner Live on Storefront |
| :---: | :---: |
| ![Copilot Human Approval Gate](docs/Screenshot%202026-11-29%20154247.png) | ![SUMMER20 Promo Banner Live](docs/Screenshot%202026-11-29%20154305.png) |

| Flagsmith `new_checkout` Multivariate Split (`v2 = 50%`) | `v2` Checkout `HTTP 500 TypeError` Reproduction |
| :---: | :---: |
| ![Flagsmith Split 50 50](docs/Screenshot%202026-11-29%20154326.png) | ![Checkout v2 HTTP 500 TypeError](docs/Screenshot%202026-11-29%20154358.png) |

| Grafana Isolating `v2` Error & Latency Spike | Dashboard Detecting Regression |
| :---: | :---: |
| ![Grafana v2 Spike](docs/Screenshot%202026-11-29%20154414.png) | ![Dashboard Regression Detected](docs/Screenshot%202026-11-29%20154420.png) |

| Unified Timeline (`FLAG_UPDATED` + `COMPLETE` Snapshots) | Flag Explorer SHA-256 Hash Chain |
| :---: | :---: |
| ![Unified Timeline](docs/Screenshot%202026-11-29%20154503.png) | ![Flag Explorer Snapshots](docs/Screenshot%202026-11-29%20154604.png) |

### Phase 3: Sequential Bayesian Breach, Slack Cards, Conflict Detection, and AI Triage

| Incident `#1` `AWAITING OK` + Copilot View | Incident `#1` Telemetry Chart (`v1` vs `v2`) |
| :---: | :---: |
| ![Incident 1 Awaiting OK](docs/Screenshot%202026-11-29%20154616.png) | ![Incident 1 Chart](docs/Screenshot%202026-11-29%20154625.png) |

| Statistical Evidence (`P(worse) = 1.000`) & Suspects | 3-Way Recovery Diff & Conflict Check |
| :---: | :---: |
| ![Statistical Evidence and Suspects](docs/Screenshot%202026-11-29%20154657.png) | ![3-Way Recovery Diff](docs/Screenshot%202026-11-29%20154724.png) |

| Slack `#incidents` Guardrail Breach Card | Slack `#incidents` AI Triage Brief + Recovery |
| :---: | :---: |
| ![Slack Guardrail Breach Card](docs/Screenshot%202026-11-29%20155007.png) | ![Slack AI Triage Brief](docs/Screenshot%202026-11-29%20155114.png) |

| Conflict Override & Human Approval Gate | Incident `#1` Post-Revert Curve Dropping to `0%` |
| :---: | :---: |
| ![Conflict Override Gate](docs/Screenshot%202026-11-29%20155232.png) | ![Post-Revert Curve Dropping to 0](docs/Screenshot%202026-11-29%20155253.png) |

### Phase 4: Storefront Recovery, Track 04 Skill, Sandbox Fix Diff, and Verified `RESOLVED`

| Storefront Recovered to `v1` (`HTTP 200`) | Grafana Post-Revert Recovery (`v2` Errors Cleared) |
| :---: | :---: |
| ![Storefront Recovered to v1](docs/Screenshot%202026-11-29%20155317.png) | ![Grafana Post-Revert Recovery](docs/Screenshot%202026-11-29%20155755.png) |

| Track 04 `put-out-the-fire` Skill Execution (Git Bash) | `triage_helper.sh` `jq` Diff & Code Correlation |
| :---: | :---: |
| ![Track 04 Skill Execution](docs/Screenshot%202026-11-29%20160235.png) | ![Track 04 jq Diff Output](docs/Screenshot%202026-11-29%20160253.png) |

| Autonomous Sandbox Fix Proposal & Unified Diff (`APPROVED_APPLIED`) | Sandbox Fix Approval & `SANDBOX PYTEST PASSED` |
| :---: | :---: |
| ![Autonomous Sandbox Fix Proposal and Unified Diff](docs/Screenshot%202026-11-29%20161123.png) | ![Sandbox Fix Pytest Passed](docs/Screenshot%202026-11-29%20160515.png) |

| Incident `#1` `RESOLVED` + Clean Approval Gate | Flagsmith State Verified Restored (`100% v1`) |
| :---: | :---: |
| ![Incident 1 Resolved](docs/Screenshot%202026-11-29%20160523.png) | ![Flagsmith State Restored](docs/Screenshot%202026-11-29%20161018.png) |

| Exported Postmortem & Timeline Verification |
| :---: |
| ![Postmortem and Timeline Verification](docs/Screenshot%202026-11-29%20161059.png) |

---

## Evaluation and Test Results

Every figure below is explicitly labelled as **Unit/Component Test** or **Live Measurement**:

| Metric / Suite | Type | Observed Result | Notes |
| :--- | :--- | :--- | :--- |
| Backend Core Engine (`apps/api`) | Unit/Integration Test | `28 / 28` passed | Covers collector, snapshots, Bayesian engine, state machine, conflict, recovery |
| Frontend UI (`apps/ui`) | Typecheck + Vitest | `tsc` clean, `7 / 7` passed | Covers `StateBadge`, `EvidencePanel`, `RecoveryDiff`, `TriagePanel`, `toMarkdown` |
| Live `v1` baseline & `promo_banner` (`SUMMER20`) | Live Measurement | `0` incidents, `0.00%` errors | `~4.8 ms` p95, `~125 req/s`, `100.0%` flag attribution coverage; zero false alarms |
| Live `new_checkout` `v2 = 50%` regression | Live Measurement | `7.2%` vs `0.0%`, `P(worse) = 1.000` | `HTTP 500 TypeError` on guest checkout; `487.5 ms` vs `4.8 ms` p95 (`n = 7,024`, 3 looks) |
| Live AI Triage & `/tmp` Sandbox Fix | Live Measurement | `SANDBOX PYTEST PASSED` | Pinpointed `payment_processor.py`, ruled out `promo_banner`, verified null-safe patch (`0.45 s`) |
| Live Slack Revert & 90 s Verification | Live Measurement | `RESOLVED` (`0.00%` post-revert) | Restored `100% v1` (`83ea2219bc10`), verified config hash + `90 s` health, exported `.md` |
| Track 04 `put-out-the-fire` Demo Run | Live Measurement | `1,490` tokens (`cl100k_base`) | Full 3-command demo output (`5,522` chars); `jq`-compacted `diff 1` output is `34` tokens |

---

## Repository Layout

- `apps/api/` — Core Engine (FastAPI, SQLAlchemy 2, PostgreSQL 16 JSONB, APScheduler, NumPy Bayesian engine, Safe Revert Executor, Guarded Rollout Runner, Offline Simulator)
- `apps/ui/` — Next.js App Router dashboard (Landing page, Reliability Dashboard, Flagsmith Copilot, Incident Detail + Recovery Center 3-way diff, AI Triage & Sandbox Fix Panel, Timeline, Flag Explorer, Experiment Reliability Lens, Rollouts, Policy Validator, Markdown Postmortem)
- `apps/bot/` — Slack Bolt (Socket Mode) approval bot & AI triage card notifier
- `apps/agent/` — Track 02 read-only AI Triage & Sandbox Fix Sidecar (zero Flagsmith write permissions)
- `skills/put-out-the-fire/` — Track 04 Flagsmith Agent Skill (`SKILL.md` + `scripts/triage_helper.sh` with `jq` compaction)
- `apps/annotator/` — Grafana annotation marker service
- `apps/checkout-service/` & `apps/loadgen/` — Live Next.js (`:3002`) + FastAPI (`:8081`) Atelier Storefront & Checkout + Locust sticky traffic generator
- `apps/scenarios/cli/` — `flagtrace-scenarios` deterministic CLI & evaluation runner
- `sdk/python/flagtrace/` — Two-line Flagsmith SDK shim & ASGI middleware
- `deploy/{prometheus,grafana}/` — Provisioned Prometheus & Grafana datasource/dashboard
- `docs/` — [architecture.md](docs/architecture.md), [policy-reference.md](docs/policy-reference.md), [bring-your-own-service.md](docs/bring-your-own-service.md), [evaluation.md](docs/evaluation.md), [openapi.json](docs/openapi.json), and all 32 live screenshots

---

## Limitations and Roadmap

- **Instrumentation dependency:** Per-variation Bayesian comparison requires the `flagtrace` shim and Prometheus metrics; without them, FlagTrace marks telemetry `INCONCLUSIVE` or `BLIND` rather than guessing.
- **Causality:** FlagTrace reports sequential statistical evidence and heuristic suspect scores, always stating `"Causality not established"`.
- **Roadmap:** Environment drift and diff CLI, multi-service OpenTelemetry context propagation map, and automated PR opening for approved sandbox fix patches.
