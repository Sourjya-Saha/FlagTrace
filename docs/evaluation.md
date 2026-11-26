# FlagTrace Evaluation Results

Every figure below is explicitly labelled as **Simulation** or **Live Measurement** per the blueprint standard.

## 1. Offline Simulator Evaluation (Simulation)

Command:
```bash
cd apps/api && uv run python -m flagtrace_api.simulator.cli --aa 200 --fault 100
```

Parameters: `40 rps/variation`, baseline `0.40%`, `P(worse) >= 0.99`, `3 consecutive looks` (`grace: 30s`, `step: 30s`, `window: 5m`), `min_samples = 1000`, `rel_increase >= 25%`, `abs_increase >= 0.5pp`.

| Suite | Type | Trials | Alarms | Rate | Median detection | Worst detection |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| A/A (identical 0.40%) | Simulation | 200 | 0 | 0.00% | n/a | n/a |
| Large fault (0.4% -> 6.8%) | Simulation | 100 | 100 | 100.0% | 120 s | 120 s |
| Smaller fault (0.4% -> 1.2%) | Simulation | 100 | 100 | 100.0% | 120 s | 270 s |
| Low traffic (3 rps/variation, 6.8% fault) | Simulation | 50 | 0 | 0.0% | n/a | n/a |

## 2. Live Integration Benchmarks (Pending Platform Stack)

| Metric | Target | Status |
| --- | --- | --- |
| Live A/A false-alarm rate (ShopKart + Prometheus) | <= 0.1% | Pending ShopKart + Locust integration |
| Live Scenario 1 detection delay (median / worst across 20 runs) | ~120 s at 40 rps | Pending ShopKart + Locust integration |
| Webhook processing latency (50 changes) | < 200 ms | Pending live Flagsmith webhook run |
| Restore success & conflict-block runs (20 runs, 5 conflicts) | 20/20 verified | Unit-tested; live Flagsmith runs pending |
