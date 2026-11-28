"""Idempotent Flagsmith bootstrapper for FlagTrace (creates org, project, envs, flags, webhook, keys)."""

from __future__ import annotations

import os
import time
from pathlib import Path

import httpx

FLAGSMITH_URL = os.getenv("FLAGSMITH_URL", "http://localhost:8000").rstrip("/")
ADMIN_EMAIL = os.getenv("FLAGSMITH_ADMIN_EMAIL", "admin@flagtrace.local")
ADMIN_PASSWORD = os.getenv("FLAGSMITH_ADMIN_PASSWORD", "S3cureP@ss#9876!")
WEBHOOK_URL = os.getenv("FLAGTRACE_WEBHOOK_URL", "http://flagtrace-api.local:8080/hooks/flagsmith")
WEBHOOK_SECRET = os.getenv("FLAGSMITH_WEBHOOK_SECRET", "dev-webhook-secret")


def _get_or_create_token(client: httpx.Client) -> str:
    reg = client.post(
        f"{FLAGSMITH_URL}/api/v1/auth/users/",
        json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD,
            "re_password": ADMIN_PASSWORD,
            "first_name": "FlagTrace",
            "last_name": "Admin",
        },
    )
    if reg.status_code in (200, 201):
        key = reg.json().get("key")
        if key:
            return str(key)

    login = client.post(
        f"{FLAGSMITH_URL}/api/v1/auth/login/",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    login.raise_for_status()
    return str(login.json()["key"])


def _update_env_file(updates: dict[str, str]) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    env_path = repo_root / ".env"
    example_path = repo_root / ".env.example"
    if not env_path.exists() and example_path.exists():
        env_path.write_text(example_path.read_text(encoding="utf-8"), encoding="utf-8")

    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    seen: set[str] = set()
    new_lines: list[str] = []
    for line in lines:
        if "=" in line and not line.lstrip().startswith("#"):
            k, _ = line.split("=", 1)
            if k in updates:
                new_lines.append(f"{k}={updates[k]}")
                seen.add(k)
                continue
        new_lines.append(line)
    for k, v in updates.items():
        if k not in seen:
            new_lines.append(f"{k}={v}")
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def main() -> None:
    # Wait up to 45s for Flagsmith migrations & server readiness after `make reset`
    deadline = time.monotonic() + 45.0
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{FLAGSMITH_URL}/health", timeout=3.0)
            if r.status_code < 500:
                break
        except httpx.HTTPError:
            pass
        time.sleep(2.0)

    with httpx.Client(timeout=20.0) as client:
        token = _get_or_create_token(client)
        headers = {"Authorization": f"Token {token}", "Content-Type": "application/json"}

        # 1. Organisation
        orgs = client.get(f"{FLAGSMITH_URL}/api/v1/organisations/", headers=headers).json()
        results = orgs.get("results", orgs) if isinstance(orgs, dict) else orgs
        if results:
            org_id = results[0]["id"]
        else:
            org = client.post(
                f"{FLAGSMITH_URL}/api/v1/organisations/",
                headers=headers,
                json={"name": "FlagTrace"},
            )
            org.raise_for_status()
            org_id = org.json()["id"]

        # 2. Master API key
        keys_resp = client.get(
            f"{FLAGSMITH_URL}/api/v1/organisations/{org_id}/master-api-keys/", headers=headers
        )
        admin_api_key = ""
        if keys_resp.status_code == 200 and keys_resp.text.strip():
            existing = keys_resp.json()
            if isinstance(existing, dict):
                existing = existing.get("results", [])
            for k in existing:
                if k.get("name") == "flagtrace-admin":
                    admin_api_key = k.get("key", "")
        if not admin_api_key:
            created_key = client.post(
                f"{FLAGSMITH_URL}/api/v1/organisations/{org_id}/master-api-keys/",
                headers=headers,
                json={"name": "flagtrace-admin", "is_admin": True},
            )
            if created_key.status_code in (200, 201) and created_key.text.strip():
                admin_api_key = created_key.json().get("key", "")

        # 3. Project
        projects = client.get(f"{FLAGSMITH_URL}/api/v1/projects/", headers=headers).json()
        proj_list = projects.get("results", projects) if isinstance(projects, dict) else projects
        proj = next(
            (p for p in proj_list if p.get("name") in ("Checkout Service", "ShopKart")),
            None,
        )
        if not proj:
            p_resp = client.post(
                f"{FLAGSMITH_URL}/api/v1/projects/",
                headers=headers,
                json={"name": "Checkout Service", "organisation": org_id},
            )
            p_resp.raise_for_status()
            proj = p_resp.json()
        project_id = proj["id"]

        # 4. Environments (ensure production exists)
        envs = client.get(
            f"{FLAGSMITH_URL}/api/v1/environments/?project={project_id}", headers=headers
        ).json()
        env_list = envs.get("results", envs) if isinstance(envs, dict) else envs
        prod_env = next(
            (e for e in env_list if e.get("name", "").lower() == "production"), None
        )
        if not prod_env:
            e_resp = client.post(
                f"{FLAGSMITH_URL}/api/v1/environments/",
                headers=headers,
                json={"name": "production", "project": project_id},
            )
            e_resp.raise_for_status()
            prod_env = e_resp.json()
        env_api_key = prod_env["api_key"]
        # Create/reuse a server-side environment key (ser.*) for local evaluation
        server_key = env_api_key
        srv_keys = client.get(
            f"{FLAGSMITH_URL}/api/v1/environments/{env_api_key}/api-keys/", headers=headers
        )
        if srv_keys.status_code == 200 and srv_keys.text.strip():
            sk_list = srv_keys.json()
            if isinstance(sk_list, dict):
                sk_list = sk_list.get("results", [])
            found = next((k for k in sk_list if k.get("key", "").startswith("ser.")), None)
            if found:
                server_key = found["key"]
        if not server_key.startswith("ser."):
            created_sk = client.post(
                f"{FLAGSMITH_URL}/api/v1/environments/{env_api_key}/api-keys/",
                headers=headers,
                json={"name": "checkout-service-server-key"},
            )
            if created_sk.status_code in (200, 201) and created_sk.text.strip():
                server_key = created_sk.json().get("key", env_api_key)

        # 5. Features: promo_banner (boolean) and new_checkout (multivariate v1/v2)
        feats = client.get(
            f"{FLAGSMITH_URL}/api/v1/projects/{project_id}/features/", headers=headers
        ).json()
        feat_list = feats.get("results", feats) if isinstance(feats, dict) else feats
        feat_names = {f["name"] for f in feat_list}

        if "promo_banner" not in feat_names:
            client.post(
                f"{FLAGSMITH_URL}/api/v1/projects/{project_id}/features/",
                headers=headers,
                json={"name": "promo_banner", "type": "STANDARD", "default_enabled": False},
            ).raise_for_status()

        if "new_checkout" not in feat_names:
            client.post(
                f"{FLAGSMITH_URL}/api/v1/projects/{project_id}/features/",
                headers=headers,
                json={
                    "name": "new_checkout",
                    "type": "MULTIVARIATE",
                    "default_enabled": True,
                    "initial_value": "v1",
                    "multivariate_options": [
                        {"type": "unicode", "string_value": "v1", "default_percentage_allocation": 100},
                        {"type": "unicode", "string_value": "v2", "default_percentage_allocation": 0},
                    ],
                },
            ).raise_for_status()

        # 6. Webhook on production environment
        hooks = client.get(
            f"{FLAGSMITH_URL}/api/v1/environments/{env_api_key}/webhooks/", headers=headers
        )
        hook_list = hooks.json() if hooks.status_code == 200 and hooks.text.strip() else []
        if isinstance(hook_list, dict):
            hook_list = hook_list.get("results", [])
        if not any(h.get("url") == WEBHOOK_URL for h in hook_list):
            client.post(
                f"{FLAGSMITH_URL}/api/v1/environments/{env_api_key}/webhooks/",
                headers=headers,
                json={"url": WEBHOOK_URL, "enabled": True, "secret": WEBHOOK_SECRET},
            )

        updates = {
            "FLAGSMITH_PROJECT_ID": str(project_id),
            "FLAGSMITH_SERVER_KEY": server_key,
        }
        if admin_api_key:
            updates["FLAGSMITH_ADMIN_TOKEN"] = admin_api_key
            updates["FLAGSMITH_ADMIN_API_KEY"] = admin_api_key
        _update_env_file(updates)
        print(
            f"Bootstrapped Flagsmith project={project_id}, env=production, server_key={server_key[:8]}..."
        )


if __name__ == "__main__":
    main()
