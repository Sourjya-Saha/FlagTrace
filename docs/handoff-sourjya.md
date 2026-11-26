# Handoff Note for Sourjya (Platform & Experience)

The **Core Engine (`A1–A12`)** and frozen shared contracts are complete and pushed on `main` (`7bb1e1e`). You can start building `B1–B9` immediately against either **Prism mocks** or the **live Core API + Flagsmith + Prometheus stack**.

---

## 1. What Is Done (Core Engine & Contracts)

- **Core Engine API (`apps/api/`)**:
  - **F1 / F3 Change Collector & Timeline**: `POST /hooks/flagsmith` (HMAC-SHA256 verification via `X-Flagsmith-Signature`, dedupe, `quarantine` table), `POST /external-events`, `GET /events` (cursor paging), and Flagsmith project audit-log reconciliation (`/api/v1/projects/{id}/audit/`).
  - **F2 Provenance Snapshots**: SHA-256 hash-chained before/after snapshots (`COMPLETE` / `PARTIAL`, provenance `webhook_previous` / `rolling_snapshot` / `unknown`), supporting multivariate weights and Flagsmith segment overrides.
  - **F5 / F6 / F7 Evidence & Suspect Ranking**: Sanitized PromQL connector (with 2 timeout retries and `BLIND` detection), seeded NumPy Beta(1,1) `p_worse`, 3-consecutive-looks breach rule, `INCONCLUSIVE` on low samples/coverage, boolean 24h+baseline mode, threshold `p95_latency`, and 0–100 heuristic suspect ranking.
  - **F8 / F9 Policy & State Machine**: `flagtrace.yaml` validation, `POST /policy/validate`, `POST /policy/dry-run`, `GET /policy`, `GET /guardrails`, APScheduler loop (or standalone `python -m flagtrace_api.worker`), persisted `state_transitions`.
  - **F10 / F11 / F12 Approvals, Safe Revert & Verification**: Allow-list (`403`), expiry (`410`), `409` optimistic hash-conflict 3-way diff, idempotency key, 10-min per-flag rate limit, Flagsmith restore (base + segment overrides), and post-restore config + health verification (`RESOLVED` / `ESCALATED`).
  - **F14 / F16 / F17 / F18**: `GET /export/postmortem/{id}`, `GET /export/audit`, `POST /preflight`, `POST /rollouts` (`/pause`, `/resume`, `/abort`), `GET /experiments`, `GET /flags/{flag}/reliability`, `GET /flags/{flag}/history`, `GET /flags`, `GET /series`, and Grafana Explore deep links (`grafana_url`).
- **Frozen Contract & Docs**:
  - `docs/openapi.json` (31 paths, CI-checked for freshness)
  - `flagtrace.yaml`, `.env.example`, `docs/architecture.md`, `docs/decisions.md`, `docs/policy-reference.md`, `docs/how-it-works.md`, `docs/versions.md`, `docs/spike-notes.md`
- **Database, Demo Seeder & Simulator**:
  - PostgreSQL 16 schema + Alembic migration `apps/api/alembic/versions/0001_initial_schema.py`
  - `scripts/seed_demo.py` (`make seed`) populating `AWAITING_OK`, `HEALTHY`, `INCONCLUSIVE`, conflict-blocked, `RESOLVED`, `ESCALATED`, and a `PAUSED` rollout
  - Offline A/A + fault simulator (`make eval`, results in `docs/evaluation.md`)
  - **Verification**: `28/28` pytest tests passing, `ruff` clean, live Flagsmith webhook + base/segment-override round-trip verified, live PromQL syntax verified.

---

## 2. Quick Start for Your Side

**Option A — Mock-first (UI / Slack bot / Annotator):**
```bash
npx @stoplight/prism-cli mock docs/openapi.json -p 4010
```

