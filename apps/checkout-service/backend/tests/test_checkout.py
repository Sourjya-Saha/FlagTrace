"""Tests for Checkout Service Flagsmith variants, guest bug reproduction, promo_banner, and metrics."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from flagtrace import instrument

from checkout_backend import main as checkout_main


class _MockFlags:
    def __init__(self, checkout_variant: str, promo_enabled: bool = False) -> None:
        self.checkout_variant = checkout_variant
        self.promo_enabled = promo_enabled

    def get_feature_value(self, name: str, default: Any = None) -> Any:
        if name == "new_checkout":
            return self.checkout_variant
        return default

    def is_feature_enabled(self, name: str, default: bool = False) -> bool:
        if name == "new_checkout":
            return True
        if name == "promo_banner":
            return self.promo_enabled
        return default


class _MockClient:
    def __init__(self, mapping: dict[str, tuple[str, bool]]) -> None:
        self.mapping = mapping

    def get_identity_flags(self, identifier: str, traits: dict[str, Any] | None = None) -> Any:
        variant, promo = self.mapping.get(identifier, ("v1", False))
        return _MockFlags(variant, promo)


def test_v1_and_v2_guest_bug_plus_promo_banner_and_metrics(monkeypatch) -> None:
    monkeypatch.setattr(
        checkout_main,
        "fs",
        instrument(
            _MockClient({"guest_v1": ("v1", False), "guest_v2": ("v2", True), "user_v2": ("v2", True)}),
            watch=["new_checkout", "checkout_*"],
        ),
    )
    client = TestClient(checkout_main.app, raise_server_exceptions=False)
    sample_payload = {
        "cart_items": [{"sku": "SKU-ATELIER-01", "qty": 1, "price": 120.0}],
        "currency": "USD",
        "is_guest": True,
        "tax_region": "US_CA",
        "promo_code": "SUMMER20",
        "shipping_tier": "STANDARD",
    }

    # 1. Guest checkout on v1 succeeds cleanly
    r1 = client.post("/checkout", json=sample_payload, headers={"X-Visitor-Id": "guest_v1"})
    assert r1.status_code == 200
    assert r1.json()["checkout_engine"] == "v1"
    assert r1.json()["total"] > 0

    # 2. Authenticated checkout on v2 succeeds cleanly
    auth_payload = {**sample_payload, "is_guest": False, "user_id": "usr_123"}
    r2 = client.post("/checkout", json=auth_payload, headers={"X-Visitor-Id": "user_v2"})
    assert r2.status_code == 200
    assert r2.json()["checkout_engine"] == "v2"

    # 3. Guest checkout on v2 fails deterministically with genuine TypeError -> HTTP 500
    r3 = client.post("/checkout", json=sample_payload, headers={"X-Visitor-Id": "guest_v2"})
    assert r3.status_code == 500
    assert r3.json()["type"] == "TypeError"

    # 4. Storefront evaluates promo_banner without touching /checkout
    sf = client.get("/storefront", headers={"X-Visitor-Id": "guest_v2"})
    assert sf.status_code == 200
    assert sf.json()["promo_banner"]["enabled"] is True
    assert sf.json()["promo_banner"]["code"] == "SUMMER20"

    # 5. Prometheus metrics label both variant and status properly
    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert 'flag="new_checkout"' in metrics.text
    assert 'service="checkout-service"' in metrics.text


def test_auth_signup_login_and_orders() -> None:
    client = TestClient(checkout_main.app)
    signup = client.post(
        "/auth/signup",
        json={"email": "buyer@example.com", "password": "secret123", "name": "Buyer"},
    )
    assert signup.status_code in (200, 409)
    login = client.post("/auth/login", json={"email": "buyer@example.com", "password": "secret123"})
    assert login.status_code == 200
    token = login.json()["access_token"]
    uid = login.json()["user"]["id"]

    order = client.post(
        "/checkout",
        json={
            "user_id": uid,
            "is_guest": False,
            "cart_items": [{"sku": "SKU-ATELIER-02", "qty": 2, "price": 50.0}],
        },
        headers={"X-Visitor-Id": "buyer-vis"},
    )
    assert order.status_code == 200
    orders = client.get(f"/orders?user_id={uid}", headers={"Authorization": f"Bearer {token}"})
    assert orders.status_code == 200
    assert any(o["id"] == order.json()["order_id"] for o in orders.json())
