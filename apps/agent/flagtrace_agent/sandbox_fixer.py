"""Isolated sandbox bug reproduction, LLM patch drafting, and pytest verification."""

from __future__ import annotations

import ast
import difflib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import httpx

from flagtrace_agent.config import AgentConfig

logger = logging.getLogger("flagtrace.agent.sandbox")

_TARGET_REL = "apps/checkout-service/backend/checkout_backend/payment_processor.py"

_REPRO_SCRIPT = """
import sys
from fastapi.testclient import TestClient
from flagtrace import instrument
from checkout_backend import main as checkout_main

class _V2GuestFlags:
    def get_feature_value(self, name, default=None):
        return "v2" if name == "new_checkout" else default
    def is_feature_enabled(self, name, default=False):
        return name == "new_checkout"

class _V2MockClient:
    def get_identity_flags(self, identifier, traits=None):
        return _V2GuestFlags()

checkout_main.fs = instrument(_V2MockClient(), watch=["new_checkout", "checkout_*"])
client = TestClient(checkout_main.app, raise_server_exceptions=False)
resp = client.post(
    "/checkout",
    headers={"X-Visitor-Id": "sandbox-guest-repro"},
    json={
        "is_guest": True,
        "currency": "USD",
        "tax_region": "US_CA",
        "shipping_tier": "STANDARD",
        "cart_items": [{"sku": "SKU-ATELIER-COAT", "qty": 1, "price": 189.0}],
    },
)
print(f"HTTP {resp.status_code} | {resp.text[:300]}")
sys.exit(0 if resp.status_code == 200 else 1)
"""

_FIX_SYSTEM_PROMPT = """You are fixing a Python bug inside an isolated sandbox.
Replace `def _resolve_currency_symbol_v2(...)` so it safely handles `currency_info=None`
for guest checkouts while returning a currency symbol string.
Keep the function name `_resolve_currency_symbol_v2` and allow 1 or 2 arguments
`(currency_info: dict[str, Any] | None, currency: str = "USD") -> str`.
Return JSON with one key: `replacement_fn` containing ONLY the complete Python function."""

_DETERMINISTIC_PATCH_FN = '''def _resolve_currency_symbol_v2(
    currency_info: dict[str, Any] | None, currency: str = "USD"
) -> str:
    """Null-safe v2 currency resolver supporting both authenticated and guest checkouts."""
    return _resolve_currency_symbol_v1(currency_info, currency)'''


