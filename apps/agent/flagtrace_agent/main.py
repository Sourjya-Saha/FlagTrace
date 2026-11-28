"""Async sidecar loop (AI triage + sandbox fixer) + Track 02 Copilot HTTP server."""

from __future__ import annotations

import asyncio
import logging

import httpx
import uvicorn

from flagtrace_agent.config import AgentConfig
from flagtrace_agent.flagsmith_reader import FlagsmithReadOnlyClient
from flagtrace_agent.sandbox_fixer import generate_and_verify_sandbox_fix
from flagtrace_agent.server import app as copilot_app
from flagtrace_agent.triager import triage_incident

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("flagtrace.agent")


async def process_pending_incidents(
    cfg: AgentConfig,
    api_transport: httpx.AsyncBaseTransport | None = None,
    fs_client: FlagsmithReadOnlyClient | None = None,
    llm_transport: httpx.AsyncBaseTransport | None = None,
    enable_sandbox_fix: bool = True,
) -> int:
    """Poll open awaiting runs, attach AI triage brief, and verify sandbox fix proposals."""
    processed = 0
    headers = {"X-FlagTrace-Key": cfg.flagtrace_api_key, "Content-Type": "application/json"}
    async with httpx.AsyncClient(
        base_url=cfg.flagtrace_api_url,
        headers=headers,
        timeout=30.0,
        transport=api_transport,
    ) as http:
        runs_resp = await http.get("/runs", params={"state": "AWAITING_OK", "limit": 20})
        runs_resp.raise_for_status()
        runs = runs_resp.json()
        if isinstance(runs, dict):
            runs = runs.get("items", [])

        seen_incidents: set[int] = set()
        for run in runs:
            inc_id = run.get("incident_id")
            if not inc_id or inc_id in seen_incidents:
                continue
            seen_incidents.add(int(inc_id))

            inc_resp = await http.get(f"/incidents/{inc_id}")
            if inc_resp.status_code != 200:
                continue
            incident = inc_resp.json()

            if incident.get("triage") is None:
                brief = await triage_incident(
                    incident=incident,
                    run=run,
                    cfg=cfg,
                    fs_client=fs_client,
                    llm_transport=llm_transport,
                )
                save_resp = await http.post(f"/incidents/{inc_id}/triage", json=brief)
                if save_resp.status_code < 400:
                    processed += 1
                    logger.info(
                        "Attached AI triage brief to incident #%s (run #%s, mode=%s)",
                        inc_id,
                        run.get("id"),
                        brief.get("source_mode"),
                    )

            if enable_sandbox_fix and incident.get("fix_proposal") is None:
                fix = await generate_and_verify_sandbox_fix(
                    incident=incident,
                    run=run,
                    cfg=cfg,
                    llm_transport=llm_transport,
                )
                if fix is not None:
                    fix_resp = await http.post(f"/incidents/{inc_id}/fix", json=fix)
                    if fix_resp.status_code < 400:
                        processed += 1
                        logger.info(
                            "Attached verified sandbox fix proposal to incident #%s (model=%s, pass=%s)",
                            inc_id,
                            fix.get("model"),
                            fix.get("verify_passed"),
                        )
    return processed


async def _poll_loop(cfg: AgentConfig) -> None:
    while True:
        try:
            await process_pending_incidents(cfg)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Triage loop iteration failed: %s", exc)
        await asyncio.sleep(cfg.poll_interval_s)


async def run_agent() -> None:
    cfg = AgentConfig.from_env()
    logger.info(
        "FlagTrace Track 02 Agent starting (model=%s, port=%s, repo_root=%s)",
        cfg.openai_model,
        cfg.agent_port,
        cfg.repo_root,
    )
    uv_config = uvicorn.Config(
        copilot_app, host="0.0.0.0", port=cfg.agent_port, log_level="warning"
    )
    server = uvicorn.Server(uv_config)
    await asyncio.gather(_poll_loop(cfg), server.serve())


def main() -> None:
    asyncio.run(run_agent())


if __name__ == "__main__":
    main()
