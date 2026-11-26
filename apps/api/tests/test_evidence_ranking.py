"""Tests for F5 Prometheus Connector, F6 Bayesian Evidence, F7 Suspect Ranking, and Simulator."""

from __future__ import annotations

from flagtrace_api.connectors.prometheus import PrometheusConnector
from flagtrace_api.db import get_session_factory
from flagtrace_api.guardrails.state_machine import evaluate_run_step
from flagtrace_api.models import GuardrailRun
from flagtrace_api.policy.schema import load_policy
from flagtrace_api.simulator.engine import run_evaluation_suite
from flagtrace_api.stats.bayesian import (
    evaluate_boolean_before_after,
    evaluate_error_rate_sli,
    evaluate_latency_threshold,
    p_worse,
)
from flagtrace_api.stats.ranking import SuspectCandidate, rank_suspects
from tests.conftest import make_flagsmith_webhook, sign_webhook


class MockPromConnector(PrometheusConnector):
    """Deterministic Prometheus double for testing variation counts, low samples, and BLIND."""

    def __init__(
        self,
        settings,
        counts: dict[str, tuple[int, int]] | None = None,
        coverage: float | None = 0.99,
        reachable: bool = True,
    ):
        super().__init__(settings)
        self.counts = counts or {}
        self.coverage = coverage
        self.reachable = reachable

    def health_check(self) -> bool:
        return self.reachable

    def fetch_error_counts(self, errors_template, total_template, flag, variant, window, at_time=None):
        if not self.reachable:
            return False, False, 0, 0, "Connection refused"
        key = f"{flag}:{variant}"
        if key not in self.counts:
            return True, False, 0, 0, "Empty series"
        errs, tot = self.counts[key]
        return True, True, errs, tot, None

    def fetch_latency_ms(self, latency_template, flag, variant, window, at_time=None):
        return True, False, None, "No latency histogram"

    def fetch_attribution_coverage(self, flag, window, at_time=None):
        if not self.reachable:
            return None
        return self.coverage

    def fetch_exposure_share(self, flag, variant, window, at_time=None):
        return 0.5 if variant == "v2" else 1.0


def test_bayesian_pure_functions_and_boolean_and_latency():
    pw = p_worse(err_a=14, n_a=3600, err_b=245, n_b=3600)
    assert pw > 0.999

    res = evaluate_error_rate_sli(14, 3600, 245, 3600)
    assert res.verdict == "BREACH"

    # Low sample count -> INCONCLUSIVE
    low = evaluate_error_rate_sli(2, 200, 20, 200, min_n=1000)
    assert low.verdict == "INCONCLUSIVE"

    # Low attribution coverage -> INCONCLUSIVE
    low_cov = evaluate_error_rate_sli(14, 3600, 245, 3600, coverage=0.70, min_coverage=0.90)
    assert low_cov.verdict == "INCONCLUSIVE"

    # Boolean before/after requires both baseline AND 24h ago to agree
    bool_ok = evaluate_boolean_before_after(
        baseline_err=10, baseline_n=2000, h24_err=150, h24_n=2000, post_err=145, post_n=2000
    )
    assert bool_ok.verdict == "OK"

    # Latency threshold-based
    lat_breach = evaluate_latency_threshold(190.0, 470.0, 1500, 1500, rel_increase=0.5, abs_increase_ms=150.0)
    assert lat_breach.verdict == "BREACH"


def test_suspect_ranking_with_red_herring_and_deploy():
    candidates = [
        SuspectCandidate("new_checkout 0->50%", "flag", evidence=0.999, minutes_ago=2.0, exposure=0.50),
        SuspectCandidate("promo_banner", "flag", evidence=0.41, minutes_ago=14.0, exposure=1.0),
        SuspectCandidate("deploy 14:00", "deploy", evidence=0.18, minutes_ago=4.0, exposure=1.0),
    ]
    ranked, supported = rank_suspects(candidates)
    assert supported is True
    assert ranked[0].label == "new_checkout 0->50%"
    assert ranked[0].score == 84.5
    assert ranked[0].reading == "Likely contributor"
    assert ranked[1].label == "deploy 14:00"
    assert ranked[1].reading == "No supporting evidence"


