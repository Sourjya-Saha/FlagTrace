"""Liveness (/healthz) and Prometheus (/metrics) endpoints."""

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.orm import Session

from flagtrace_api.config import Settings, get_settings
from flagtrace_api.connectors.prometheus import PrometheusConnector
from flagtrace_api.db import get_db
from flagtrace_api.guardrails.scheduler import scheduler_manager
from flagtrace_api.policy.schema import load_policy
from flagtrace_api.schemas import HealthzOut
from flagtrace_api.snapshots.flagsmith_client import FlagsmithClient

router = APIRouter(tags=["system"])


@router.get("/healthz", response_model=HealthzOut)
def healthz(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HealthzOut:
    db_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    prom_ok = PrometheusConnector(settings).health_check()
    fs_ok = FlagsmithClient(settings).health_check()

    try:
        pol_ver = load_policy(settings.resolved_policy_path()).version
    except Exception:
        pol_ver = 0

    return HealthzOut(
        status="ok" if db_ok else "degraded",
        database=db_ok,
        prometheus=prom_ok,
        flagsmith=fs_ok,
        policy_version=pol_ver,
        scheduler_running=scheduler_manager.running,
    )


@router.get("/metrics")
def prometheus_metrics() -> Response:
    """Expose FlagTrace's own Prometheus metrics."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
