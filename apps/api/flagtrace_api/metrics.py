"""FlagTrace's own Prometheus metrics exposed at GET /metrics."""

from prometheus_client import Counter, Histogram

WEBHOOKS_RECEIVED = Counter(
    "flagtrace_webhooks_received_total",
    "Total webhooks received by outcome",
    ["outcome"],  # accepted | duplicate | quarantined
)

WEBHOOK_PROCESSING_LATENCY = Histogram(
    "flagtrace_webhook_processing_seconds",
    "Latency from webhook receipt to persisted event + snapshot",
)

GUARDRAIL_BREACHES = Counter(
    "flagtrace_guardrail_breaches_total",
    "Total confirmed guardrail breaches",
    ["guardrail", "env", "flag"],
)

RECOVERIES_TOTAL = Counter(
    "flagtrace_recoveries_total",
    "Total recovery attempts by strategy and result",
    ["strategy", "result"],
)

ASSESSMENT_VERDICTS = Counter(
    "flagtrace_assessments_total",
    "Total guardrail look assessments by verdict",
    ["sli", "verdict"],
)
