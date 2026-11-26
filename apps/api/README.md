# FlagTrace Core Engine API

FastAPI + SQLAlchemy 2 + APScheduler + NumPy Bayesian guardrail service for Flagsmith.

## Local dev

```bash
uv sync --python 3.12 --extra dev
uv run pytest -v
uv run uvicorn flagtrace_api.main:app --reload --port 8080
```