**Option B — Real Core API + Seeded Data:**
```bash
docker compose up -d --build flagtrace-postgres prometheus flagtrace-api
make seed   # populates every incident/run/conflict/rollout state
# API + Swagger docs: http://localhost:8080/docs
```

**Important Contract Notes (Already Handled by Core API):**
- **Auth header**: Send `X-FlagTrace-Key: dev-flagtrace-api-key` (or `X-API-Key`) on operator POST routes (`/external-events`, `/runs/{id}/*`, `/rollouts*`).
- **Slack polling**: `GET /runs?state=awaiting_approval&notified=false` (accepts both `awaiting_approval` and `AWAITING_OK`) already returns `change_summary`, `restore_preview`, `evidence_summary`, `alternatives_summary`, `approval_expires_at`, `attribution_coverage`, and `grafana_url`.
- **Flagsmith webhook URL in Docker Compose**: Point Flagsmith's webhook to `http://flagtrace-api.local:8080/hooks/flagsmith` with secret `dev-webhook-secret` (`docker-compose.yml` already sets the `flagtrace-api.local` alias and `SSRF_ALLOWED_HOSTS` so Flagsmith accepts it).

---

## 3. What Is Left

### Your Half (Platform & Experience — `B1–B9`)
- [ ] **B1 — Compose & Seeding**: Add `grafana`, `shopkart`, `loadgen`, `annotator`, `bot`, `ui` services to `docker-compose.yml`; add `deploy/grafana/` datasource/dashboard/annotations provisioning; write `scripts/bootstrap_flagsmith.py` (auto-creates org/project/envs/flags/webhook/API keys); add `make demo`.
- [ ] **B2 — Demo App & Load**: Build `apps/shopkart/` (FastAPI with sticky visitor cookie + `BUG_RATE` fault injection) and `apps/loadgen/` (Locust 40-user sticky traffic).
- [ ] **B3 — Flag-Aware Shim (F4)**: Build `sdk/python/flagtrace/` (`instrument()`, `FlagTraceMiddleware`, `http_requests_total`, `http_request_duration_seconds_bucket`, `flagtrace_attribution_total`, OTel span/log attributes).
- [ ] **B4 — Grafana Annotator & CI Hook (F3)**: Build `apps/annotator/` (polls `/events`, posts Grafana annotations) and `ci/post_deploy.sh`.
- [ ] **B5 — Slack Bot (F10 UI)**: Build `apps/bot/` (Socket Mode async Bolt app, Block Kit cards, Approve/Dismiss/Confirm-conflict handlers).
- [ ] **B6 — Next.js Dashboard (F13, F17, F18)**: Build `apps/ui/` (`/`, `/incidents/[id]`, Recovery Center 3-way diff, `/timeline`, `/flags/[flag]`, `/experiments`, `/rollouts`, `/policy`).
- [ ] **B7 — Postmortem Export UI (F14)**: Download/Copy Markdown view + `vitest` snapshot test (backend `GET /export/postmortem/{id}` is ready).
- [ ] **B8 — Scenario CLI (F15)**: Build `apps/scenarios/cli/` (`flagtrace-scenarios run` for scenarios 1–5 + `eval` wrapper calling `flagtrace_api.simulator`).
- [ ] **B9 — Frontend CI, Guide & Demo Video**: Add `tsc`/`vitest` jobs to `.github/workflows/ci.yml`, write the bring-your-own-service guide, capture screenshots, verify clean-machine `make up && make demo`, and record the `<3 min` demo video.

### Joint Post-Integration (After `B1–B3` + `B8` Exist)
- [ ] Verify live `ShopKart` + `Shim` + `Prometheus` end-to-end Scenarios 1–4.
- [ ] Fill the **Live Measurement** rows in `docs/evaluation.md` (200-trial live A/A, 20 Scenario 1 timing runs, 50 webhook latencies, 20 live restore runs).
- [ ] Replace `@sourjya` placeholder in `.github/CODEOWNERS` with your GitHub handle.
