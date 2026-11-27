"""Fail-safe Flagsmith client wrapper that records watched flag/variant in contextvars and OTel."""

from __future__ import annotations

import contextvars
import fnmatch
import logging
from collections.abc import Iterable
from typing import Any

logger = logging.getLogger("flagtrace.shim")

_current_flag: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar(
    "flagtrace_current", default=None
)


def get_current_flag_context() -> tuple[str, str]:
    """Return the active (flag, variant) pair for the current async/thread context."""
    holder = _current_flag.get()
    if holder is None:
        return ("none", "none")
    return (holder.get("flag", "none"), holder.get("variant", "none"))


def set_current_flag_context(
    flag: str, variant: str
) -> contextvars.Token[dict[str, str] | None]:
    """Set a mutable per-request holder in contextvars (safe across FastAPI sync threadpools)."""
    return _current_flag.set({"flag": flag, "variant": variant})


def reset_current_flag_context(token: contextvars.Token[dict[str, str] | None]) -> None:
    """Reset the active flag context to its previous value."""
    _current_flag.reset(token)


def _matches_watch(feature_name: str, watch_patterns: tuple[str, ...]) -> bool:
    if not watch_patterns:
        return False
    return any(fnmatch.fnmatchcase(feature_name, pattern) for pattern in watch_patterns)


def _normalize_variant(value: Any) -> str:
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value).strip()
    return text if text else "none"


def _record_otel_span(flag: str, variant: str) -> None:
    try:
        from opentelemetry import trace  # type: ignore[import-not-found]

        span = trace.get_current_span()
        if span is not None and span.is_recording():
            span.set_attribute("feature_flag.key", flag)
            span.set_attribute("feature_flag.variant", variant)
    except Exception as exc:  # noqa: BLE001
        # Telemetry must never raise into user code
        logger.debug("flagtrace otel span skipped: %s", exc)


def _record_flag_evaluation(
    feature_name: str, variant_value: Any, watch_patterns: tuple[str, ...]
) -> None:
    try:
        if not _matches_watch(feature_name, watch_patterns):
            return
        variant = _normalize_variant(variant_value)
        holder = _current_flag.get()
        if holder is None:
            holder = {"flag": "none", "variant": "none"}
            _current_flag.set(holder)
        current_flag = holder.get("flag", "none")
        # Keep the first watched flag in the request as primary, or update if same flag
        if current_flag == "none" or current_flag == feature_name:
            holder["flag"] = feature_name
            holder["variant"] = variant
            _record_otel_span(feature_name, variant)
    except Exception as exc:  # noqa: BLE001
        logger.debug("flagtrace shim failed to record evaluation: %s", exc)


class InstrumentedFlags:
    """Proxy around Flagsmith's Flags / BaseFlags object."""

    def __init__(self, wrapped: Any, watch_patterns: tuple[str, ...]) -> None:
        self._wrapped = wrapped
        self._watch_patterns = watch_patterns

    def get_feature_value(self, feature_name: str, *args: Any, **kwargs: Any) -> Any:
        value = self._wrapped.get_feature_value(feature_name, *args, **kwargs)
        _record_flag_evaluation(feature_name, value, self._watch_patterns)
        return value

    def is_feature_enabled(self, feature_name: str, *args: Any, **kwargs: Any) -> bool:
        enabled = self._wrapped.is_feature_enabled(feature_name, *args, **kwargs)
        try:
            if _matches_watch(feature_name, self._watch_patterns):
                current_flag, _ = get_current_flag_context()
                if current_flag == "none":
                    _record_flag_evaluation(feature_name, bool(enabled), self._watch_patterns)
        except Exception as exc:  # noqa: BLE001
            logger.debug("flagtrace shim failed in is_feature_enabled: %s", exc)
        return enabled

    def __getattr__(self, item: str) -> Any:
        return getattr(self._wrapped, item)


class InstrumentedFlagsmith:
    """Fail-safe proxy around a Flagsmith client."""

    def __init__(self, client: Any, watch: Iterable[str] | None = None) -> None:
        self._client = client
        self._watch_patterns = tuple(watch or ())

    def get_identity_flags(self, identifier: str, *args: Any, **kwargs: Any) -> InstrumentedFlags:
        flags = self._client.get_identity_flags(identifier, *args, **kwargs)
        return InstrumentedFlags(flags, self._watch_patterns)

    def get_environment_flags(self, *args: Any, **kwargs: Any) -> InstrumentedFlags:
        flags = self._client.get_environment_flags(*args, **kwargs)
        return InstrumentedFlags(flags, self._watch_patterns)

    def __getattr__(self, item: str) -> Any:
        return getattr(self._client, item)


def instrument(client: Any, watch: Iterable[str] | None = None) -> InstrumentedFlagsmith:
    """Wrap a Flagsmith client so watched flag evaluations populate telemetry context.

    Example:
        fs = instrument(Flagsmith(environment_key=KEY), watch=["new_checkout", "checkout_*"])
    """
    return InstrumentedFlagsmith(client=client, watch=watch)