def _run_repro_check(sandbox_backend: Path) -> tuple[bool, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(sandbox_backend)
    proc = subprocess.run(
        [sys.executable, "-c", _REPRO_SCRIPT],
        cwd=str(sandbox_backend),
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    out = (proc.stdout + proc.stderr).strip()
    return proc.returncode == 0, out


def _run_sandbox_pytest(sandbox_backend: Path) -> tuple[bool, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(sandbox_backend)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "tests/test_checkout.py",
            "-k",
            "test_auth_signup_login_and_orders",
        ],
        cwd=str(sandbox_backend),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    out = (proc.stdout + proc.stderr).strip()
    return proc.returncode == 0, out


def _extract_fn_block(source: str) -> tuple[int, int, str]:
    match = re.search(
        r"(def _resolve_currency_symbol_v2\b[\s\S]*?)(?=\ndef [a-zA-Z_])",
        source,
    )
    if not match:
        raise ValueError("Target function _resolve_currency_symbol_v2 not found")
    return match.start(1), match.end(1), match.group(1).rstrip()


async def _draft_candidate_fn(
    current_fn: str,
    repro_err: str,
    cfg: AgentConfig,
    llm_transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[str, str]:
    if not cfg.openai_api_key:
        return _DETERMINISTIC_PATCH_FN, "deterministic-fallback"

    provider = "nvidia-nim" if "nvidia.com" in cfg.openai_base_url else "openai"
    req_body: dict[str, Any] = {
        "model": cfg.openai_model,
        "temperature": 0.1,
        "max_tokens": 1024,
        "messages": [
            {"role": "system", "content": _FIX_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps({"buggy_function": current_fn, "error_output": repro_err}),
            },
        ],
    }
    if provider == "openai":
        req_body["response_format"] = {"type": "json_object"}

    try:
        async with httpx.AsyncClient(
            base_url=cfg.openai_base_url,
            headers={
                "Authorization": f"Bearer {cfg.openai_api_key}",
                "Content-Type": "application/json",
            },
            timeout=35.0,
            transport=llm_transport,
        ) as http:
            resp = await http.post("/chat/completions", json=req_body)
            resp.raise_for_status()
            raw = resp.json()["choices"][0]["message"]["content"].strip()
            if raw.startswith("```"):
                raw = "\n".join(raw.splitlines()[1:-1]).strip()
            start = raw.find("{")
            end = raw.rfind("}")
            parsed = json.loads(raw[start : end + 1]) if start != -1 and end > start else {}
            candidate = str(parsed.get("replacement_fn") or "").strip()
            if candidate.startswith("```"):
                candidate = "\n".join(candidate.splitlines()[1:-1]).strip()
            ast.parse(candidate)
            if "def _resolve_currency_symbol_v2" in candidate:
                return candidate, cfg.openai_model
    except Exception as exc:  # noqa: BLE001
        logger.debug("LLM fix generation fell back cleanly: %s", exc)

    return _DETERMINISTIC_PATCH_FN, "deterministic-fallback"


async def generate_and_verify_sandbox_fix(
    incident: dict[str, Any],
    run: dict[str, Any],
    cfg: AgentConfig,
    llm_transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any] | None:
    """Reproduce guest bug in an isolated /tmp sandbox, patch, verify pytest, and return diff."""
    backend_src = cfg.repo_root / "apps" / "checkout-service" / "backend"
    target_src = cfg.repo_root / _TARGET_REL
    if not backend_src.exists() or not target_src.exists():
        return None

    with tempfile.TemporaryDirectory(prefix=f"flagtrace-sandbox-inc-{incident.get('id', 0)}-") as tmp:
        sandbox_backend = Path(tmp) / "backend"
        shutil.copytree(
            backend_src,
            sandbox_backend,
            ignore=shutil.ignore_patterns(".venv", "__pycache__", ".pytest_cache", ".ruff_cache"),
        )
        sandbox_target = sandbox_backend / "checkout_backend" / "payment_processor.py"
        original_text = sandbox_target.read_text(encoding="utf-8")

        # 1. Confirm bug reproduces BEFORE patch
        before_ok, before_out = _run_repro_check(sandbox_backend)
        if before_ok:
            # No crash to fix
            return None

        start_idx, end_idx, old_fn = _extract_fn_block(original_text)
        candidate_fn, used_model = await _draft_candidate_fn(
            old_fn, before_out, cfg, llm_transport=llm_transport
        )

        # 2. Apply candidate fix inside sandbox and test; fall back cleanly if LLM patch breaks
        for fn_code, model_label in (
            (candidate_fn, used_model),
            (_DETERMINISTIC_PATCH_FN, "deterministic-fallback"),
        ):
            patched_text = (
                original_text[:start_idx] + fn_code.rstrip() + "\n\n" + original_text[end_idx:].lstrip()
            )
            try:
                ast.parse(patched_text)
            except SyntaxError:
                continue
            sandbox_target.write_text(patched_text, encoding="utf-8")

            after_ok, after_out = _run_repro_check(sandbox_backend)
            pytest_ok, pytest_out = _run_sandbox_pytest(sandbox_backend)
            if after_ok and pytest_ok:
                diff = "".join(
                    difflib.unified_diff(
                        original_text.splitlines(keepends=True),
                        patched_text.splitlines(keepends=True),
                        fromfile=f"a/{_TARGET_REL}",
                        tofile=f"b/{_TARGET_REL}",
                    )
                )
                return {
                    "run_id": run.get("id"),
                    "model": model_label,
                    "target_file": _TARGET_REL,
                    "patch_diff": diff,
                    "repro_output": f"FAIL BEFORE FIX:\n{before_out}",
                    "verify_output": f"PASS AFTER FIX:\n{after_out}\n\n{pytest_out}",
                    "verify_passed": True,
                }

    return None
