"""Flagsmith Admin API HTTP client verified against Flagsmith source."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from flagtrace_api.config import Settings, get_settings

logger = logging.getLogger(__name__)


class FlagsmithError(RuntimeError):
    """Raised when a Flagsmith Admin API call fails."""


class FlagsmithClient:
    """Thin, explicit HTTP client for Flagsmith Admin API reads and writes."""

    def __init__(self, settings: Settings | None = None, transport: httpx.BaseTransport | None = None):
        self.settings = settings or get_settings()
        self.base_url = self.settings.flagsmith_url.rstrip("/")
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        token = self.settings.flagsmith_admin_token.strip()
        if token:
            if token.startswith(("Api-Key ", "Token ", "Bearer ")):
                headers["Authorization"] = token
            else:
                headers["Authorization"] = f"Api-Key {token}"
        return headers

    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self.base_url,
            headers=self._headers(),
            timeout=10.0,
            transport=self._transport,
        )

    def health_check(self) -> bool:
        """Check whether Flagsmith is reachable."""
        try:
            with self._client() as client:
                resp = client.get("/health")
                return resp.status_code < 500
        except httpx.HTTPError:
            return False

    def list_environments(self, project_id: int | None = None) -> list[dict[str, Any]]:
        pid = project_id or self.settings.flagsmith_project_id
        with self._client() as client:
            resp = client.get("/api/v1/environments/", params={"project": pid})
            resp.raise_for_status()
            data = resp.json()
            return data.get("results", data) if isinstance(data, dict) else data

    def resolve_environment(
        self, env_name_or_key: str, project_id: int | None = None
    ) -> dict[str, Any] | None:
        """Find environment metadata (id, name, api_key) by name or api_key."""
        envs = self.list_environments(project_id)
        for env in envs:
            if (
                env.get("api_key") == env_name_or_key
                or str(env.get("name", "")).lower() == env_name_or_key.lower()
                or str(env.get("id")) == str(env_name_or_key)
            ):
                return env
        return None

    def list_features(self, project_id: int | None = None) -> list[dict[str, Any]]:
        pid = project_id or self.settings.flagsmith_project_id
        with self._client() as client:
            resp = client.get(f"/api/v1/projects/{pid}/features/")
            resp.raise_for_status()
            data = resp.json()
            return data.get("results", data) if isinstance(data, dict) else data

    def resolve_feature(self, flag_name: str, project_id: int | None = None) -> dict[str, Any] | None:
        features = self.list_features(project_id)
        for feat in features:
            if feat.get("name") == flag_name:
                return feat
        return None

    def get_feature_state(
        self,
        env_name_or_key: str,
        flag_name: str,
        project_id: int | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Fetch live environment feature state + any segment overrides from Flagsmith."""
        if not self.settings.flagsmith_admin_token:
            raise FlagsmithError("FLAGSMITH_ADMIN_TOKEN is not configured")

        env_obj = self.resolve_environment(env_name_or_key, project_id)
        if not env_obj:
            raise FlagsmithError(f"Environment '{env_name_or_key}' not found in Flagsmith")
        feat_obj = self.resolve_feature(flag_name, project_id)
        if not feat_obj:
            raise FlagsmithError(f"Feature '{flag_name}' not found in Flagsmith")

        env_id = env_obj["id"]
        env_key = env_obj["api_key"]
        feature_id = feat_obj["id"]

        with self._client() as client:
            resp = client.get(
                "/api/v1/features/featurestates/",
                params={"environment": env_id, "feature": feature_id},
            )
            resp.raise_for_status()
            data = resp.json()
            states = data.get("results", data) if isinstance(data, dict) else data

        # Separate base environment state vs segment overrides
        base_state: dict[str, Any] | None = None
        segment_overrides: list[dict[str, Any]] = []
        for st in states:
            if st.get("identity") is not None:
                continue
            if st.get("feature_segment") is not None:
                segment_overrides.append(st)
            else:
                base_state = st

        if base_state is None:
            # Fallback to environment-scoped endpoint
            with self._client() as client:
                resp = client.get(
                    f"/api/v1/environments/{env_key}/featurestates/",
                    params={"feature": feature_id},
                )
                resp.raise_for_status()
                env_data = resp.json()
                env_states = env_data.get("results", env_data) if isinstance(env_data, dict) else env_data
                if env_states:
                    base_state = env_states[0]

        if base_state is None:
            raise FlagsmithError(
                f"No base feature state found for flag='{flag_name}' env='{env_name_or_key}'"
            )

        # Fetch feature-segments metadata so integer feature_segment IDs resolve to segment names & priorities
        fseg_by_id: dict[int, dict[str, Any]] = {}
        if segment_overrides:
            try:
                with self._client() as client:
                    fs_resp = client.get(
                        "/api/v1/features/feature-segments/",
                        params={"environment": env_id, "feature": feature_id},
                    )
                    if fs_resp.status_code < 400:
                        fs_data = fs_resp.json()
                        fs_items = fs_data.get("results", fs_data) if isinstance(fs_data, dict) else fs_data
                        for item in fs_items:
                            if isinstance(item, dict) and "id" in item:
                                fseg_by_id[int(item["id"])] = item
            except httpx.HTTPError:
                pass

        # Attach multivariate option metadata from feature definition if needed
        mv_opts_by_id = {opt["id"]: opt for opt in feat_obj.get("multivariate_options", []) if "id" in opt}
        for state_obj in [base_state, *segment_overrides]:
            for mv in state_obj.get("multivariate_feature_state_values", []):
                opt = mv.get("multivariate_feature_option")
                if isinstance(opt, int) and opt in mv_opts_by_id:
                    mv["multivariate_feature_option"] = {
                        "id": opt,
                        "value": mv_opts_by_id[opt].get("string_value") or mv_opts_by_id[opt].get("value"),
                    }
        for ov in segment_overrides:
            fs_ref = ov.get("feature_segment")
            if isinstance(fs_ref, int) and fs_ref in fseg_by_id:
                meta = fseg_by_id[fs_ref]
                ov["feature_segment"] = {
                    "id": fs_ref,
                    "priority": meta.get("priority", 0),
                    "segment": {
                        "id": meta.get("segment"),
                        "name": meta.get("segment_name", str(meta.get("segment", fs_ref))),
                    },
                }

        base_state.setdefault("_env_api_key", env_key)
        base_state.setdefault("_feature_obj", feat_obj)
        return base_state, segment_overrides

    def write_feature_state(
        self,
        env_name_or_key: str,
        flag_name: str,
        canonical_state: dict[str, Any],
        project_id: int | None = None,
    ) -> dict[str, Any]:
        """Apply a canonical feature state (enabled, value, multivariate weights) via Admin API."""
        live_state, _ = self.get_feature_state(env_name_or_key, flag_name, project_id)
        env_key = live_state.get("_env_api_key")
        if not env_key:
            env_obj = self.resolve_environment(env_name_or_key, project_id)
            if not env_obj:
                raise FlagsmithError(f"Environment '{env_name_or_key}' not found")
            env_key = env_obj["api_key"]

        fs_id = live_state["id"]
        feat_obj = live_state.get("_feature_obj") or {}

        # Map variant string value -> option_id and existing mv_state_value id
        existing_mv_by_val: dict[str, dict[str, Any]] = {}
        for mv in live_state.get("multivariate_feature_state_values", []):
            opt = mv.get("multivariate_feature_option")
            val = opt.get("value") or opt.get("string_value") if isinstance(opt, dict) else str(opt)
            if val is not None:
                existing_mv_by_val[str(val)] = mv

        option_id_by_val: dict[str, int] = {}
        for opt in feat_obj.get("multivariate_options", []):
            opt_val = opt.get("string_value") or opt.get("value")
            if opt_val is not None and "id" in opt:
                option_id_by_val[str(opt_val)] = int(opt["id"])

        mv_payload: list[dict[str, Any]] = []
        for var in canonical_state.get("variants", []):
            v_str = str(var["value"])
            pct = int(var["percentage_allocation"])
            existing = existing_mv_by_val.get(v_str)
            opt_id = None
            if existing:
                opt = existing.get("multivariate_feature_option")
                opt_id = opt.get("id") if isinstance(opt, dict) else opt
            if opt_id is None:
                opt_id = option_id_by_val.get(v_str)
            if opt_id is None:
                continue
            entry: dict[str, Any] = {
                "multivariate_feature_option": opt_id,
                "percentage_allocation": pct,
            }
            if existing and "id" in existing:
                entry["id"] = existing["id"]
            mv_payload.append(entry)

        payload: dict[str, Any] = {
            "enabled": bool(canonical_state.get("enabled", False)),
            "feature": live_state["feature"],
            "environment": live_state["environment"],
            "feature_state_value": canonical_state.get("value"),
        }
        if mv_payload:
            payload["multivariate_feature_state_values"] = mv_payload

        with self._client() as client:
            resp = client.put(
                f"/api/v1/environments/{env_key}/featurestates/{fs_id}/",
                json=payload,
            )
            resp.raise_for_status()
            return resp.json()

    def disable_feature(
        self,
        env_name_or_key: str,
        flag_name: str,
        project_id: int | None = None,
    ) -> dict[str, Any]:
        """Turn off a feature flag when exact restore is unavailable."""
        live_state, _ = self.get_feature_state(env_name_or_key, flag_name, project_id)
        env_key = live_state.get("_env_api_key")
        if not env_key:
            env_obj = self.resolve_environment(env_name_or_key, project_id)
            if not env_obj:
                raise FlagsmithError(f"Environment '{env_name_or_key}' not found")
            env_key = env_obj["api_key"]

        payload: dict[str, Any] = {
            "enabled": False,
            "feature": live_state["feature"],
            "environment": live_state["environment"],
            "feature_state_value": live_state.get("feature_state_value"),
        }
        with self._client() as client:
            resp = client.put(
                f"/api/v1/environments/{env_key}/featurestates/{live_state['id']}/",
                json=payload,
            )
            resp.raise_for_status()
            return resp.json()

    def list_audit_logs(self, project_id: int | None = None, page_size: int = 50) -> list[dict[str, Any]]:
        """Fetch recent project audit logs for reconciliation."""
        if not self.settings.flagsmith_admin_token:
            return []
        pid = project_id or self.settings.flagsmith_project_id
        with self._client() as client:
            resp = client.get(
                f"/api/v1/projects/{pid}/audit/",
                params={"page_size": page_size},
            )
            resp.raise_for_status()
            data = resp.json()
            return data.get("results", data) if isinstance(data, dict) else data

    def get_experiment_results(
        self, env_name_or_key: str, flag_name: str, project_id: int | None = None
    ) -> dict[str, Any] | None:
        """Fetch optional Flagsmith experiment conversion results if available."""
        if not self.settings.flagsmith_admin_token:
            return None
        try:
            env_obj = self.resolve_environment(env_name_or_key, project_id)
            if not env_obj:
                return None
            with self._client() as client:
                resp = client.get(
                    f"/api/v1/environments/{env_obj['api_key']}/experiments/results/",
                    params={"feature": flag_name},
                )
                if resp.status_code >= 400:
                    return None
                return resp.json()
        except httpx.HTTPError:
            return None
