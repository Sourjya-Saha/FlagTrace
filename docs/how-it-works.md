# How FlagTrace Works

FlagTrace connects Flagsmith, Prometheus/OpenTelemetry, and human responders through four explicit stages:

1. **RECORD (`POST /hooks/flagsmith`, `POST /external-events`, Audit Reconcile)**
   - Verifies `X-Flagsmith-Signature` (HMAC-SHA256 hex digest). Invalid or malformed payloads are stored in `quarantine` and never processed.
   - Deduplicates via SHA-256 `dedupe_key` and records both `source_ts` and `received_at`. Missing fields stay `unknown`.
   - Captures canonicalized before/after snapshots (enabled, scalar value, multivariate weights, segment overrides) with `provenance` (`webhook_previous`, `rolling_snapshot`, `audit_history`, `unknown`) and `completeness` (`COMPLETE` vs `PARTIAL` via hash-chain check).

2. **UNDERSTAND (Prometheus Connector + Bayesian Evidence Engine + Suspect Ranking)**
   - Queries Prometheus per variation using allow-listed flag/variant labels. Empty or unreachable Prometheus yields `BLIND` (never treated as healthy).
   - Evaluates `P(error_rate_B > error_rate_A)` via seeded NumPy Beta(1, 1) draws. Requires `min_samples` (`1000`), `p_worse >= 0.99`, `rel_increase >= 25%`, `abs_increase >= 0.5pp`, and `3` consecutive agreeing looks (`30s` apart after `30s` grace).
   - Ranks concurrent flag changes and external deploys via the explainable 0–100 heuristic (`0.5*evidence + 0.3*proximity + 0.2*exposure`) and explicitly labels every verdict **"Causality not established"**.

3. **GUARD (Policy-as-Code + Guarded Rollout Runner)**
   - `flagtrace.yaml` defines `observe`, `notify`, `approve` (default), or `auto` modes per guardrail.
   - The Guarded Rollout Runner (`POST /rollouts`) applies stages (`[5, 20, 50]`) via the Flagsmith Admin API after 5 preflight checks, pausing automatically on guardrail breach or `INCONCLUSIVE`/`BLIND` telemetry.

4. **RECOVER (Authorised Approval + Conflict-Safe Restore + Verification)**
   - Approvers must be on `policy.approvers` (`403` otherwise) and within `approval_expiry` (`410` otherwise); every decision is audited.
   - Exact restore is offered only when the before-snapshot is `COMPLETE`. Before writing, FlagTrace checks live Flagsmith state against the post-change hash (`409` with 3-way diff on conflict), enforces idempotency keys and a 10-minute per-flag rate limit, restores via Admin API, and verifies both configuration hash and post-restore SLIs (`RESOLVED` or `ESCALATED`).
