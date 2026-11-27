"""ASGI middleware and log filter emitting the FlagTrace Prometheus metric contract."""

from __future__ import annotations

import logging
import time
from typing import Any

from prometheus_client import Counter, Histogram

from flagtrace.shim import (
    get_current_flag_context,
    reset_current_flag_context,
    set_current_flag_context,
)

logger = logging.getLogger("flagtrace.middleware")

HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total HTTP requests labeled with primary watched Flagsmith flag and variant",
    ["route", "method", "status", "flag", "variant", "service"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds labeled with primary watched Flagsmith flag and variant",
    ["route", "flag", "variant", "service"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

FLAGTRACE_ATTRIBUTION_TOTAL = Counter(
    "flagtrace_attribution_total",
    "Count of requests with vs without watched flag attribution",
    ["flag", "attributed"],
)


def _extract_route(scope: dict[str, Any]) -> str:
    route_obj = scope.get("route")
    if route_obj is not None and hasattr(route_obj, "path"):
        return str(route_obj.path)
    return str(scope.get("path", "/"))


class FlagTraceMiddleware:
    """Starlette/FastAPI ASGI middleware emitting flag-aware Prometheus metrics."""

    def __init__(self, app: Any, service: str = "app") -> None:
        self.app = app
        self.service = service

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        token = set_current_flag_context("none", "none")
        status_holder = {"code": 500}
        start = time.perf_counter()

        async def _send(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                status_holder["code"] = int(message.get("status", 500))
            await send(message)

        try:
            await self.app(scope, receive, _send)
        finally:
            try:
                elapsed = max(0.0, time.perf_counter() - start)
                flag, variant = get_current_flag_context()
                route = _extract_route(scope)
                method = str(scope.get("method", "GET")).upper()
                status_str = str(status_holder["code"])

                HTTP_REQUESTS_TOTAL.labels(
                    route=route,
                    method=method,
                    status=status_str,
                    flag=flag,
                    variant=variant,
                    service=self.service,
                ).inc()

                HTTP_REQUEST_DURATION_SECONDS.labels(
                    route=route,
                    flag=flag,
                    variant=variant,
                    service=self.service,
                ).observe(elapsed)

                attributed = "true" if flag != "none" else "false"
                FLAGTRACE_ATTRIBUTION_TOTAL.labels(flag=flag, attributed=attributed).inc()
            except Exception as exc:  # noqa: BLE001
                logger.debug("flagtrace middleware failed to record metrics: %s", exc)
            finally:
                reset_current_flag_context(token)


class FlagTraceLogFilter(logging.Filter):
    """Logging filter that attaches `flag` and `variant` attributes to log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            flag, variant = get_current_flag_context()
            record.flag = flag
            record.variant = variant
        except Exception:  # noqa: BLE001
            record.flag = "none"
            record.variant = "none"
        return True
