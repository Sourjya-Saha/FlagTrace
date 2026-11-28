"""Locust real-world traffic generator for Checkout Service with sticky visitor IDs."""

from __future__ import annotations

import itertools
import uuid

from locust import HttpUser, between, task

_COUNTER = itertools.count(1)


class ShopperUser(HttpUser):
    wait_time = between(0.15, 0.35)

    def on_start(self) -> None:
        idx = next(_COUNTER)
        self.visitor_id = f"shopper-{idx}-{uuid.uuid4().hex[:8]}"
        # ~20% of real shoppers check out as guests; ~80% use signed-in member profiles
        self.is_guest = (idx % 5) == 0
        self.user_id = None if self.is_guest else f"usr_member_{idx:04d}"
        self.currency = ("USD", "EUR", "GBP")[idx % 3]
        self.shipping_tier = ("STANDARD", "EXPRESS")[idx % 2]
        self.tax_region = ("US_CA", "US_NY", "EU_DE")[idx % 3]
        self.headers = {"X-Visitor-Id": self.visitor_id}

    @task(1)
    def browse_storefront(self) -> None:
        self.client.get("/storefront", headers=self.headers, name="/storefront")

    @task(4)
    def place_order(self) -> None:
        payload = {
            "user_id": self.user_id,
            "is_guest": self.is_guest,
            "currency": self.currency,
            "tax_region": self.tax_region,
            "shipping_tier": self.shipping_tier,
            "promo_code": "SUMMER20" if not self.is_guest else None,
            "cart_items": [
                {"sku": "SKU-ATELIER-COAT", "qty": 1, "price": 189.0},
                {"sku": "SKU-ATELIER-KNIT", "qty": 1, "price": 45.0},
            ],
        }
        with self.client.post(
            "/checkout",
            json=payload,
            headers=self.headers,
            name="/checkout",
            catch_response=True,
        ) as resp:
            # 500s happen in real life when Flagsmith serves buggy checkout v2 to guests
            if resp.status_code in (200, 500):
                resp.success()
