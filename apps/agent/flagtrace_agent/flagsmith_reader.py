"""Strictly read-only Flagsmith Admin & SDK API reader (zero write permissions)."""

from __future__ import annotations

from typing import Any

import httpx

# Hard architectural invariant for Track 02: this agent NEVER writes directly to Flagsmith.
# Mutations go strictly through human-approved FlagTrace Core API endpoints.
ALLOW_FLAGSMITH_WRITES = False


class FlagsmithReadOnlyClient:
    """Read-only HTTP client for gathering Flagsmith feature, environment, audit, and user flags."""

    def __init__(
        self,
        base_url: str,
        token: str,
        project_id: int = 1,
        server_key: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token.strip()
        self.project_id = project_id
        self.server_key = server_key.strip()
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
            env_states_compact: list[dict[str, Any]] = []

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

            env_key = ""
            try:
                env_resp = await client.get(
                    "/api/v1/environments/", params={"project": self.project_id}
                )
                if env_resp.status_code == 200:
                    raw = env_resp.json()
                    items = raw.get("results", raw) if isinstance(raw, dict) else raw
                    for e in items[:10]:
                        envs_compact.append({"id": e.get("id"), "name": e.get("name")})
                        if str(e.get("name", "")).lower() == env_name.lower():
                            env_key = str(e.get("api_key") or "")
            except httpx.HTTPError:
                pass

            if env_key:
                try:
                    st_resp = await client.get(f"/api/v1/environments/{env_key}/featurestates/")
                    if st_resp.status_code == 200:
                        raw = st_resp.json()
                        items = raw.get("results", raw) if isinstance(raw, dict) else raw
                        id_to_name = {f["id"]: f["name"] for f in features_compact if "id" in f}
                        for st in items[:25]:
                            if st.get("feature_segment") or st.get("identity"):
                                continue
                            fname = id_to_name.get(st.get("feature"), str(st.get("feature")))
                            env_states_compact.append(
                                {
                                    "flag": fname,
                                    "enabled": st.get("enabled"),
                                    "value": st.get("feature_state_value"),
                                    "mv": st.get("multivariate_feature_state_values", []),
                                }
                            )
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
            "environment_states": env_states_compact,
            "recent_audit": audit_compact,
        }

    async def evaluate_identity_flags(self, identifier: str) -> list[dict[str, Any]]:
        """Read-only Flagsmith SDK identity query showing exact flags seen by a visitor."""
        if not self.server_key:
            return []
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                headers={"X-Environment-Key": self.server_key, "Accept": "application/json"},
                timeout=8.0,
                transport=self._transport,
            ) as client:
                resp = await client.get(
                    "/api/v1/identities/", params={"identifier": identifier}
                )
                if resp.status_code == 200:
                    data = resp.json()
                    flags = data.get("flags", []) if isinstance(data, dict) else []
                    return [
                        {
                            "flag": (f.get("feature") or {}).get("name"),
                            "enabled": f.get("enabled"),
                            "value": f.get("feature_state_value"),
                        }
                        for f in flags
                    ]
        except httpx.HTTPError:
            return []
        return []
