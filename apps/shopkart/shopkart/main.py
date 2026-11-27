"""ShopKart FastAPI demo app instrumented with FlagTrace shim."""

from __future__ import annotations

import asyncio
import logging
import os
import random
import uuid
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from flagsmith import Flagsmith
from flagtrace import FlagTraceMiddleware, instrument
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

logger = logging.getLogger("shopkart")


class _FallbackFlags:
    def get_feature_value(self, feature_name: str, default: Any = None) -> Any:
        if feature_name == "new_checkout":
            return "v1"
        return default

    def is_feature_enabled(self, feature_name: str, default: bool = False) -> bool:
        return default


class _FallbackClient:
    def get_identity_flags(self, identifier: str, traits: dict[str, Any] | None = None) -> Any:
        return _FallbackFlags()

    def get_environment_flags(self) -> Any:
        return _FallbackFlags()


def _build_flagsmith_client() -> Any:
    server_key = os.getenv("FLAGSMITH_SERVER_KEY", "").strip()
    api_url = os.getenv("FLAGSMITH_URL", "http://localhost:8000").rstrip("/") + "/api/v1/"
    if not server_key:
        logger.warning("FLAGSMITH_SERVER_KEY not set; using fallback Flagsmith client")
        return instrument(_FallbackClient(), watch=["new_checkout", "checkout_*"])
    try:
        use_local = server_key.startswith("ser.")
        client = Flagsmith(
            environment_key=server_key,
            api_url=api_url,
            enable_local_evaluation=use_local,
            environment_refresh_interval_seconds=5,
        )
        return instrument(client, watch=["new_checkout", "checkout_*"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("Flagsmith client init failed (%s); using fallback client", exc)
        return instrument(_FallbackClient(), watch=["new_checkout", "checkout_*"])


fs = _build_flagsmith_client()

app = FastAPI(title="ShopKart", version="0.1.0")
app.add_middleware(FlagTraceMiddleware, service="shopkart")


def _get_visitor_id(request: Request) -> tuple[str, bool]:
    header_id = request.headers.get("X-Visitor-Id")
    if header_id:
        return header_id, False
    cookie_id = request.cookies.get("visitor_id")
    if cookie_id:
        return cookie_id, False
    return f"visitor-{uuid.uuid4().hex[:12]}", True


@app.get("/healthz")
async def healthz() -> dict[str, Any]:
    return {"ok": True, "service": "shopkart"}


@app.get("/metrics")
async def metrics() -> Response:
    return PlainTextResponse(generate_latest().decode("utf-8"), media_type=CONTENT_TYPE_LATEST)


@app.get("/")
async def home(request: Request, response: Response) -> dict[str, Any]:
    visitor_id, is_new = _get_visitor_id(request)
    if is_new:
        response.set_cookie("visitor_id", visitor_id, httponly=True, samesite="lax")

    promo_enabled = False
    try:
        flags = fs.get_identity_flags(visitor_id)
        promo_enabled = bool(flags.is_feature_enabled("promo_banner"))
    except Exception as exc:  # noqa: BLE001
        logger.debug("flag evaluation fallback on home: %s", exc)

    banner = "Spring Sale: 20% off!" if promo_enabled else "Welcome to ShopKart"
    return {"ok": True, "visitor_id": visitor_id, "promo_banner": promo_enabled, "banner": banner}


@app.post("/checkout")
async def checkout(request: Request, response: Response) -> dict[str, Any]:
    visitor_id, is_new = _get_visitor_id(request)
    if is_new:
        response.set_cookie("visitor_id", visitor_id, httponly=True, samesite="lax")

    variant = "v1"
    try:
        flags = fs.get_identity_flags(visitor_id)
        variant = str(flags.get_feature_value("new_checkout") or "v1")
    except Exception as exc:  # noqa: BLE001
        logger.warning("flagsmith evaluation failed, falling back to v1: %s", exc)
        variant = "v1"

    fault_mode = os.getenv("FAULT_MODE", "normal").strip().lower()
    bug_rate = float(os.getenv("BUG_RATE", "0.07"))
    latency_s = float(os.getenv("V2_LATENCY_S", "0.30"))

    if variant == "v2":
        if latency_s > 0:
            await asyncio.sleep(latency_s)
        should_error = fault_mode == "normal" or (
            fault_mode == "stage50" and os.getenv("STAGE50_FAULT", "false").lower() == "true"
        )
        if fault_mode != "latency_only" and should_error and random.random() < bug_rate:
            raise HTTPException(status_code=500, detail="checkout payment gateway timeout")

    return {"ok": True, "visitor_id": visitor_id, "variant": variant}
