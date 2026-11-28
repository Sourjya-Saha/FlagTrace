#!/usr/bin/env bash
set -euo pipefail

API_URL="${FLAGTRACE_API_URL:-http://localhost:8080}"
API_KEY="${FLAGTRACE_API_KEY:-dev-flagtrace-api-key}"
SERVICE="${1:-checkout-service}"
REF="${2:-release-$(date -u +%Y%m%d-%H%M%S)}"
ENV_NAME="${3:-production}"
ACTOR="${GITHUB_ACTOR:-ci}"

curl -sSf -X POST "${API_URL}/external-events" \
  -H "X-FlagTrace-Key: ${API_KEY}" \
  -H "Content-Type: application/json" \
  -d "{\"kind\":\"deploy\",\"service\":\"${SERVICE}\",\"env\":\"${ENV_NAME}\",\"ref\":\"${REF}\",\"actor\":\"${ACTOR}\"}"
echo ""
