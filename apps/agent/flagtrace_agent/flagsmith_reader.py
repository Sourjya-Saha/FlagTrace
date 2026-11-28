"""Strictly read-only Flagsmith Admin API context reader (zero write permissions)."""

from __future__ import annotations

from typing import Any

import httpx

# Hard architectural invariant for Track 02: this sidecar NEVER writes to Flagsmith.
ALLOW_FLAGSMITH_WRITES = False


class FlagsmithReadOnlyClient:
    """Read-only HTTP client for gathering Flagsmith feature, environment, and audit context."""

    def __init__(
        self,
        base_url: str,
        token: str,
        project_id: int = 1,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token.strip()
        self.project_id = project_id
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.token:
            if self.token.startswith(("Api-Key ", "Token ", "Bearer ")):
                headers["Authorization"] = self.token
            else:
                headers["Authorization"] = f"Api-Key {self.token}"
        return headers

    async def get_compact_context(self, target_flag: str, env_name: str) -> dict[str, Any]:
        """Fetch compact read-only Flagsmith metadata for the incident flag and environment."""
        if not self.token:
            return {
                "available": False,
                "reason": "FLAGSMITH_ADMIN_TOKEN unset",
                "target_flag": target_flag,
                "env": env_name,
            }

        async with httpx.AsyncClient(
            base_url=self.base_url,
            headers=self._headers(),
            timeout=8.0,
            transport=self._transport,
        ) as client:
            features_compact: list[dict[str, Any]] = []
            envs_compact: list[dict[str, Any]] = []
            audit_compact: list[dict[str, Any]] = []

            try:
                feat_resp = await client.get(f"/api/v1/projects/{self.project_id}/features/")
                if feat_resp.status_code == 200:
                    raw = feat_resp.json()
                    items = raw.get("results", raw) if isinstance(raw, dict) else raw
                    for f in items[:25]:
                        features_compact.append(
                            {
                                "id": f.get("id"),
                                "name": f.get("name"),
                                "type": f.get("type"),
                                "default_enabled": f.get("default_enabled"),
                            }
                        )
            except httpx.HTTPError:
                pass

            try:
                env_resp = await client.get(
                    "/api/v1/environments/", params={"project": self.project_id}
                )
                if env_resp.status_code == 200:
                    raw = env_resp.json()
                    items = raw.get("results", raw) if isinstance(raw, dict) else raw
                    for e in items[:10]:
                        envs_compact.append({"id": e.get("id"), "name": e.get("name")})
            except httpx.HTTPError:
                pass

            try:
                audit_resp = await client.get(
                    f"/api/v1/projects/{self.project_id}/audit/", params={"page_size": 5}
                )
                if audit_resp.status_code == 200:
                    raw = audit_resp.json()
                    items = raw.get("results", raw) if isinstance(raw, dict) else raw
                    for item in items[:5]:
                        audit_compact.append(
                            {
                                "created_date": item.get("created_date"),
                                "log": item.get("log"),
                                "author": (item.get("author") or {}).get("email")
                                if isinstance(item.get("author"), dict)
                                else item.get("author"),
                            }
                        )
            except httpx.HTTPError:
                pass

        return {
            "available": True,
            "read_only": not ALLOW_FLAGSMITH_WRITES,
            "target_flag": target_flag,
            "env": env_name,
            "features": features_compact,
            "environments": envs_compact,
            "recent_audit": audit_compact,
        }
