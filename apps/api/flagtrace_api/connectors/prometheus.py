"""Prometheus HTTP API connector with PromQL templating, BLIND detection, and coverage."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from flagtrace_api.config import Settings, get_settings

_SAFE_LABEL_RE = re.compile(r"^[a-zA-Z0-9_.*:-]+$")
_SAFE_WINDOW_RE = re.compile(r"^\d+[smhd]$")


def sanitize_label(value: str, field_name: str = "label") -> str:
    """Ensure a label value is safe for PromQL interpolation."""
    if not _SAFE_LABEL_RE.match(value):
        raise ValueError(f"Unsafe {field_name} value for PromQL: {value!r}")
    return value


def sanitize_window(window: str) -> str:
    """Ensure a Prometheus range vector duration is valid."""
    if not _SAFE_WINDOW_RE.match(window):
        raise ValueError(f"Unsafe window value for PromQL: {window!r}")
    return window


@dataclass
class InstantQueryResult:
    reachable: bool
    has_data: bool
    value: float | None
    error: str | None = None


@dataclass
class RangePoint:
    ts: datetime
    value: float


class PrometheusConnector:
    """Queries Prometheus HTTP API for per-variation counts, latency, and coverage."""

    def __init__(self, settings: Settings | None = None, transport: httpx.BaseTransport | None = None):
        self.settings = settings or get_settings()
        self.base_url = self.settings.prometheus_url.rstrip("/")
        self._transport = transport

    def _client(self) -> httpx.Client:
        return httpx.Client(base_url=self.base_url, timeout=8.0, transport=self._transport)

    def health_check(self) -> bool:
        try:
            with self._client() as client:
                resp = client.get("/-/healthy")
                return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def query_scalar(self, promql: str, at_time: datetime | None = None) -> InstantQueryResult:
        """Execute an instant PromQL query (retrying twice on transient timeouts) or return BLIND."""
        params: dict[str, Any] = {"query": promql}
        if at_time is not None:
            params["time"] = at_time.timestamp()
        last_exc: Exception | None = None
        payload: dict[str, Any] | None = None
        for _attempt in range(3):  # initial attempt + 2 retries
            try:
                with self._client() as client:
                    resp = client.get("/api/v1/query", params=params)
                    resp.raise_for_status()
                    payload = resp.json()
                    last_exc = None
                    break
            except httpx.TimeoutException as exc:
                last_exc = exc
                continue
            except (httpx.HTTPError, ValueError) as exc:
                last_exc = exc
                break

        if last_exc is not None or payload is None:
            return InstantQueryResult(reachable=False, has_data=False, value=None, error=str(last_exc))

        if payload.get("status") != "success":
            return InstantQueryResult(
                reachable=True,
                has_data=False,
                value=None,
                error=payload.get("error", "PromQL query unsuccessful"),
            )

        results = payload.get("data", {}).get("result", [])
        if not results:
            return InstantQueryResult(reachable=True, has_data=False, value=None)

        raw_val = results[0].get("value", [None, None])[1]
        try:
            val = float(raw_val)
            if math.isnan(val) or math.isinf(val):
                return InstantQueryResult(reachable=True, has_data=False, value=None)
            return InstantQueryResult(reachable=True, has_data=True, value=val)
        except (TypeError, ValueError):
            return InstantQueryResult(reachable=True, has_data=False, value=None)

    def render_query(self, template: str, flag: str, variant: str, window: str) -> str:
        """Render templated PromQL after strict label sanitization without breaking PromQL braces."""
        safe_flag = sanitize_label(flag, "flag")
        safe_variant = sanitize_label(variant, "variant")
        safe_window = sanitize_window(window)
        return (
            template.replace("{flag}", safe_flag)
            .replace("{variant}", safe_variant)
            .replace("{window}", safe_window)
        )

    def fetch_error_counts(
        self,
        errors_template: str,
        total_template: str,
        flag: str,
        variant: str,
        window: str,
        at_time: datetime | None = None,
    ) -> tuple[bool, bool, int, int, str | None]:
        """Return (reachable, has_data, errors, total, error_msg) for a flag+variant."""
        err_q = self.render_query(errors_template, flag, variant, window)
        tot_q = self.render_query(total_template, flag, variant, window)

        tot_res = self.query_scalar(tot_q, at_time=at_time)
        if not tot_res.reachable:
            return False, False, 0, 0, tot_res.error
        if not tot_res.has_data or tot_res.value is None:
            return True, False, 0, 0, "Empty total series (BLIND)"

        err_res = self.query_scalar(err_q, at_time=at_time)
        if not err_res.reachable:
            return False, False, 0, 0, err_res.error

        total_n = max(0, round(tot_res.value))
        errors_n = max(0, round(err_res.value)) if err_res.has_data and err_res.value is not None else 0
        errors_n = min(errors_n, total_n)
        return True, True, errors_n, total_n, None

    def fetch_latency_ms(
        self,
        latency_template: str,
        flag: str,
        variant: str,
        window: str,
        at_time: datetime | None = None,
    ) -> tuple[bool, bool, float | None, str | None]:
        """Query latency quantile in seconds and convert to milliseconds."""
        lat_q = self.render_query(latency_template, flag, variant, window)
        res = self.query_scalar(lat_q, at_time=at_time)
        if not res.reachable:
            return False, False, None, res.error
        if not res.has_data or res.value is None:
            return True, False, None, "Empty latency series"
        return True, True, res.value * 1000.0, None

    def fetch_attribution_coverage(
        self, flag: str, window: str, at_time: datetime | None = None
    ) -> float | None:
        """Return fraction [0, 1] of evaluations with flag attribution, or None if metric absent."""
        safe_flag = sanitize_label(flag, "flag")
        safe_window = sanitize_window(window)
        attr_q = f'sum(increase(flagtrace_attribution_total{{flag="{safe_flag}",attributed="true"}}[{safe_window}]))'
        total_q = f'sum(increase(flagtrace_attribution_total{{flag="{safe_flag}"}}[{safe_window}]))'
        tot_res = self.query_scalar(total_q, at_time=at_time)
        if not tot_res.reachable or not tot_res.has_data or not tot_res.value or tot_res.value <= 0:
            return None
        attr_res = self.query_scalar(attr_q, at_time=at_time)
        if not attr_res.has_data or attr_res.value is None:
            return 0.0
        return max(0.0, min(1.0, attr_res.value / tot_res.value))

    def fetch_exposure_share(
        self, flag: str, variant: str, window: str, at_time: datetime | None = None
    ) -> float:
        """Compute share of requests exposed to variant vs all variants of flag."""
        safe_flag = sanitize_label(flag, "flag")
        safe_variant = sanitize_label(variant, "variant")
        safe_window = sanitize_window(window)
        var_q = f'sum(increase(http_requests_total{{flag="{safe_flag}",variant="{safe_variant}"}}[{safe_window}]))'
        all_q = f'sum(increase(http_requests_total{{flag="{safe_flag}"}}[{safe_window}]))'
        all_res = self.query_scalar(all_q, at_time=at_time)
        var_res = self.query_scalar(var_q, at_time=at_time)
        if not all_res.has_data or not all_res.value or all_res.value <= 0:
            return 0.0
        if not var_res.has_data or var_res.value is None:
            return 0.0
        return max(0.0, min(1.0, var_res.value / all_res.value))

    def query_range_series(
        self,
        promql: str,
        minutes: int = 30,
        step: str = "15s",
        end_time: datetime | None = None,
    ) -> tuple[bool, list[RangePoint]]:
        """Execute Prometheus query_range for dashboard charting."""
        end_dt = end_time or datetime.now(UTC)
        start_dt = end_dt - timedelta(minutes=minutes)
        params = {
            "query": promql,
            "start": start_dt.timestamp(),
            "end": end_dt.timestamp(),
            "step": step,
        }
        try:
            with self._client() as client:
                resp = client.get("/api/v1/query_range", params=params)
                resp.raise_for_status()
                payload = resp.json()
        except (httpx.HTTPError, ValueError):
            return False, []

        if payload.get("status") != "success":
            return True, []

        results = payload.get("data", {}).get("result", [])
        if not results:
            return True, []

        points: list[RangePoint] = []
        for ts_raw, val_raw in results[0].get("values", []):
            try:
                val = float(val_raw)
                if math.isnan(val) or math.isinf(val):
                    continue
                points.append(RangePoint(ts=datetime.fromtimestamp(float(ts_raw), tz=UTC), value=val))
            except (TypeError, ValueError):
                continue
        return True, points
