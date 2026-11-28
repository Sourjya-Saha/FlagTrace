#!/usr/bin/env bash
# Token-efficient helper for the Flagsmith "Put out the fire" skill.
# Compresses FlagTrace + Flagsmith CLI/API payloads with jq so every step stays <~400 tokens.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"

# Ensure ~/.local/bin is searched for flagsmith CLI
export PATH="$HOME/.local/bin:$PATH"

# Load gitignored .env if present (without printing any secrets)
if [[ -f "$REPO_ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$REPO_ROOT/.env"
  set +a
fi

FLAGTRACE_API_URL="${FLAGTRACE_API_URL:-http://localhost:8080}"
FLAGTRACE_API_KEY="${FLAGTRACE_API_KEY:-dev-flagtrace-api-key}"
FLAGSMITH_URL="${FLAGSMITH_URL:-http://localhost:8000}"
FLAGSMITH_TOKEN="${FLAGSMITH_ADMIN_TOKEN:-${FLAGSMITH_ADMIN_API_KEY:-${FLAGSMITH_API_KEY:-}}}"
FLAGSMITH_PROJECT_ID="${FLAGSMITH_PROJECT_ID:-1}"

cmd="${1:-help}"
shift || true

_ft_get() {
  local path="$1"
  curl -fsS -H "X-FlagTrace-Key: $FLAGTRACE_API_KEY" "${FLAGTRACE_API_URL%/}${path}"
}

_ft_post() {
  local path="$1"
  local body="$2"
  curl -sS -w "\nHTTP_STATUS:%{http_code}" \
    -X POST \
    -H "Content-Type: application/json" \
    -H "X-FlagTrace-Key: $FLAGTRACE_API_KEY" \
    -d "$body" \
    "${FLAGTRACE_API_URL%/}${path}"
}

_fs_compact_flags() {
  # Prefer native Flagsmith CLI when installed and env key or api token works; fall back to read-only REST GET.
  if command -v flagsmith >/dev/null 2>&1 && [[ -n "${FLAGSMITH_ENVIRONMENT_KEY:-}" || -f "$REPO_ROOT/flagsmith.json" ]]; then
    local out
    if out="$(FLAGSMITH_API_KEY="${FLAGSMITH_TOKEN}" FLAGSMITH_ENVIRONMENT_KEY="${FLAGSMITH_ENVIRONMENT_KEY:-}" \
      flagsmith --api-url "${FLAGSMITH_URL%/}/api/v1" flag list --json 2>/dev/null)"; then
      printf '%s\n' "$out" | jq -c '
        (if type == "object" and has("results") then .results else . end)
        | [.[] | {
            name: (.feature.name // .name),
            enabled: .enabled,
            variants: ([.multivariate_feature_state_values[]? | {
              value: .multivariate_feature_option.value,
              pct: .percentage_allocation
            }])
          }]
      '
      return 0
    fi
  fi

  if [[ -n "$FLAGSMITH_TOKEN" ]]; then
    local auth_hdr
    if [[ "$FLAGSMITH_TOKEN" == Api-Key* || "$FLAGSMITH_TOKEN" == Token* || "$FLAGSMITH_TOKEN" == Bearer* ]]; then
      auth_hdr="$FLAGSMITH_TOKEN"
    else
      auth_hdr="Api-Key $FLAGSMITH_TOKEN"
    fi
    curl -fsS -H "Authorization: $auth_hdr" \
      "${FLAGSMITH_URL%/}/api/v1/projects/${FLAGSMITH_PROJECT_ID}/features/" 2>/dev/null \
      | jq -c '(if type == "object" and has("results") then .results else . end) | [.[] | {id, name, type, default_enabled}]' \
      || echo '[]'
    return 0
  fi

  echo '[]'
}

case "$cmd" in
  orient)
    runs_json="[]"
    if runs_raw="$(_ft_get "/runs?state=AWAITING_OK&limit=10" 2>/dev/null)"; then
      runs_json="$(printf '%s\n' "$runs_raw" | jq -c '[.[] | {
        run_id: .id,
        incident_id,
        flag,
        env,
        guardrail,
        actor,
        state,
        change: .change_summary,
        evidence: .evidence_summary,
        exact_restore_allowed,
        has_conflict,
        alternatives: [.alternatives_summary[]? | {label, score}]
      }]')"
    fi
    flags_json="$(_fs_compact_flags)"
    jq -cn --argjson runs "$runs_json" --argjson flags "$flags_json" \
      '{awaiting_runs: $runs, flagsmith_flags: $flags}'
    ;;

  blame)
    flag="${1:?Usage: triage_helper.sh blame <flag_name> [red_herring_flag]}"
    rh="${2:-promo_banner}"
    echo "=== Code references: $flag ==="
    grep -rn --exclude-dir=.git --exclude-dir=node_modules --exclude-dir=.venv --exclude-dir=.next \
      --exclude-dir=expansion --exclude-dir=tests --exclude-dir=__tests__ -E "$flag" "$REPO_ROOT/apps" 2>/dev/null | head -n 12 || true
    if [[ -n "$rh" && "$rh" != "$flag" ]]; then
      echo "=== Concurrent candidate (red-herring check): $rh ==="
      grep -rn --exclude-dir=.git --exclude-dir=node_modules --exclude-dir=.venv --exclude-dir=.next \
        --exclude-dir=expansion --exclude-dir=tests --exclude-dir=__tests__ -E "$rh" "$REPO_ROOT/apps" 2>/dev/null | head -n 6 || true
    fi
    echo "=== Recent commits ==="
    git -C "$REPO_ROOT" log -n 5 --oneline 2>/dev/null || true
    ;;

  diff)
    inc_id="${1:?Usage: triage_helper.sh diff <incident_id>}"
    _ft_get "/incidents/${inc_id}" | jq -c '{
      incident_id: .id,
      status,
      has_conflict,
      conflict_detail: (.latest_conflict.detail // null),
      before: {
        provenance: .before_snapshot.provenance,
        completeness: .before_snapshot.completeness,
        hash: (.before_snapshot.state_hash // "" | .[0:12]),
        state: .before_snapshot.state_json
      },
      after: {
        hash: (.after_snapshot.state_hash // "" | .[0:12]),
        state: .after_snapshot.state_json
      },
      live_current: .current_snapshot,
      triage: .triage
    }'
    ;;

  approve)
    run_id="${1:?Usage: triage_helper.sh approve <run_id> <approver_email> [restore|disable] [override:true|false]}"
    approver="${2:?Missing approver email}"
    strategy="${3:-restore}"
    override="${4:-false}"
    payload="$(jq -cn \
      --arg approver "$approver" \
      --arg strategy "$strategy" \
      --argjson override "$override" \
      '{approver: $approver, channel: "agent-skill", strategy: $strategy, override_conflict: $override}')"
    _ft_post "/runs/${run_id}/approve" "$payload"
    echo ""
    ;;

  verify)
    run_id="${1:?Usage: triage_helper.sh verify <run_id> <incident_id> [timeout_s]}"
    inc_id="${2:?Missing incident_id}"
    timeout_s="${3:-120}"
    deadline=$(( $(date +%s) + timeout_s ))
    while true; do
      run_compact="$(_ft_get "/runs/${run_id}" | jq -c '{run_id: .id, state, reason, latest: (.latest_assessments[0] | {verdict, value, control_value, p_worse})}')"
      inc_compact="$(_ft_get "/incidents/${inc_id}" | jq -c '{incident_id: .id, status, resolution, last_recovery: (.recoveries[-1] | {strategy, result, config_verified, health_verified})}')"
      state="$(printf '%s\n' "$run_compact" | jq -r '.state')"
      if [[ "$state" == "RESOLVED" || "$state" == "ESCALATED" || "$state" == "FAILED" ]]; then
        jq -cn --argjson run "$run_compact" --argjson inc "$inc_compact" '{run: $run, incident: $inc}'
        break
      fi
      if [[ $(date +%s) -ge $deadline ]]; then
        jq -cn --argjson run "$run_compact" --argjson inc "$inc_compact" '{timeout: true, run: $run, incident: $inc}'
        exit 1
      fi
      sleep 5
    done
    ;;

  postmortem)
    inc_id="${1:?Usage: triage_helper.sh postmortem <incident_id>}"
    _ft_get "/export/postmortem/${inc_id}"
    ;;

  *)
    cat <<'USAGE'
Usage: triage_helper.sh <command> [args]
  orient                                    Compact AWAITING_OK runs + Flagsmith flags
  blame <flag> [red_herring_flag]           Code paths + recent git commits
  diff <incident_id>                        3-way snapshot hashes & conflict check
  approve <run_id> <email> [strategy] [ovr] Execute human-approved rollback via FlagTrace
  verify <run_id> <incident_id> [timeout_s] Poll until RESOLVED/ESCALATED
  postmortem <incident_id>                  Export Markdown postmortem
USAGE
    ;;
esac
