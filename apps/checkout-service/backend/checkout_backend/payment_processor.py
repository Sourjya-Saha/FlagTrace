"""Real-world e-commerce pricing & payment processor gated by Flagsmith `new_checkout`."""

from __future__ import annotations

import logging
from typing import Any

from checkout_backend.models import CartItem

logger = logging.getLogger("checkout_service.payment")

DEFAULT_CURRENCY_CONFIG: dict[str, dict[str, Any]] = {
    "USD": {"symbol": "$", "rate": 1.0},
    "EUR": {"symbol": "€", "rate": 0.92},
    "GBP": {"symbol": "£", "rate": 0.79},
}

REGIONAL_TAX_RATES: dict[str, dict[str, Any]] = {
    "STANDARD": {"rate": 0.05, "jurisdiction": "International Standard"},
    "US_CA": {"rate": 0.0825, "jurisdiction": "California CDTFA"},
    "US_NY": {"rate": 0.08875, "jurisdiction": "New York DTF"},
    "EU_DE": {"rate": 0.19, "jurisdiction": "Germany BZSt"},
    "EU_FR": {"rate": 0.20, "jurisdiction": "France DGFiP"},
}

PROMO_CODE_DISCOUNTS: dict[str, dict[str, Any]] = {
    "SUMMER20": {"rate": 0.20, "description": "Summer Seasonal 20% Discount"},
    "WELCOME10": {"rate": 0.10, "description": "Welcome 10% Discount"},
    "VIP50": {"rate": 0.50, "description": "VIP Member 50% Discount"},
}

SHIPPING_TIER_RATES: dict[str, float] = {
    "STANDARD": 5.99,
    "EXPRESS": 14.99,
    "OVERNIGHT": 29.99,
    "UK_EXPRESS": 19.99,
}

CARBON_OFFSET_RATES: dict[str, float] = {
    "STANDARD": 0.0,
    "TREES": 1.25,
    "OCEAN": 2.50,
    "SOLAR": 3.75,
    "WIND": 4.00,
}

PACKAGING_TYPE_RATES: dict[str, float] = {
    "STANDARD_BOX": 0.0,
    "ECO_FRIENDLY": 3.0,
    "GIFT_WRAP": 5.0,
}


def get_user_currency_preferences(user_id: str, currency: str) -> dict[str, Any]:
    """Return customer currency profile for authenticated checkouts."""
    config = DEFAULT_CURRENCY_CONFIG.get(currency.upper(), {"symbol": "$", "rate": 1.0})
    return {
        "user_id": user_id,
        "currency": currency.upper(),
        "symbol": config["symbol"],
        "rate": config["rate"],
    }


def _resolve_currency_symbol_v1(
    currency_info: dict[str, Any] | None, currency: str = "USD"
) -> str:
    """Stable v1 resolver with safe fallback when guest checkouts omit currency_info."""
    if currency_info and isinstance(currency_info, dict) and "symbol" in currency_info:
        return str(currency_info["symbol"])
    return str(DEFAULT_CURRENCY_CONFIG.get(currency.upper(), {}).get("symbol", "$"))


def _resolve_currency_symbol_v2(currency_info: dict[str, Any] | None) -> str:
    """New v2 loyalty currency resolver: assumes currency_info dict is non-None (fails on guests)."""
    # Genuine null-dereference regression introduced in checkout v2 rollout:
    # authenticated checkouts provide currency_info, whereas guest checkouts pass None.
    return str(currency_info["symbol"])  # type: ignore[index]


def calculate_regional_tax(subtotal: float, tax_region: str | None = None) -> float:
    if not tax_region:
        return 0.0
    tax_cfg = REGIONAL_TAX_RATES.get(tax_region.upper())
    rate = float(tax_cfg["rate"]) if isinstance(tax_cfg, dict) else 0.05
    return round(subtotal * rate, 2)


def apply_promo_discount(subtotal: float, promo_code: str | None = None) -> float:
    if not promo_code:
        return 0.0
    promo_cfg = PROMO_CODE_DISCOUNTS.get(promo_code.upper())
    rate = float(promo_cfg["rate"]) if isinstance(promo_cfg, dict) else 0.0
    return round(subtotal * rate, 2)


def calculate_shipping_fee(subtotal: float, shipping_tier: str | None = None) -> float:
    if not shipping_tier:
        return 0.0
    tier = shipping_tier.upper()
    if subtotal >= 150.0 and tier == "STANDARD":
        return 0.0
    return SHIPPING_TIER_RATES.get(tier, 5.99)


def calculate_carbon_offset(offset_initiative: str | None = None) -> float:
    if not offset_initiative:
        return 0.0
    return CARBON_OFFSET_RATES.get(offset_initiative.upper(), 0.0)


def calculate_packaging_fee(packaging_type: str | None = None) -> float:
    if not packaging_type:
        return 0.0
    return PACKAGING_TYPE_RATES.get(packaging_type.upper(), 0.0)


def calculate_total(
    cart_items: list[CartItem],
    currency_info: dict[str, Any] | None,
    *,
    checkout_variant: str = "v1",
    currency: str = "USD",
    tax_region: str | None = None,
    promo_code: str | None = None,
    shipping_tier: str | None = None,
    packaging_type: str | None = None,
    offset_initiative: str | None = None,
) -> float:
    """Compute final order total using either `v1` (safe) or `v2` (buggy guest currency) path."""
    subtotal = sum(item.qty * item.price for item in cart_items)
    discount = apply_promo_discount(subtotal, promo_code)
    discounted_subtotal = max(0.0, subtotal - discount)

    carbon_fee = calculate_carbon_offset(offset_initiative)
    packaging_fee = calculate_packaging_fee(packaging_type)
    shipping_fee = calculate_shipping_fee(discounted_subtotal, shipping_tier)
    tax_amount = calculate_regional_tax(discounted_subtotal, tax_region)

    if currency_info and isinstance(currency_info, dict) and "rate" in currency_info:
        rate = float(currency_info["rate"])
    else:
        rate = float(DEFAULT_CURRENCY_CONFIG.get(currency.upper(), {}).get("rate", 1.0))

    raw_total = discounted_subtotal + tax_amount + shipping_fee + packaging_fee + carbon_fee
    total = round(raw_total * rate, 2)

    if checkout_variant == "v2":
        symbol = _resolve_currency_symbol_v2(currency_info)
    else:
        symbol = _resolve_currency_symbol_v1(currency_info, currency)

    logger.info(
        "Calculated order total (%s): %s%.2f (discount=%.2f, tax=%.2f, ship=%.2f)",
        checkout_variant,
        symbol,
        total,
        discount,
        tax_amount,
        shipping_fee,
    )
    return total
