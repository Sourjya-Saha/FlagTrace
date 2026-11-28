"""FastAPI HTTP server exposing Track 02 Copilot endpoints for FlagTrace API."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel

from flagtrace_agent.config import AgentConfig
from flagtrace_agent.copilot import handle_copilot_prompt

app = FastAPI(title="FlagTrace Track 02 Agent Server", version="0.1.0")


class CopilotAskRequest(BaseModel):
    prompt: str
    env: str = "production"


@app.get("/healthz")
async def healthz() -> dict[str, Any]:
    return {"ok": True, "service": "flagtrace-agent"}


@app.post("/copilot/ask")
async def copilot_ask(body: CopilotAskRequest) -> dict[str, Any]:
    cfg = AgentConfig.from_env()
    return await handle_copilot_prompt(body.prompt, body.env, cfg)
