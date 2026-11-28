"""Full-stack e-commerce Checkout Service FastAPI backend instrumented with Flagsmith + FlagTrace."""

from __future__ import annotations

import logging
import os
import traceback
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from flagsmith import Flagsmith
from flagtrace import FlagTraceMiddleware, instrument
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from checkout_backend.auth import (
    AuthTokenResponse,
    UserLogin,
    UserResponse,
    UserSignup,
    _users_by_email,
    _users_by_id,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from checkout_backend.models import (
    CheckoutRequest,
    CheckoutResponse,
    OrderItemResponse,
    OrderResponse,
    PromoBannerConfig,
    StorefrontConfigResponse,
)
from checkout_backend.payment_processor import calculate_total, get_user_currency_preferences

logger = logging.getLogger("checkout_service")


class _FallbackFlags:
    def get_feature_value(self, feature_name: str, default: Any = None) -> Any:
        if feature_name == "new_checkout":
            return "v1"
        return default

    def is_feature_enabled(self, feature_name: str, default: bool = False) -> bool:
        if feature_name == "new_checkout":
            return True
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
            environment_refresh_interval_seconds=2,
        )
        return instrument(client, watch=["new_checkout", "checkout_*"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("Flagsmith client init failed (%s); using fallback client", exc)
        return instrument(_FallbackClient(), watch=["new_checkout", "checkout_*"])


fs = _build_flagsmith_client()

app = FastAPI(
    title="Atelier Checkout Service API",
    description="E-commerce storefront & checkout backend instrumented with Flagsmith + FlagTrace",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(FlagTraceMiddleware, service="checkout-service")

_orders: dict[str, dict[str, Any]] = {}


def _get_visitor_id(request: Request) -> tuple[str, bool]:
    header_id = request.headers.get("X-Visitor-Id")
    if header_id:
        return header_id, False
    cookie_id = request.cookies.get("visitor_id")
    if cookie_id:
        return cookie_id, False
    return f"visitor-{uuid.uuid4().hex[:12]}", True


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return structured 500 JSON (with CORS credentials headers) on real runtime errors."""
    tb = traceback.format_exc()
    origin = request.headers.get("origin") or "http://localhost:3002"
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": "Internal Server Error",
            "type": type(exc).__name__,
            "message": f"{type(exc).__name__}: {str(exc)}",
            "traceback_tail": [line.strip() for line in tb.splitlines() if line.strip()][-5:],
        },
        headers={
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Credentials": "true",
            "Access-Control-Allow-Methods": "*",
            "Access-Control-Allow-Headers": "*",
        },
    )


@app.get("/health", tags=["Health"])
@app.get("/healthz", tags=["Health"])
@app.get("/api/health", tags=["Health"])
async def health_check() -> dict[str, Any]:
    return {
        "ok": True,
        "status": "ok",
        "service": "checkout-service",
        "timestamp": datetime.now(UTC).isoformat(),
    }


@app.get("/metrics", tags=["Metrics"])
async def metrics() -> Response:
    return PlainTextResponse(generate_latest().decode("utf-8"), media_type=CONTENT_TYPE_LATEST)


@app.get("/", response_model=StorefrontConfigResponse, tags=["Storefront"])
@app.get("/storefront", response_model=StorefrontConfigResponse, tags=["Storefront"])
async def storefront_config(request: Request, response: Response) -> StorefrontConfigResponse:
    """Evaluate Flagsmith `promo_banner` and `new_checkout` for storefront browsing."""
    visitor_id, is_new = _get_visitor_id(request)
    if is_new:
        response.set_cookie("visitor_id", visitor_id, httponly=False, samesite="lax")

    promo_enabled = False
    engine_variant = "v1"
    try:
        flags = fs.get_identity_flags(visitor_id)
        promo_enabled = bool(flags.is_feature_enabled("promo_banner"))
        val = str(flags.get_feature_value("new_checkout") or "v1")
        enabled = bool(flags.is_feature_enabled("new_checkout"))
        engine_variant = val if (enabled and val in ("v1", "v2")) else "v1"
    except Exception as exc:  # noqa: BLE001
        logger.debug("Storefront Flagsmith read failed: %s", exc)

    return StorefrontConfigResponse(
        ok=True,
        service="checkout-service",
        visitor_id=visitor_id,
        promo_banner=PromoBannerConfig(
            enabled=promo_enabled,
            code="SUMMER20",
            headline="Summer Seasonal Promotion — Apply SUMMER20 for 20% Off" if promo_enabled else "",
        ),
        checkout_engine=engine_variant,
    )


# ==========================================
# CUSTOMER AUTHENTICATION
# ==========================================


@app.post("/auth/signup", response_model=AuthTokenResponse, tags=["Authentication"])
async def signup(req: UserSignup) -> AuthTokenResponse:
    email_clean = req.email.strip().lower()
    if email_clean in _users_by_email:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        )

    user_id = str(uuid.uuid4())
    now_iso = datetime.now(UTC).isoformat()
    record = {
        "id": user_id,
        "email": email_clean,
        "name": req.name or "Customer",
        "password_hash": hash_password(req.password),
        "address": req.address or "",
        "is_guest": False,
        "created_at": now_iso,
    }
    _users_by_id[user_id] = record
    _users_by_email[email_clean] = user_id

    return AuthTokenResponse(
        access_token=create_access_token(user_id, email_clean),
        user=UserResponse(
            id=user_id,
            email=email_clean,
            name=record["name"],
            address=record["address"],
            is_guest=False,
            created_at=now_iso,
        ),
    )


@app.post("/auth/login", response_model=AuthTokenResponse, tags=["Authentication"])
async def login(req: UserLogin) -> AuthTokenResponse:
    email_clean = req.email.strip().lower()
    uid = _users_by_email.get(email_clean)
    record = _users_by_id.get(uid) if uid else None
    if not record or not verify_password(req.password, record.get("password_hash", "")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    return AuthTokenResponse(
        access_token=create_access_token(record["id"], email_clean),
        user=UserResponse(
            id=record["id"],
            email=record["email"],
            name=record.get("name", "Customer"),
            address=record.get("address"),
            is_guest=False,
            created_at=record.get("created_at"),
        ),
    )


@app.get("/auth/me", response_model=UserResponse, tags=["Authentication"])
async def get_current_user(request: Request) -> UserResponse:
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization header.",
        )
    payload = decode_access_token(auth_header.split(" ", 1)[1])
    if not payload or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
        )

    user_id = str(payload["sub"])
    record = _users_by_id.get(user_id)
    if not record:
        return UserResponse(
            id=user_id,
            email=str(payload.get("email", "")),
            name="Customer",
            is_guest=False,
        )
    return UserResponse(
        id=record["id"],
        email=record["email"],
        name=record.get("name", "Customer"),
        address=record.get("address"),
        is_guest=False,
        created_at=record.get("created_at"),
    )


# ==========================================
# E-COMMERCE CHECKOUT & ORDERS
# ==========================================


@app.post("/checkout", response_model=CheckoutResponse, tags=["Checkout"])
async def checkout(
    req: CheckoutRequest, request: Request, response: Response
) -> CheckoutResponse:
    """Process order checkout through Flagsmith-gated `new_checkout` (`v1` vs `v2`)."""
    if not req.cart_items:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cart is empty")

    visitor_id, is_new = _get_visitor_id(request)
    if is_new:
        response.set_cookie("visitor_id", visitor_id, httponly=False, samesite="lax")

    identity = visitor_id or req.user_id or "guest"
    variant = "v1"
    try:
        flags = fs.get_identity_flags(identity)
        raw_val = str(flags.get_feature_value("new_checkout") or "v1")
        enabled = bool(flags.is_feature_enabled("new_checkout"))
        variant = raw_val if (enabled and raw_val in ("v1", "v2")) else "v1"
    except Exception as exc:  # noqa: BLE001
        logger.debug("Checkout Flagsmith evaluation failed, defaulting v1: %s", exc)

    if req.is_guest:
        user_id = None
        currency_info = None
    else:
        user_id = req.user_id or "usr_demo_customer"
        currency_info = get_user_currency_preferences(user_id, req.currency)

    total = calculate_total(
        req.cart_items,
        currency_info,
        checkout_variant=variant,
        currency=req.currency,
        tax_region=req.tax_region,
        promo_code=req.promo_code,
        shipping_tier=req.shipping_tier,
        packaging_type=req.packaging_type,
        offset_initiative=req.offset_initiative,
    )

    order_id = str(uuid.uuid4())
    _orders[order_id] = {
        "id": order_id,
        "user_id": user_id,
        "is_guest": req.is_guest,
        "currency": req.currency.upper(),
        "total": total,
        "status": "completed",
        "items": [item.model_dump() for item in req.cart_items],
        "created_at": datetime.now(UTC).isoformat(),
    }

    return CheckoutResponse(
        order_id=order_id,
        total=total,
        currency=req.currency.upper(),
        status="completed",
        checkout_engine=variant,
    )


@app.get("/orders", response_model=list[OrderResponse], tags=["Orders"])
async def list_orders(
    request: Request, user_id: str | None = None
) -> list[OrderResponse]:
    effective_uid = user_id
    auth_header = request.headers.get("Authorization")
    if not effective_uid and auth_header and auth_header.startswith("Bearer "):
        payload = decode_access_token(auth_header.split(" ", 1)[1])
        if payload and "sub" in payload:
            effective_uid = str(payload["sub"])

    rows = list(_orders.values())
    if effective_uid:
        rows = [o for o in rows if o.get("user_id") == effective_uid]

    return [
        OrderResponse(
            id=o["id"],
            user_id=o.get("user_id"),
            is_guest=bool(o.get("is_guest", False)),
            currency=o["currency"],
            total=float(o["total"]),
            status=o["status"],
            items=[
                OrderItemResponse(
                    id=str(uuid.uuid4()),
                    sku=it["sku"],
                    qty=int(it["qty"]),
                    price=float(it["price"]),
                )
                for it in o.get("items", [])
            ],
            created_at=o.get("created_at"),
        )
        for o in reversed(rows)
    ]


@app.get("/orders/{order_id}", response_model=OrderResponse, tags=["Orders"])
async def get_order(order_id: str) -> OrderResponse:
    o = _orders.get(order_id)
    if not o:
        raise HTTPException(status_code=404, detail="Order not found")
    return OrderResponse(
        id=o["id"],
        user_id=o.get("user_id"),
        is_guest=bool(o.get("is_guest", False)),
        currency=o["currency"],
        total=float(o["total"]),
        status=o["status"],
        items=[
            OrderItemResponse(
                id=str(uuid.uuid4()),
                sku=it["sku"],
                qty=int(it["qty"]),
                price=float(it["price"]),
            )
            for it in o.get("items", [])
        ],
        created_at=o.get("created_at"),
    )
