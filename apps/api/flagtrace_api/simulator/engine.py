"""Offline A/A false-alarm and fault-detection simulator matching Section 7.3."""

from __future__ import annotations

from dataclasses import dataclass
from statistics import median

import numpy as np

from flagtrace_api.stats.bayesian import evaluate_error_rate_sli


@dataclass(frozen=True)
class TrialSummary:
    trials: int
    alarms: int
    alarm_rate: float
    median_detection_s: float | None
    worst_detection_s: float | None


@dataclass(frozen=True)
class EvaluationReport:
    aa: TrialSummary
    fault_large: TrialSummary
    fault_small: TrialSummary
    low_traffic: TrialSummary
    rps_per_variant: int
    baseline_rate: float


def _simulate_rule(
    trials: int,
    rate_a: float,
    rate_b: float,
    rps_per_variant: int = 40,
    horizon_min: int = 20,
    grace_s: int = 30,
    step_s: int = 30,
    window_s: int = 300,
    required_looks: int = 3,
    p_min: float = 0.99,
    rel: float = 0.25,
    absd: float = 0.005,
    min_n: int = 1000,
    burst_cv: float = 0.0,
    seed: int = 42,
) -> TrialSummary:
    """Simulate a sliding window with periodic looks every step_s after grace_s."""
    rng = np.random.default_rng(seed)
    total_steps = (horizon_min * 60) // step_s
    window_buckets = max(1, window_s // step_s)
    req_per_step = rps_per_variant * step_s

    alarms = 0
    detection_times: list[float] = []

    for t in range(trials):
        # Pre-generate per-30s bucket counts across horizon
        if burst_cv > 0:
            p_a_steps = np.clip(rng.normal(rate_a, rate_a * burst_cv, size=total_steps), 0.0, 1.0)
            p_b_steps = np.clip(rng.normal(rate_b, rate_b * burst_cv, size=total_steps), 0.0, 1.0)
        else:
            p_a_steps = np.full(total_steps, rate_a)
            p_b_steps = np.full(total_steps, rate_b)

        ea_hist = rng.binomial(req_per_step, p_a_steps)
        eb_hist = rng.binomial(req_per_step, p_b_steps)

        consec = 0
        start_step = max(1, grace_s // step_s)
        for s in range(start_step, total_steps):
            lo = max(0, s - window_buckets + 1)
            ea = int(ea_hist[lo : s + 1].sum())
            eb = int(eb_hist[lo : s + 1].sum())
            na = int((s - lo + 1) * req_per_step)
            nb = na

            res = evaluate_error_rate_sli(
                err_a=ea,
                n_a=na,
                err_b=eb,
                n_b=nb,
                p_min=p_min,
                rel=rel,
                absd=absd,
                min_n=min_n,
                draws=4000,  # fast vectorized Beta draws for 200+ trials
                seed=seed + t * 100 + s,
            )
            if res.verdict == "BREACH":
                consec += 1
                if consec >= required_looks:
                    alarms += 1
                    detection_times.append(float((s + 1) * step_s))
                    break
            else:
                consec = 0

    return TrialSummary(
        trials=trials,
        alarms=alarms,
        alarm_rate=alarms / max(1, trials),
        median_detection_s=median(detection_times) if detection_times else None,
        worst_detection_s=max(detection_times) if detection_times else None,
    )


def run_evaluation_suite(
    aa_trials: int = 200,
    fault_trials: int = 100,
    rps_per_variant: int = 40,
    baseline_rate: float = 0.004,
    seed: int = 42,
) -> EvaluationReport:
    """Run A/A, large fault (6.8%), small fault (1.2%), and low-traffic (3 rps) suites."""
    aa = _simulate_rule(
        trials=aa_trials,
        rate_a=baseline_rate,
        rate_b=baseline_rate,
        rps_per_variant=rps_per_variant,
        seed=seed,
    )
    fault_large = _simulate_rule(
        trials=fault_trials,
        rate_a=baseline_rate,
        rate_b=0.068,
        rps_per_variant=rps_per_variant,
        seed=seed + 10_000,
    )
    fault_small = _simulate_rule(
        trials=fault_trials,
        rate_a=baseline_rate,
        rate_b=0.012,
        rps_per_variant=rps_per_variant,
        seed=seed + 20_000,
    )
    low_traffic = _simulate_rule(
        trials=min(50, fault_trials),
        rate_a=baseline_rate,
        rate_b=0.068,
        rps_per_variant=3,
        seed=seed + 30_000,
    )
    return EvaluationReport(
        aa=aa,
        fault_large=fault_large,
        fault_small=fault_small,
        low_traffic=low_traffic,
        rps_per_variant=rps_per_variant,
        baseline_rate=baseline_rate,
    )


def format_evaluation_markdown(report: EvaluationReport) -> str:
    """Format offline simulation output as a Markdown table."""

    def _fmt_time(val: float | None) -> str:
        return f"{val:.0f} s" if val is not None else "n/a"

    lines = [
        "# FlagTrace Offline Evaluation Report (Simulation)",
        "",
        f"Parameters: `{report.rps_per_variant} rps/variation`, baseline `{report.baseline_rate:.2%}`, "
        "`P(worse) >= 0.99`, `3 consecutive looks`, `min_samples = 1000`, `rel >= 25%`, `abs >= 0.5pp`.",
        "",
        "| Suite | Trials | Alarms | Rate | Median detection | Worst detection |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
        (
            f"| A/A (identical {report.baseline_rate:.2%}) | {report.aa.trials} | {report.aa.alarms} | "
            f"{report.aa.alarm_rate:.2%} | {_fmt_time(report.aa.median_detection_s)} | "
            f"{_fmt_time(report.aa.worst_detection_s)} |"
        ),
        (
            f"| Large fault (0.4% -> 6.8%) | {report.fault_large.trials} | {report.fault_large.alarms} | "
            f"{report.fault_large.alarm_rate:.1%} | {_fmt_time(report.fault_large.median_detection_s)} | "
            f"{_fmt_time(report.fault_large.worst_detection_s)} |"
        ),
        (
            f"| Smaller fault (0.4% -> 1.2%) | {report.fault_small.trials} | {report.fault_small.alarms} | "
            f"{report.fault_small.alarm_rate:.1%} | {_fmt_time(report.fault_small.median_detection_s)} | "
            f"{_fmt_time(report.fault_small.worst_detection_s)} |"
        ),
        (
            f"| Low traffic (3 rps/variation, 6.8% fault) | {report.low_traffic.trials} | "
            f"{report.low_traffic.alarms} | {report.low_traffic.alarm_rate:.1%} | "
            f"{_fmt_time(report.low_traffic.median_detection_s)} | "
            f"{_fmt_time(report.low_traffic.worst_detection_s)} |"
        ),
    ]
    return "\n".join(lines) + "\n"
