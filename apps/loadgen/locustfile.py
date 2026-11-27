"""Locust load generator for ShopKart with sticky visitor IDs."""

from __future__ import annotations

import uuid

from locust import HttpUser, between, task


class ShopKartUser(HttpUser):
    wait_time = between(0.15, 0.35)

    def on_start(self) -> None:
        self.visitor_id = f"locust-{uuid.uuid4().hex[:12]}"
        self.headers = {"X-Visitor-Id": self.visitor_id}

    @task(1)
    def browse_home(self) -> None:
        self.client.get("/", headers=self.headers, name="/")

    @task(4)
    def do_checkout(self) -> None:
        with self.client.post(
            "/checkout",
            headers=self.headers,
            name="/checkout",
            catch_response=True,
        ) as resp:
            # 500s are expected during fault injection; don't abort Locust stats
            if resp.status_code in (200, 500):
                resp.success()
