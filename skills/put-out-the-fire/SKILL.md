---
name: put-out-the-fire
description: Token-efficient Flagsmith incident triage and human-gated rollback skill ("Put out the fire"). Uses Flagsmith CLI (--json + jq), FlagTrace guardrail evidence, and local code/git correlation to diagnose bad flag rollouts, rule out red herrings, check 3-way snapshot conflicts, pause at a hard human approval gate, execute rollback, and verify recovery.
---

# Put Out The Fire — Flagsmith Incident Triage & Safe Rollback

Use this skill whenever the user says **"Put out the fire"**, reports a production regression/error spike after a feature flag change, or asks to investigate and safely roll back a Flagsmith flag.

> **Hard Safety Rules**
> 1. **Never mutate Flagsmith without explicit human approval** in Step S4. Do not auto-approve, auto-revert, or silently pass `override_conflict=true`.
> 2. **Never pipe raw Flagsmith/FlagTrace JSON into context.** Every CLI or HTTP call MUST pass through `jq` filtering so each step stays under ~400 tokens.
> 3. **Never assert unverified causation.** Report FlagTrace's Bayesian `P(worse)` and suspect scores as statistical/heuristic evidence alongside observed code paths.

---

## Pre-Flight & Execution Modes

The bundled helper script handles compact `jq` extraction cleanly:

```bash
HELPER="skills/put-out-the-fire/scripts/triage_helper.sh"
```

Required environment variables (read from `.env` automatically by the helper if present, never echoed):
- **Mode A — Flagsmith + FlagTrace (Recommended):** `FLAGSMITH_URL`, `FLAGSMITH_ADMIN_TOKEN` (or `FLAGSMITH_API_KEY`), `FLAGSMITH_ENVIRONMENT_KEY`, `FLAGTRACE_API_URL`, `FLAGTRACE_API_KEY`.
- **Mode B — Standalone Flagsmith CLI (`flagsmith`):** Works even when FlagTrace Core API is offline using `flagsmith` CLI (`--api-url "${FLAGSMITH_URL%/}/api/v1"`) + `git`/`grep`.

---

## SOP: Step-by-Step Workflow

### Step S1 — Orient in <400 Tokens (Parallel Evidence Pull)

Run compact orientation first to list pending breaches (`AWAITING_OK` / open incidents) and compact live Flagsmith flags:

```bash
bash "$HELPER" orient
```

If FlagTrace is unavailable, use the standalone Flagsmith CLI (`--json` + `jq` compaction):

```bash
flagsmith --api-url "${FLAGSMITH_URL%/}/api/v1" flag list --json \
  | jq -c '[.[] | {name: .feature.name // .name, enabled, variants: ([.multivariate_feature_state_values[]? | {value: .multivariate_feature_option.value, pct: .percentage_allocation}])}]'
```

Identify:
- Target `run_id`, `incident_id`, `flag`, `env`, `actor`, `change_summary`, `evidence_summary`, and any `alternatives_summary` (concurrent changes).

---

### Step S2 — Code-Path & Blame Correlation (Root Cause vs Red Herrings)

Inspect how the suspect flag and any concurrent "red-herring" flags (e.g. `promo_banner`) are evaluated in application code, plus recent commits:

```bash
bash "$HELPER" blame <flag_name> [optional_red_herring_flag]
```

Confirm from actual source code + `git log`:
1. Exact **Code Path** (`file:line` where `<flag_name>` gates behavior).
2. **Fault Mechanism** (why the treatment variant raises 5xx / latency).
3. **Red-Herring Check** (why concurrent low-scoring changes like `promo_banner` only touch non-failing routes like `GET /storefront` instead of failing `POST /checkout`).

---

### Step S3 — 3-Way Snapshot & Conflict Check

Inspect FlagTrace's before-change, after-change, and live Flagsmith SHA-256 state hash + snapshot completeness:

```bash
bash "$HELPER" diff <incident_id>
```

Check two safety gates before proposing action:
- **Exact restore vs Disable:** Exact restore is allowed only when `exact_restore_allowed == true` (`before_snapshot.completeness == "COMPLETE"` and known provenance). Otherwise, only **disable flag** or **escalate** is safe.
- **Conflict status (`has_conflict`):** If Flagsmith drifted after the breach (`before`/`after` hash mismatch vs live Flagsmith), warn explicitly that `override_conflict=true` is required and cannot be assumed.

---

### Step S4 — HARD HUMAN APPROVAL GATE (Mandatory Pause)

Present a concise **4-bullet Triage Brief** to the user and **STOP**:

- **Code Path:** `<file:line — function / route>`
- **Fault Mechanism:** `<what fails in variant X>`
- **Blast Radius & Red Herrings:** `<traffic % / n samples / why concurrent flags are unrelated>`
- **Conflict & Safety:** `<COMPLETE|PARTIAL provenance; conflict YES/NO; exact restore vs disable>`
- **Proposed Action:** `run_id=<id>`, `strategy=<restore|disable>`, `approver=<email>`

Ask explicitly:
> **"Approve rolling back `<flag>` (`strategy=<restore|disable>`, run `#<id>`) as `<approver>`? (If conflict detected, confirm whether to override conflict.)"**

Do **not** proceed to S5 until the user explicitly confirms in their reply.

---

### Step S5 — Execute Approved Rollback

Once approved by the human:

- **Mode A (via FlagTrace guarded recovery — enforces allow-list, SHA-256 lock, idempotency):**
  ```bash
  bash "$HELPER" approve <run_id> <approver_email> <restore|disable> [override_conflict=false]
  ```
- **Mode B (Standalone Flagsmith CLI when FlagTrace is absent):**
  ```bash
  # Only after explicit human confirmation in S4:
  flagsmith --api-url "${FLAGSMITH_URL%/}/api/v1" flag disable <flag_name> --json | jq -c '{flag: .feature.name, enabled}'
  ```

---

### Step S6 — Verify Recovery & Audit Postmortem

Confirm **both** Flagsmith config state AND SLI health recover cleanly (never trust config write alone):

```bash
bash "$HELPER" verify <run_id> <incident_id>
```

- Poll up to ~120s (`verify_after: 90s` in policy) until `run.state == "RESOLVED"` and `recovery.health_verified == true`.
- Export the evidence-backed Markdown audit postmortem:
  ```bash
  bash "$HELPER" postmortem <incident_id>
  ```
- Report final verification status (config reverted, error rate delta before -> after, incident closed timestamp, and postmortem path/summary).
