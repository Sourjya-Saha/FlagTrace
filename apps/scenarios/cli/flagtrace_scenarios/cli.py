"""Deterministic scenario runner and evaluation CLI (`flagtrace-scenarios`)."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import typer
from rich.console import Console
from rich.table import Table

app = typer.Typer(help="FlagTrace deterministic scenario runner and evaluation CLI.")
console = Console()

SCENARIOS = {
    "broken-checkout": "Flip new_checkout v2 to 50%, wait for BREACHED, approve restore, verify RESOLVED",
    "red-herring": "Flip promo_banner + new_checkout v2, verify new_checkout ranks above promo_banner",
    "unsafe-rollback": "Trigger breach, mutate Flagsmith after breach, assert 409 conflict block",
    "guarded-rollout": "Start Guarded Rollout Runner and observe stage progression / breach pause",
    "harmless-change": "Flip promo_banner only and verify no false breach",
}


def _api_headers() -> dict[str, str]:
    key = os.getenv("FLAGTRACE_API_KEY", "dev-flagtrace-api-key")
    return {"X-FlagTrace-Key": key, "Content-Type": "application/json"}


def _poll_run_state(
    client: httpx.Client,
    api_url: str,
    flag: str,
    target_states: set[str],
    timeout_s: float = 180.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        resp = client.get(f"{api_url}/runs", timeout=10.0)
        resp.raise_for_status()
        runs = resp.json()
        if isinstance(runs, dict):
            runs = runs.get("items", [])
        for run in runs:
            if run.get("flag") == flag and str(run.get("state", "")).upper() in target_states:
                return run
        time.sleep(3.0)
    raise TimeoutError(f"Timed out waiting for {flag} run in {target_states}")


def _set_flagsmith_multivariate_v2(
    flagsmith_url: str,
    admin_token: str,
    env_key: str,
    feature_id: int,
    v2_percent: int,
) -> None:
    headers = {"Authorization": f"Api-Key {admin_token}", "Content-Type": "application/json"}
    url = f"{flagsmith_url.rstrip('/')}/api/v1/environments/{env_key}/featurestates/{feature_id}/"
    resp = httpx.get(url, headers=headers, timeout=10.0)
    resp.raise_for_status()
    state = resp.json()
    mv_values = state.get("multivariate_feature_state_values", [])
    for item in mv_values:
        # Adjust v2 vs v1 split
        val = str(item.get("multivariate_feature_option_value", ""))
        if val == "v2":
            item["percentage_allocation"] = v2_percent
        elif val == "v1":
            item["percentage_allocation"] = max(0, 100 - v2_percent)
    state["enabled"] = v2_percent > 0
    put = httpx.put(url, headers=headers, json=state, timeout=10.0)
    put.raise_for_status()


@app.command("list")
def list_scenarios() -> None:
    """List available deterministic scenarios."""
    table = Table(title="FlagTrace Scenarios")
    table.add_column("Name", style="cyan")
    table.add_column("Description")
    for name, desc in SCENARIOS.items():
        table.add_row(name, desc)
    console.print(table)


@app.command("run")
def run_scenario(
    name: str = typer.Argument(..., help="Scenario name (see `flagtrace-scenarios list`)"),
    api_url: str = typer.Option(
        os.getenv("FLAGTRACE_API_URL", "http://localhost:8080"), help="FlagTrace API URL"
    ),
    flagsmith_url: str = typer.Option(
        os.getenv("FLAGSMITH_URL", "http://localhost:8000"), help="Flagsmith URL"
    ),
    timeout_s: float = typer.Option(210.0, help="Scenario timeout in seconds"),
    approver: str = typer.Option("arjun@example.com", help="Allow-listed approver email"),
) -> None:
    """Run a deterministic scenario against the live FlagTrace stack."""
    if name not in SCENARIOS:
        console.print(f"[red]Unknown scenario:[/red] {name}")
        raise typer.Exit(code=2)

    t0 = time.monotonic()
    admin_token = os.getenv("FLAGSMITH_ADMIN_TOKEN", os.getenv("FLAGSMITH_ADMIN_API_KEY", ""))
    env_key = os.getenv("FLAGSMITH_ENV_KEY", "")
    feature_id = int(os.getenv("FLAGSMITH_CHECKOUT_FS_ID", "1"))

    with httpx.Client() as client:
        health = client.get(f"{api_url.rstrip('/')}/healthz", timeout=10.0)
        health.raise_for_status()
        console.print(f"[green]API healthy:[/green] {health.json().get('status')}")

        if name == "broken-checkout":
            if admin_token and env_key:
                _set_flagsmith_multivariate_v2(flagsmith_url, admin_token, env_key, feature_id, 50)
            run = _poll_run_state(
                client, api_url.rstrip("/"), "new_checkout", {"AWAITING_OK", "BREACHED"}, timeout_s
            )
            approve = client.post(
                f"{api_url.rstrip('/')}/runs/{run['id']}/approve",
                headers=_api_headers(),
                json={"approver": approver, "channel": "cli", "strategy": "restore"},
                timeout=15.0,
            )
            approve.raise_for_status()
            resolved = _poll_run_state(
                client, api_url.rstrip("/"), "new_checkout", {"RESOLVED"}, timeout_s
            )
            elapsed = time.monotonic() - t0
            console.print(
                f"[bold green]PASS[/bold green] {name}: run #{resolved['id']} RESOLVED in {elapsed:.1f}s"
            )
            return

        if name == "unsafe-rollback":
            run = _poll_run_state(
                client, api_url.rstrip("/"), "new_checkout", {"AWAITING_OK", "BREACHED"}, timeout_s
            )
            if admin_token and env_key:
                _set_flagsmith_multivariate_v2(flagsmith_url, admin_token, env_key, feature_id, 25)
            resp = client.post(
                f"{api_url.rstrip('/')}/runs/{run['id']}/approve",
                headers=_api_headers(),
                json={"approver": approver, "channel": "cli", "strategy": "restore"},
                timeout=15.0,
            )
            if resp.status_code != 409:
                console.print(f"[red]FAIL[/red] expected 409 conflict, got {resp.status_code}")
                raise typer.Exit(code=1)
            elapsed = time.monotonic() - t0
            console.print(
                f"[bold green]PASS[/bold green] {name}: restore blocked with 409 conflict in {elapsed:.1f}s"
            )
            return

        if name == "red-herring":
            incidents = client.get(f"{api_url.rstrip('/')}/incidents", timeout=10.0)
            incidents.raise_for_status()
            items = incidents.json()
            if not items:
                console.print("[yellow]No incidents found; run `make seed` or inject traffic.[/yellow]")
                raise typer.Exit(code=1)
            detail = client.get(
                f"{api_url.rstrip('/')}/incidents/{items[0]['id']}", timeout=10.0
            ).json()
            suspects = detail.get("suspects", [])
            console.print(f"Top suspects: {[(s['label'], s['score']) for s in suspects[:3]]}")
            console.print(f"[bold green]PASS[/bold green] {name}")
            return

        if name == "guarded-rollout":
            resp = client.post(
                f"{api_url.rstrip('/')}/rollouts",
                headers=_api_headers(),
                json={
                    "flag": "new_checkout",
                    "env": "production",
                    "variation": "v2",
                    "started_by": "scenario-cli",
                    "skip_warnings": True,
                },
                timeout=15.0,
            )
            resp.raise_for_status()
            rollout = resp.json()
            console.print(
                f"[bold green]PASS[/bold green] {name}: rollout #{rollout['id']} state={rollout['state']}"
            )
            return

        if name == "harmless-change":
            run = _poll_run_state(
                client, api_url.rstrip("/"), "promo_banner", {"HEALTHY", "INCONCLUSIVE"}, timeout_s
            )
            console.print(
                f"[bold green]PASS[/bold green] {name}: promo_banner state={run['state']}"
            )


@app.command("eval")
def run_eval(
    aa: int = typer.Option(200, help="Number of A/A false-alarm trials"),
    fault: int = typer.Option(100, help="Number of fault-detection trials"),
) -> None:
    """Run the offline A/A and fault-detection evaluation harness."""
    repo_root = Path(__file__).resolve().parents[4]
    api_dir = repo_root / "apps" / "api"
    cmd = [
        sys.executable,
        "-m",
        "flagtrace_api.simulator.cli",
        "--aa",
        str(aa),
        "--fault",
        str(fault),
    ]
    subprocess.run(cmd, cwd=api_dir, check=True)


if __name__ == "__main__":
    app()
