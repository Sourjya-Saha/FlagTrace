"""Tests for FlagTrace Scenario Runner CLI."""

from __future__ import annotations

import httpx
import respx
from typer.testing import CliRunner

from flagtrace_scenarios.cli import SCENARIOS, app

runner = CliRunner()


def test_list_scenarios() -> None:
    result = runner.invoke(app, ["list"])
    assert result.exit_code == 0
    for name in SCENARIOS:
        assert name in result.output


def test_unsafe_rollback_asserts_409() -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.get("http://api.local/healthz").mock(
            return_value=httpx.Response(200, json={"status": "ok"})
        )
        mock.get("http://api.local/runs").mock(
            return_value=httpx.Response(
                200, json=[{"id": 77, "flag": "new_checkout", "state": "AWAITING_OK"}]
            )
        )
        mock.post("http://api.local/runs/77/approve").mock(
            return_value=httpx.Response(409, json={"detail": "conflict"})
        )

        result = runner.invoke(
            app,
            ["run", "unsafe-rollback", "--api-url", "http://api.local", "--timeout-s", "5"],
        )
        assert result.exit_code == 0
        assert "PASS" in result.output