def test_three_consecutive_looks_breach_and_suspect_ranking(client, test_settings):
    # Deploy event + harmless promo_banner + faulty new_checkout
    client.post(
        "/external-events",
        json={"kind": "deploy", "service": "shopkart", "env": "production", "ref": "rel-1"},
        headers={"X-API-Key": "test-api-key"},
    )
    b_promo = make_flagsmith_webhook(
        flag="promo_banner", timestamp="2026-11-26T14:01:00Z", prev_v2=0, new_v2=100
    )
    client.post("/hooks/flagsmith", content=b_promo, headers={"X-Flagsmith-Signature": sign_webhook(b_promo)})

    b_chk = make_flagsmith_webhook(
        flag="new_checkout", timestamp="2026-11-26T14:02:11Z", prev_v2=0, new_v2=50
    )
    r_chk = client.post(
        "/hooks/flagsmith", content=b_chk, headers={"X-Flagsmith-Signature": sign_webhook(b_chk)}
    )
    run_id = r_chk.json()["run_ids"][0]

    prom = MockPromConnector(
        test_settings,
        counts={
            "new_checkout:v1": (14, 3600),
            "new_checkout:v2": (245, 3600),
            "promo_banner:v1": (5, 2000),
            "promo_banner:v2": (6, 2000),
        },
    )
    pol = load_policy(test_settings.resolved_policy_path())

    with get_session_factory()() as db:
        run = db.get(GuardrailRun, run_id)
        # Look 1 & Look 2 stay OBSERVING
        run = evaluate_run_step(db, run, policy=pol, prom=prom, settings=test_settings)
        assert run.state == "OBSERVING"
        assert run.consecutive_breaches == 1

        run = evaluate_run_step(db, run, policy=pol, prom=prom, settings=test_settings)
        assert run.state == "OBSERVING"
        assert run.consecutive_breaches == 2

        # Look 3 confirms BREACHED -> AWAITING_OK and creates Incident + Suspects
        run = evaluate_run_step(db, run, policy=pol, prom=prom, settings=test_settings)
        assert run.state == "AWAITING_OK"
        assert run.incident_id is not None
        inc_id = run.incident_id

    inc = client.get(f"/incidents/{inc_id}").json()
    assert inc["status"] == "AWAITING_OK"
    assert "new_checkout" in inc["suspects"][0]["label"]
    assert inc["suspects"][0]["reading"] == "Likely contributor"
    assert len(inc["suspects"]) >= 3  # new_checkout, promo_banner, deploy


def test_low_sample_count_gives_inconclusive_and_prometheus_down_gives_blind(client, test_settings):
    b1 = make_flagsmith_webhook(flag="new_checkout", timestamp="2026-11-26T14:00:00Z")
    r1 = client.post("/hooks/flagsmith", content=b1, headers={"X-Flagsmith-Signature": sign_webhook(b1)})
    run1_id = r1.json()["run_ids"][0]

    b2 = make_flagsmith_webhook(flag="checkout_v2", timestamp="2026-11-26T14:01:00Z")
    r2 = client.post("/hooks/flagsmith", content=b2, headers={"X-Flagsmith-Signature": sign_webhook(b2)})
    run2_id = r2.json()["run_ids"][0]

    pol = load_policy(test_settings.resolved_policy_path())
    low_prom = MockPromConnector(
        test_settings, counts={"new_checkout:v1": (1, 300), "new_checkout:v2": (30, 300)}
    )
    blind_prom = MockPromConnector(test_settings, reachable=False)

    with get_session_factory()() as db:
        r1_obj = db.get(GuardrailRun, run1_id)
        for _ in range(3):
            r1_obj = evaluate_run_step(db, r1_obj, policy=pol, prom=low_prom, settings=test_settings)
        assert r1_obj.state == "INCONCLUSIVE"
        assert "Sample size too low" in (r1_obj.reason or "")

        r2_obj = db.get(GuardrailRun, run2_id)
        for _ in range(3):
            r2_obj = evaluate_run_step(db, r2_obj, policy=pol, prom=blind_prom, settings=test_settings)
        assert r2_obj.state == "INCONCLUSIVE"
        assert "BLIND" in (r2_obj.reason or "")


def test_offline_simulator_runs_aa_and_fault():
    rep = run_evaluation_suite(aa_trials=20, fault_trials=10, seed=7)
    assert rep.aa.trials == 20
    assert rep.aa.alarm_rate <= 0.05
    assert rep.fault_large.alarm_rate >= 0.9
    assert rep.low_traffic.alarms == 0
