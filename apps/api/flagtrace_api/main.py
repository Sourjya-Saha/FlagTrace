"""FastAPI application entrypoint and OpenAPI generator."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from flagtrace_api.db import Base, get_engine
from flagtrace_api.guardrails.scheduler import scheduler_manager
from flagtrace_api.routers import (
    copilot,
    events,
    export,
    hooks,
    incidents,
    policy,
    rollouts,
    runs,
    system,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=get_engine())
    scheduler_manager.start()
    try:
        yield
    finally:
        scheduler_manager.stop()


def create_app(use_lifespan: bool = True) -> FastAPI:
    """Construct the FlagTrace Core Engine FastAPI application."""
    app = FastAPI(
        title="FlagTrace Core Engine API",
        version="0.1.0",
        description=(
            "Open-source reliability layer for Flagsmith: verified change collector, "
            "provenance-aware snapshots, Bayesian guardrail evidence, conflict-safe revert, "
            "recovery verification, and Guarded Rollout Runner."
        ),
        lifespan=lifespan if use_lifespan else None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(hooks.router)
    app.include_router(events.router)
    app.include_router(incidents.router)
    app.include_router(copilot.router)
    app.include_router(runs.router)
    app.include_router(rollouts.router)
    app.include_router(policy.router)
    app.include_router(export.router)
    app.include_router(system.router)

    return app


app = create_app()
