"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the FlagTrace Core Engine API."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    database_url: str = "postgresql+psycopg://flagtrace:flagtrace@localhost:5433/flagtrace"

    flagsmith_url: str = "http://localhost:8000"
    flagsmith_admin_token: str = Field(
        default="",
        validation_alias=AliasChoices("FLAGSMITH_ADMIN_TOKEN", "FLAGSMITH_ADMIN_API_KEY"),
    )
    flagsmith_webhook_secret: str = "dev-webhook-secret"
    flagsmith_project_id: int = 1
    flagsmith_audit_poll_seconds: int = 30

    prometheus_url: str = "http://localhost:9090"
    grafana_url: str = "http://localhost:3001"

    flagtrace_policy_path: str = "flagtrace.yaml"
    flagtrace_api_key: str = "dev-flagtrace-api-key"
    flagtrace_scheduler_enabled: bool = True
    flagtrace_audit_poll_enabled: bool = True
    flagtrace_snapshot_refresh_seconds: int = 60
    flagtrace_rate_limit_seconds: int = 600  # 1 recovery per flag per 10 minutes
    flagtrace_bayesian_seed: int = 7
    flagtrace_bayesian_draws: int = 20_000
    flagtrace_agent_url: str = "http://agent:8082"

    def resolved_policy_path(self) -> Path:
        """Resolve the policy YAML path from cwd or repo root."""
        p = Path(self.flagtrace_policy_path)
        if p.exists():
            return p
        repo_root_candidate = Path(__file__).resolve().parents[3] / self.flagtrace_policy_path
        if repo_root_candidate.exists():
            return repo_root_candidate
        return p


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
