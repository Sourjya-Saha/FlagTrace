"""F17 Experiment Reliability Lens: per-variation reliability next to optional conversion."""

from __future__ import annotations

from flagtrace_api.config import Settings, get_settings
from flagtrace_api.connectors.prometheus import PrometheusConnector
from flagtrace_api.policy.schema import FlagTracePolicy, load_policy
from flagtrace_api.schemas import ExperimentLensOut, ExperimentVariationMetrics
from flagtrace_api.snapshots.flagsmith_client import FlagsmithClient
from flagtrace_api.stats.bayesian import evaluate_error_rate_sli


def build_experiment_lens(
    policy: FlagTracePolicy | None = None,
    prom: PrometheusConnector | None = None,
    flagsmith: FlagsmithClient | None = None,
    settings: Settings | None = None,
) -> list[ExperimentLensOut]:
    """Evaluate reliability SLIs per variation for each policy-configured experiment flag."""
    cfg = settings or get_settings()
    pol = policy or load_policy(cfg.resolved_policy_path())
    prom_conn = prom or PrometheusConnector(cfg)
    fs_client = flagsmith or FlagsmithClient(cfg)

    outputs: list[ExperimentLensOut] = []
    for exp in pol.experiments:
        guardrail = pol.get_guardrail(exp.guardrail)
        if guardrail is None:
            continue
        params = pol.effective_params(guardrail)
        window = params["window"]
        err_sli = next((s for s in guardrail.slis if not s.threshold_only), None)
        lat_sli = next((s for s in guardrail.slis if s.threshold_only and s.latency_query), None)

        # Optional Flagsmith conversion API (only shown if returned; never recomputed)
        fs_exp = fs_client.get_experiment_results(exp.environment, exp.flag)
        conv_by_variant: dict[str, float] = {}
        if isinstance(fs_exp, dict):
            for item in fs_exp.get("results", []):
                v_name = item.get("variant") or item.get("value")
                rate = item.get("conversion_rate")
                if v_name is not None and rate is not None:
                    conv_by_variant[str(v_name)] = float(rate)

        variations: list[ExperimentVariationMetrics] = []
        ctrl_ea, ctrl_na = 0, 0
        ctrl_rate: float | None = None
        ctrl_lat: float | None = None

        if err_sli and err_sli.errors_query and err_sli.total_query:
            r_c, d_c, ctrl_ea, ctrl_na, _ = prom_conn.fetch_error_counts(
                err_sli.errors_query, err_sli.total_query, exp.flag, exp.control, window
            )
            if r_c and d_c and ctrl_na > 0:
                ctrl_rate = ctrl_ea / ctrl_na
        if lat_sli and lat_sli.latency_query:
            r_lc, d_lc, ctrl_lat, _ = prom_conn.fetch_latency_ms(
                lat_sli.latency_query, exp.flag, exp.control, window
            )
            if not (r_lc and d_lc):
                ctrl_lat = None

        variations.append(
            ExperimentVariationMetrics(
                variation=exp.control,
                is_control=True,
                n=ctrl_na,
                errors=ctrl_ea,
                error_rate=ctrl_rate,
                p_worse=None,
                p95_latency_ms=ctrl_lat,
                conversion_rate=conv_by_variant.get(exp.control),
                reliability_status="CONTROL" if ctrl_na > 0 else "BLIND",
                note="Control baseline" if ctrl_na > 0 else "No telemetry for control variation",
            )
        )

        any_worse = False
        for treat in exp.treatments:
            ea, na = 0, 0
            t_rate: float | None = None
            t_lat: float | None = None
            pw: float | None = None
            status = "INCONCLUSIVE"
            note = "Waiting for telemetry"

            if err_sli and err_sli.errors_query and err_sli.total_query:
                r_t, d_t, ea, na, _ = prom_conn.fetch_error_counts(
                    err_sli.errors_query, err_sli.total_query, exp.flag, treat, window
                )
                if not r_t or not d_t:
                    status = "BLIND"
                    note = "Prometheus unreachable or empty for treatment"
                else:
                    res = evaluate_error_rate_sli(
                        err_a=ctrl_ea,
                        n_a=ctrl_na,
                        err_b=ea,
                        n_b=na,
                        p_min=err_sli.breach.p_worse or 0.99,
                        rel=err_sli.breach.rel_increase,
                        absd=err_sli.breach.abs_increase or 0.005,
                        min_n=params["min_samples"],
                        draws=cfg.flagtrace_bayesian_draws,
                        seed=cfg.flagtrace_bayesian_seed,
                    )
                    t_rate = res.treatment_rate
                    pw = res.p_worse
                    note = res.reason
                    if res.verdict == "BREACH":
                        status = "WORSE"
                        any_worse = True
                    elif res.verdict == "OK":
                        status = "OK"
                    else:
                        status = "INCONCLUSIVE"

            if lat_sli and lat_sli.latency_query:
                r_lt, d_lt, t_lat, _ = prom_conn.fetch_latency_ms(
                    lat_sli.latency_query, exp.flag, treat, window
                )
                if not (r_lt and d_lt):
                    t_lat = None

            variations.append(
                ExperimentVariationMetrics(
                    variation=treat,
                    is_control=False,
                    n=na,
                    errors=ea,
                    error_rate=t_rate,
                    p_worse=pw,
                    p95_latency_ms=t_lat,
                    conversion_rate=conv_by_variant.get(treat),
                    reliability_status=status,  # type: ignore[arg-type]
                    note=note,
                )
            )

        rec = (
            "Pause or reduce treatment exposure pending investigation."
            if any_worse
            else "No reliability regression detected across experiment variations."
        )
        outputs.append(
            ExperimentLensOut(
                flag=exp.flag,
                environment=exp.environment,
                guardrail=exp.guardrail,
                recommendation=rec,
                variations=variations,
            )
        )
    return outputs
