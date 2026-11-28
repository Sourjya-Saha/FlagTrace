"""Environment configuration for the FlagTrace Track 02 AI Agent (Triage, Sandbox Fix, Copilot)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AgentConfig:
    flagtrace_api_url: str
    flagtrace_api_key: str
    flagsmith_url: str
    flagsmith_token: str
    flagsmith_server_key: str
    flagsmith_project_id: int
    openai_api_key: str
    openai_model: str
    openai_base_url: str
    repo_root: Path
    poll_interval_s: float
    agent_port: int

    @classmethod
    def from_env(cls) -> AgentConfig:
        default_root = Path(__file__).resolve().parents[3]
        repo_root = Path(os.getenv("FLAGTRACE_REPO_ROOT", str(default_root)))
        token = (
            os.getenv("FLAGSMITH_ADMIN_TOKEN")
            or os.getenv("FLAGSMITH_ADMIN_API_KEY")
            or ""
        ).strip()
        return cls(
            flagtrace_api_url=os.getenv("FLAGTRACE_API_URL", "http://localhost:8080").rstrip("/"),
            flagtrace_api_key=os.getenv("FLAGTRACE_API_KEY", "dev-flagtrace-api-key").strip(),
            flagsmith_url=os.getenv("FLAGSMITH_URL", "http://localhost:8000").rstrip("/"),
            flagsmith_token=token,
            flagsmith_server_key=os.getenv("FLAGSMITH_SERVER_KEY", "").strip(),
            flagsmith_project_id=int(os.getenv("FLAGSMITH_PROJECT_ID", "1")),
            openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
            openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip(),
            openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            repo_root=repo_root,
            poll_interval_s=float(os.getenv("AGENT_POLL_INTERVAL_S", "4.0")),
            agent_port=int(os.getenv("AGENT_PORT", "8082")),
        )
