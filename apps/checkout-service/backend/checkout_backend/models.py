"""E-commerce domain Pydantic schemas for Checkout Service (no non-commerce routes)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CartItem(BaseModel):
    sku: str = Field(..., description="Stock Keeping Unit / Product ID")
    qty: int = Field(..., ge=1, description="Quantity")
    price: float = Field(..., ge=0.0, description="Unit price in USD")


class CheckoutRequest(BaseModel):
    user_id: str | None = Field(None, description="Authenticated user UUID if logged in")
    cart_items: list[CartItem] = Field(..., description="Items in the shopping cart")
    currency: str = Field("USD", description="Checkout currency code (USD, EUR, GBP)")
    is_guest: bool = Field(False, description="Whether this is a guest checkout")
    tax_region: str | None = Field(None, description="Regional tax code e.g. US_CA, US_NY, EU_DE")
    promo_code: str | None = Field(None, description="Promotional discount code e.g. SUMMER20")
    shipping_tier: str | None = Field("STANDARD", description="Fulfillment tier e.g. STANDARD, EXPRESS")
    packaging_type: str | None = Field("STANDARD_BOX", description="Packaging option")
    offset_initiative: str | None = Field(None, description="Carbon offset initiative e.g. TREES")


class CheckoutResponse(BaseModel):
    order_id: str
    total: float
    currency: str
    status: str = "completed"
    checkout_engine: str = "v1"


class OrderItemResponse(BaseModel):
    id: str
    sku: str
    qty: int
    price: float


class OrderResponse(BaseModel):
    id: str
    user_id: str | None = None
    is_guest: bool = False
    currency: str
    total: float
    status: str
    items: list[OrderItemResponse] = Field(default_factory=list)
    created_at: str | None = None


class PromoBannerConfig(BaseModel):
    enabled: bool = False
    code: str = "SUMMER20"
    headline: str = ""


class StorefrontConfigResponse(BaseModel):
    ok: bool = True
    service: str = "checkout-service"
    visitor_id: str
    promo_banner: PromoBannerConfig
    checkout_engine: str = "v1"
