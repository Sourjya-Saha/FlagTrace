"""FlagTrace Python SDK shim: flag-aware Prometheus metrics, OTel spans, and logs."""

from flagtrace.middleware import (
    FLAGTRACE_ATTRIBUTION_TOTAL,
    HTTP_REQUEST_DURATION_SECONDS,
    HTTP_REQUESTS_TOTAL,
    FlagTraceLogFilter,
    FlagTraceMiddleware,
)
from flagtrace.shim import (
    InstrumentedFlags,
    InstrumentedFlagsmith,
    get_current_flag_context,
    instrument,
)

__all__ = [
    "FLAGTRACE_ATTRIBUTION_TOTAL",
    "HTTP_REQUESTS_TOTAL",
    "HTTP_REQUEST_DURATION_SECONDS",
    "FlagTraceLogFilter",
    "FlagTraceMiddleware",
    "InstrumentedFlags",
    "InstrumentedFlagsmith",
    "get_current_flag_context",
    "instrument",
]
