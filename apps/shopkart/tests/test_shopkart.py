"""Tests for ShopKart demo app and its FlagTrace instrumentation."""

from __future__ import annotations

from fastapi.testclient import TestClient

from shopkart import main as shopkart_main


class _MockFlags:
    def __init__(self, variant: str, promo: bool = False) -> None:
        self._variant = variant
        self._promo = promo

    def get_feature_value(self, name: str, default: object = None) -> object:
        if name == "new_checkout":
            return self._variant
        return default

    def is_feature_enabled(self, name: str, default: bool = False) -> bool:
        if name == "promo_banner":
            return self._promo
        return default


class _MockClient:
    def __init__(self, mapping: dict[str, str]) -> None:
        self._mapping = mapping

    def get_identity_flags(self, identifier: str) -> _MockFlags:
        return _MockFlags(self._mapping.get(identifier, "v1"), promo=True)


def test_checkout_v1_and_v2_fault_injection(monkeypatch) -> None:
    from flagtrace import instrument

    monkeypatch.setenv("BUG_RATE", "1.0")
    monkeypatch.setenv("V2_LATENCY_S", "0")
    monkeypatch.setattr(
        shopkart_main,
        "fs",
        instrument(_MockClient({"u1": "v1", "u2": "v2"}), watch=["new_checkout"]),
    )

    client = TestClient(shopkart_main.app)

    r1 = client.post("/checkout", headers={"X-Visitor-Id": "u1"})
    assert r1.status_code == 200
    assert r1.json()["variant"] == "v1"

    r2 = client.post("/checkout", headers={"X-Visitor-Id": "u2"})
    assert r2.status_code == 500

    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert 'http_requests_total{' in metrics.text
    assert 'flag="new_checkout"' in metrics.text
    assert 'flagtrace_attribution_total{' in metrics.text
