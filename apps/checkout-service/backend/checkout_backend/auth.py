"""Customer authentication helpers (PBKDF2-SHA256 + JWT) for Checkout Service."""

from __future__ import annotations

import hashlib
import os
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from pydantic import BaseModel, Field

JWT_SECRET = os.getenv("JWT_SECRET", "flagtrace_checkout_service_jwt_dev_secret_key_2026")
JWT_ALGORITHM = "HS256"
JWT_EXPIRATION_HOURS = 72

_users_by_id: dict[str, dict[str, Any]] = {}
_users_by_email: dict[str, str] = {}


class UserSignup(BaseModel):
    email: str = Field(..., description="Customer email address")
    password: str = Field(..., min_length=6, description="Password (min 6 characters)")
    name: str | None = "Customer"
    address: str | None = None


class UserLogin(BaseModel):
    email: str = Field(..., description="Customer email address")
    password: str


class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    address: str | None = None
    is_guest: bool = False
    created_at: str | None = None


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    user: UserResponse


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    pw_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000,
    ).hex()
    return f"{salt}${pw_hash}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, pw_hash = stored_hash.split("$", 1)
        test_hash = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            100_000,
        ).hex()
        return secrets.compare_digest(pw_hash, test_hash)
    except Exception:
        return False


def create_access_token(user_id: str, email: str) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": user_id,
        "email": email,
        "iat": now,
        "exp": now + timedelta(hours=JWT_EXPIRATION_HOURS),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any] | None:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except Exception:
        return None
