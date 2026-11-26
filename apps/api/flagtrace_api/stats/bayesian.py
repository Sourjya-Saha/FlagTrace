"""Seeded Bayesian Beta-Binomial comparison and sequential breach rules (Section 7)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def p_worse(
    err_a: int,
    n_a: int,
    err_b: int,
    n_b: int,
    draws: int = 20_000,
    seed: int = 7,
) -> float:
    """Return P(error rate of B > error rate of A) under Beta(1, 1) priors."""
    if n_a <= 0 or n_b <= 0:
        return 0.5
    ea = max(0, min(err_a, n_a))
    eb = max(0, min(err_b, n_b))
    rng = np.random.default_rng(seed)
    a = rng.beta(1 + ea, 1 + n_a - ea, draws)
    b = rng.beta(1 + eb, 1 + n_b - eb, draws)
    return float((b > a).mean())


@dataclass(frozen=True)
class BayesianEvalResult:
    verdict: str  # OK | BREACH | INCONCLUSIVE | BLIND
    p_worse: float | None
    control_rate: float | None
    treatment_rate: float | None
    reason: str


def evaluate_error_rate_sli(
    err_a: int,
    n_a: int,
    err_b: int,
    n_b: int,
    p_min: float = 0.99,
    rel: float = 0.25,
    absd: float = 0.005,
    min_n: int = 1000,
    coverage: float | None = None,
    min_coverage: float = 0.90,
    draws: int = 20_000,
    seed: int = 7,
) -> BayesianEvalResult:
    """Evaluate a single look for error-rate regression with honest uncertainty guards."""
    if coverage is not None and coverage < min_coverage:
        return BayesianEvalResult(
            verdict="INCONCLUSIVE",
            p_worse=None,
            control_rate=(err_a / n_a) if n_a > 0 else None,
            treatment_rate=(err_b / n_b) if n_b > 0 else None,
            reason=(
                f"Attribution coverage {coverage:.1%} below policy minimum {min_coverage:.1%}; "
                "causality not established"
            ),
        )

    if min(n_a, n_b) < min_n:
        return BayesianEvalResult(
            verdict="INCONCLUSIVE",
            p_worse=None,
            control_rate=(err_a / n_a) if n_a > 0 else None,
            treatment_rate=(err_b / n_b) if n_b > 0 else None,
            reason=(
                f"Sample size too low (control={n_a}, treatment={n_b}, min_samples={min_n}); "
                "suggest longer window for low-traffic services"
            ),
        )

    ra = err_a / n_a
    rb = err_b / n_b
    pw = p_worse(err_a, n_a, err_b, n_b, draws=draws, seed=seed)
    abs_diff = rb - ra
    rel_ok = abs_diff >= rel * max(ra, 1e-9)
    abs_ok = abs_diff >= absd

    if pw >= p_min and abs_ok and rel_ok:
        return BayesianEvalResult(
            verdict="BREACH",
            p_worse=pw,
            control_rate=ra,
            treatment_rate=rb,
            reason=(
                f"Treatment {rb:.2%} vs control {ra:.2%} "
                f"(+{abs_diff * 100:.2f}pp, P(worse)={pw:.3f} >= {p_min})"
            ),
        )

    return BayesianEvalResult(
        verdict="OK",
        p_worse=pw,
        control_rate=ra,
        treatment_rate=rb,
        reason=f"Within guardrails: treatment {rb:.2%} vs control {ra:.2%} (P(worse)={pw:.3f})",
    )


def evaluate_boolean_before_after(
    baseline_err: int,
    baseline_n: int,
    h24_err: int,
    h24_n: int,
    post_err: int,
    post_n: int,
    p_min: float = 0.99,
    rel: float = 0.25,
    absd: float = 0.005,
    min_n: int = 1000,
    draws: int = 20_000,
    seed: int = 7,
) -> BayesianEvalResult:
    """Section 7.4: Boolean/unattributed flags require both pre-window AND 24h-ago to agree."""
    if baseline_n < min_n or post_n < min_n or h24_n < min_n:
        return BayesianEvalResult(
            verdict="INCONCLUSIVE",
            p_worse=None,
            control_rate=(baseline_err / baseline_n) if baseline_n > 0 else None,
            treatment_rate=(post_err / post_n) if post_n > 0 else None,
            reason=(
                "Missing or insufficient baseline/24h reference samples for unattributed flag; "
                "cannot rule out daily traffic ramp"
            ),
        )

    vs_base = evaluate_error_rate_sli(
        baseline_err, baseline_n, post_err, post_n, p_min, rel, absd, min_n, draws=draws, seed=seed
    )
    vs_24h = evaluate_error_rate_sli(
        h24_err, h24_n, post_err, post_n, p_min, rel, absd, min_n, draws=draws, seed=seed
    )
    if vs_base.verdict == "BREACH" and vs_24h.verdict == "BREACH":
        pw = min(vs_base.p_worse or 0.0, vs_24h.p_worse or 0.0)
        return BayesianEvalResult(
            verdict="BREACH",
            p_worse=pw,
            control_rate=vs_base.control_rate,
            treatment_rate=vs_base.treatment_rate,
            reason=f"Post-change worse than both baseline and 24h-ago ({vs_base.reason})",
        )
    return BayesianEvalResult(
        verdict="OK",
        p_worse=vs_base.p_worse,
        control_rate=vs_base.control_rate,
        treatment_rate=vs_base.treatment_rate,
        reason="Post-change did not regress against both baseline and 24h-ago windows",
    )


def evaluate_latency_threshold(
    control_p95_ms: float | None,
    treatment_p95_ms: float | None,
    n_a: int,
    n_b: int,
    rel_increase: float = 0.50,
    abs_increase_ms: float = 150.0,
    min_n: int = 1000,
) -> BayesianEvalResult:
    """Section 7.4: Threshold-based p95 latency comparison (no posterior)."""
    if control_p95_ms is None or treatment_p95_ms is None:
        return BayesianEvalResult(
            verdict="BLIND",
            p_worse=None,
            control_rate=control_p95_ms,
            treatment_rate=treatment_p95_ms,
            reason="Latency telemetry missing (BLIND)",
        )
    if min(n_a, n_b) < min_n:
        return BayesianEvalResult(
            verdict="INCONCLUSIVE",
            p_worse=None,
            control_rate=control_p95_ms,
            treatment_rate=treatment_p95_ms,
            reason=f"Threshold-based check: sample size {min(n_a, n_b)} < {min_n}",
        )
    diff_ms = treatment_p95_ms - control_p95_ms
    rel_diff = diff_ms / max(control_p95_ms, 1.0)
    if diff_ms >= abs_increase_ms and rel_diff >= rel_increase:
        return BayesianEvalResult(
            verdict="BREACH",
            p_worse=None,
            control_rate=control_p95_ms,
            treatment_rate=treatment_p95_ms,
            reason=(
                f"Threshold-based p95 latency breach: {treatment_p95_ms:.1f}ms vs "
                f"{control_p95_ms:.1f}ms (+{diff_ms:.1f}ms, +{rel_diff:.0%})"
            ),
        )
    return BayesianEvalResult(
        verdict="OK",
        p_worse=None,
        control_rate=control_p95_ms,
        treatment_rate=treatment_p95_ms,
        reason=f"Threshold-based p95 latency OK: {treatment_p95_ms:.1f}ms vs {control_p95_ms:.1f}ms",
    )
