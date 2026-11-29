# Bring Your Own Service to FlagTrace

FlagTrace is not tied to Atelier Store (`checkout-service`). Any Python ASGI service (FastAPI / Starlette) using Flagsmith can be onboarded in four steps — and non-Python services can integrate by emitting the same Prometheus `http_requests_total` labels.

## 1. Install the FlagTrace Shim
```bash
pip install -e sdk/python
```

## 2. Wrap Your Flagsmith Client & Add Middleware
```python
from fastapi import FastAPI
from flagsmith import Flagsmith
from flagtrace import FlagTraceMiddleware, instrument

fs = instrument(
    Flagsmith(environment_key=KEY, enable_local_evaluation=True),
    watch=["new_checkout", "checkout_*"],  # allow-listed to keep Prometheus cardinality bounded
)

app = FastAPI()
app.add_middleware(FlagTraceMiddleware, service="my-service")
```

## 3. Point Prometheus at Your `/metrics` Endpoint
Expose `/metrics` (via `prometheus_client.generate_latest()`) and add a scrape job in `deploy/prometheus/prometheus.yml` (use `host.docker.internal:<PORT>` if your app runs on the host outside Docker):
```yaml
  - job_name: my-service
    static_configs:
      - targets: ["host.docker.internal:8001"]
```

## 4. Add Ten Lines to `flagtrace.yaml`
```yaml
guardrails:
  - name: my-service-health
    flags: ["new_checkout", "checkout_*"]
    environments: ["production"]
    control: "v1"
    slis:
      - name: error_rate
        errors_query: 'sum(increase(http_requests_total{service="my-service",status=~"5..",flag="{flag}",variant="{variant}"}[{window}]))'
        total_query: 'sum(increase(http_requests_total{service="my-service",flag="{flag}",variant="{variant}"}[{window}]))'
        breach: { p_worse: 0.99, rel_increase: 0.25, abs_increase: 0.005 }
    action: { mode: approve, notify: "#incidents", approval_expiry: 15m, verify_after: 90s }
```

Start in `mode: observe`, move to `mode: notify`, and enable `mode: approve` once your attribution coverage is >= 90%.
