"""Shared pytest fixtures for FlagTrace Core Engine tests."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from flagtrace_api.config import Settings, get_settings
from flagtrace_api.db import Base, get_engine, reset_db_globals
from flagtrace_api.main import create_app


@pytest.fixture()
def tmp_policy_path(tmp_path: Path) -> Path:
    policy_yaml = """
version: 3
defaults:
  grace: 0s
  window: 5m
  looks: 3
  step: 0s
  min_samples: 1000
  mode: approve
  lookback: 60m
  min_attribution_coverage: 0.90
  snapshot_max_age: 300s

approvers:
  - "arjun@example.com"
  - "meera@example.com"

guardrails:
  - name: checkout-health
    flags: ["new_checkout", "checkout_*", "promo_banner"]
    environments: ["production"]
    control: "v1"
    slis:
      - name: error_rate
        errors_query: 'sum(increase(http_requests_total{route="/checkout",status=~"5..",flag="{flag}",variant="{variant}"}[{window}]))'
        total_query: 'sum(increase(http_requests_total{route="/checkout",flag="{flag}",variant="{variant}"}[{window}]))'
        breach: {p_worse: 0.99, rel_increase: 0.25, abs_increase: 0.005}
      - name: p95_latency
        threshold_only: true
        latency_query: 'histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{route="/checkout",flag="{flag}",variant="{variant}"}[{window}])))'
        breach: {rel_increase: 0.50, abs_increase_ms: 150}
    action: {mode: approve, notify: "#incidents", approval_expiry: 15m, verify_after: 0s}

  - name: staging-auto
    flags: ["staging_flag"]
    environments: ["staging"]
    control: "v1"
    slis:
      - name: error_rate
        errors_query: 'sum(increase(http_requests_total{status=~"5..",flag="{flag}",variant="{variant}"}[{window}]))'
        total_query: 'sum(increase(http_requests_total{flag="{flag}",variant="{variant}"}[{window}]))'
        breach: {p_worse: 0.99, rel_increase: 0.25, abs_increase: 0.005}
    action: {mode: auto, notify: "#staging", approval_expiry: 15m, verify_after: 0s}

rollouts:
  - flag: new_checkout
    environment: production
    variation: v2
    stages: [5, 20, 50]
    hold: 10m
    gate: checkout-health
    on_breach: pause_and_ask

experiments:
  - flag: new_checkout
    environment: production
    control: "v1"
    treatments: ["v2"]
    guardrail: checkout-health
"""
    p = tmp_path / "flagtrace.yaml"
    p.write_text(policy_yaml.strip() + "\n", encoding="utf-8")
    return p


@pytest.fixture()
def test_settings(tmp_path: Path, tmp_policy_path: Path) -> Settings:
    db_path = tmp_path / "test.db"
    db_url = f"sqlite:///{db_path}"
    reset_db_globals(db_url)
    s = Settings(
        database_url=db_url,
        flagsmith_url="http://flagsmith.mock",
        flagsmith_admin_token="",
        flagsmith_webhook_secret="test-secret",
        prometheus_url="http://prom.mock",
        grafana_url="http://grafana.mock",
        flagtrace_policy_path=str(tmp_policy_path),
        flagtrace_api_key="test-api-key",
        flagtrace_scheduler_enabled=False,
        flagtrace_audit_poll_enabled=False,
    )
    Base.metadata.create_all(bind=get_engine())
    return s


@pytest.fixture()
def client(test_settings: Settings):
    app = create_app(use_lifespan=False)
    app.dependency_overrides[get_settings] = lambda: test_settings
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()
    reset_db_globals()


def sign_webhook(body_bytes: bytes, secret: str = "test-secret") -> str:
    return hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()


def make_flagsmith_webhook(
    flag: str = "new_checkout",
    env: str = "production",
    actor: str | None = "priya@example.com",
    timestamp: str | None = "2026-11-26T14:02:11Z",
    prev_v2: int | None = 0,
    new_v2: int = 50,
    prev_enabled: bool = True,
    new_enabled: bool = True,
    include_previous: bool = True,
    segment_override: dict[str, Any] | None = None,
) -> bytes:
    def _state(v2_pct: int, enabled: bool) -> dict[str, Any]:
        st: dict[str, Any] = {
            "id": 101,
            "feature": {"id": 1, "name": flag, "project": {"id": 1, "name": "ShopKart"}},
            "environment": {"id": 2, "name": env},
            "enabled": enabled,
            "feature_state_value": "v1",
            "feature_segment": segment_override,
            "multivariate_feature_state_values": [
                {
                    "id": 11,
                    "multivariate_feature_option": {"id": 201, "value": "v1"},
                    "percentage_allocation": 100 - v2_pct,
                },
                {
                    "id": 12,
                    "multivariate_feature_option": {"id": 202, "value": "v2"},
                    "percentage_allocation": v2_pct,
                },
            ],
        }
        return st

    data: dict[str, Any] = {
        "new_state": _state(new_v2, new_enabled),
    }
    if actor is not None:
        data["changed_by"] = actor
    if timestamp is not None:
        data["timestamp"] = timestamp
    if include_previous and prev_v2 is not None:
        data["previous_state"] = _state(prev_v2, prev_enabled)

    return json.dumps({"event_type": "FLAG_UPDATED", "data": data}, sort_keys=True).encode("utf-8")
