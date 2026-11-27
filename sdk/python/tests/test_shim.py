"""Unit tests for the FlagTrace Python SDK shim and ASGI middleware."""

from __future__ import annotations

import logging
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from flagtrace import (
    FLAGTRACE_ATTRIBUTION_TOTAL,
    HTTP_REQUESTS_TOTAL,
    FlagTraceLogFilter,
    FlagTraceMiddleware,
    instrument,
)


class FakeFlags:
    def __init__(self, values: dict[str, object], enabled: dict[str, bool] | None = None) -> None:
        self._values = values
        self._enabled = enabled or {}

    def get_feature_value(self, feature_name: str, default: object = None) -> object:
        return self._values.get(feature_name, default)

    def is_feature_enabled(self, feature_name: str, default: bool = False) -> bool:
        return self._enabled.get(feature_name, default)


class FakeFlagsmith:
    def __init__(self, per_user: dict[str, FakeFlags]) -> None:
        self._per_user = per_user

    def get_identity_flags(self, identifier: str) -> FakeFlags:
        return self._per_user[identifier]

    def get_environment_flags(self) -> FakeFlags:
        return FakeFlags({"new_checkout": "v1"})


def test_sticky_variant_and_unwatched_flag_stays_none() -> None:
    fake = FakeFlagsmith(
        {
            "user-a": FakeFlags({"new_checkout": "v2", "promo_banner": "summer"}),
            "user-b": FakeFlags({"new_checkout": "v1", "promo_banner": "winter"}),
        }
    )
    fs = instrument(fake, watch=["new_checkout", "checkout_*"])

    app = FastAPI()
    app.add_middleware(FlagTraceMiddleware, service="shopkart-test")

    @app.post("/checkout/{uid}")
    def checkout(uid: str) -> dict[str, str]:
        flags = fs.get_identity_flags(uid)
        # Unwatched flag evaluated first must NOT pollute labels
        _ = flags.get_feature_value("promo_banner")
        variant = str(flags.get_feature_value("new_checkout"))
        return {"variant": variant}

    @app.get("/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    client = TestClient(app)

    before_v2 = HTTP_REQUESTS_TOTAL.labels(
        route="/checkout/{uid}",
        method="POST",
        status="200",
        flag="new_checkout",
        variant="v2",
        service="shopkart-test",
    )._value.get()

    before_attr_true = FLAGTRACE_ATTRIBUTION_TOTAL.labels(
        flag="new_checkout", attributed="true"
    )._value.get()
    before_attr_false = FLAGTRACE_ATTRIBUTION_TOTAL.labels(
        flag="none", attributed="false"
    )._value.get()

    res_a = client.post("/checkout/user-a")
    assert res_a.status_code == 200
    assert res_a.json()["variant"] == "v2"

    res_h = client.get("/health")
    assert res_h.status_code == 200

    after_v2 = HTTP_REQUESTS_TOTAL.labels(
        route="/checkout/{uid}",
        method="POST",
        status="200",
        flag="new_checkout",
        variant="v2",
        service="shopkart-test",
    )._value.get()
    after_attr_true = FLAGTRACE_ATTRIBUTION_TOTAL.labels(
        flag="new_checkout", attributed="true"
    )._value.get()
    after_attr_false = FLAGTRACE_ATTRIBUTION_TOTAL.labels(
        flag="none", attributed="false"
    )._value.get()

    assert after_v2 == before_v2 + 1
    assert after_attr_true == before_attr_true + 1
    assert after_attr_false == before_attr_false + 1


def test_shim_errors_never_bubble_to_application() -> None:
    fake = FakeFlagsmith({"u1": FakeFlags({"new_checkout": "v2"})})
    fs = instrument(fake, watch=["new_checkout"])

    app = FastAPI()
    app.add_middleware(FlagTraceMiddleware, service="shopkart-err")

    @app.get("/ping")
    def ping() -> dict[str, str]:
        flags = fs.get_identity_flags("u1")
        return {"v": str(flags.get_feature_value("new_checkout"))}

    client = TestClient(app)
    with patch("flagtrace.middleware.HTTP_REQUESTS_TOTAL.labels", side_effect=RuntimeError("boom")):
        resp = client.get("/ping")
        assert resp.status_code == 200
        assert resp.json() == {"v": "v2"}


def test_log_filter_defaults_to_none() -> None:
    filt = FlagTraceLogFilter()
    rec = logging.LogRecord("test", logging.INFO, __file__, 1, "hello", (), None)
    assert filt.filter(rec) is True
    assert rec.flag == "none"
    assert rec.variant == "none"
