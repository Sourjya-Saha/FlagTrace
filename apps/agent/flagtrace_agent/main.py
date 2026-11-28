"""Async sidecar loop polling awaiting FlagTrace runs and posting read-only AI triage briefs."""

from __future__ import annotations

import asyncio
import logging

import httpx

from flagtrace_agent.config import AgentConfig
from flagtrace_agent.flagsmith_reader import FlagsmithReadOnlyClient
from flagtrace_agent.triager import triage_incident

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("flagtrace.agent")


async def process_pending_incidents(
    cfg: AgentConfig,
    api_transport: httpx.AsyncBaseTransport | None = None,
    fs_client: FlagsmithReadOnlyClient | None = None,
    llm_transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """Poll open awaiting runs once and attach triage briefs to incidents that lack one."""
    processed = 0
    headers = {"X-FlagTrace-Key": cfg.flagtrace_api_key, "Content-Type": "application/json"}
    async with httpx.AsyncClient(
        base_url=cfg.flagtrace_api_url,
        headers=headers,
        timeout=15.0,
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
            if run.get("triage") is not None:
                continue

            inc_resp = await http.get(f"/incidents/{inc_id}")
            if inc_resp.status_code != 200:
                continue
            incident = inc_resp.json()
            if incident.get("triage") is not None:
                continue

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
    return processed


async def run_agent() -> None:
    cfg = AgentConfig.from_env()
    logger.info(
        "FlagTrace read-only AI Triage Sidecar starting (model=%s, repo_root=%s)",
        cfg.openai_model,
        cfg.repo_root,
    )
    while True:
        try:
            await process_pending_incidents(cfg)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Triage loop iteration failed: %s", exc)
        await asyncio.sleep(cfg.poll_interval_s)


def main() -> None:
    asyncio.run(run_agent())


if __name__ == "__main__":
    main()
