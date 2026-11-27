"""Polls FlagTrace GET /events and posts markers to Grafana /api/annotations."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("flagtrace.annotator")


def _to_epoch_ms(ts_str: str | None) -> int:
    if not ts_str:
        return int(datetime.now().timestamp() * 1000)
    dt = datetime.fromisoformat(ts_str)
    return int(dt.timestamp() * 1000)


def load_cursor(path: Path) -> dict[str, int]:
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return {
                "after_id": int(data.get("after_id", 0)),
                "last_ext_id": int(data.get("last_ext_id", 0)),
            }
        except (OSError, ValueError, TypeError) as exc:
            logger.debug("cursor load failed, resetting: %s", exc)
    return {"after_id": 0, "last_ext_id": 0}


def save_cursor(path: Path, cursor: dict[str, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cursor), encoding="utf-8")


def build_flag_annotation(ev: dict[str, Any]) -> dict[str, Any]:
    flag = ev.get("flag", "unknown")
    env = ev.get("env", "production")
    action = ev.get("action", "updated")
    actor = ev.get("actor", "unknown")
    source = ev.get("source", "webhook")
    ts_ms = _to_epoch_ms(ev.get("source_ts") or ev.get("received_at"))
    kind = "recovery" if "restore" in action or "revert" in action else "flag"
    return {
        "time": ts_ms,
        "tags": ["flagtrace", f"flag:{flag}", f"env:{env}", f"kind:{kind}"],
        "text": f"{flag} ({env}) {action} by {actor} [{source}]",
    }


def build_external_annotation(ext: dict[str, Any]) -> dict[str, Any]:
    kind = ext.get("kind", "deploy")
    service = ext.get("service", "app")
    env = ext.get("env", "production")
    ref = ext.get("ref", "")
    actor = ext.get("actor", "ci")
    ts_ms = _to_epoch_ms(ext.get("ts") or ext.get("created_at"))
    return {
        "time": ts_ms,
        "tags": ["flagtrace", f"service:{service}", f"env:{env}", f"kind:{kind}"],
        "text": f"{kind}: {service} {ref} by {actor}",
    }


async def post_annotation(
    client: httpx.AsyncClient,
    grafana_url: str,
    grafana_token: str,
    payload: dict[str, Any],
) -> None:
    headers: dict[str, str] = {"Content-Type": "application/json"}
    auth = None
    if grafana_token:
        headers["Authorization"] = f"Bearer {grafana_token}"
    else:
        auth = (
            os.getenv("GRAFANA_USER", "admin"),
            os.getenv("GRAFANA_PASSWORD", "admin"),
        )
    resp = await client.post(
        f"{grafana_url.rstrip('/')}/api/annotations",
        json=payload,
        headers=headers,
        auth=auth,
        timeout=10.0,
    )
    resp.raise_for_status()


async def poll_once(
    client: httpx.AsyncClient,
    api_url: str,
    grafana_url: str,
    grafana_token: str,
    cursor: dict[str, int],
) -> dict[str, int]:
    resp = await client.get(
        f"{api_url.rstrip('/')}/events",
        params={"after_id": cursor["after_id"], "limit": 50},
        timeout=10.0,
    )
    resp.raise_for_status()
    data = resp.json()

    new_after = cursor["after_id"]
    for ev in data.get("events", []):
        ev_id = int(ev["id"])
        if ev_id > cursor["after_id"]:
            ann = build_flag_annotation(ev)
            await post_annotation(client, grafana_url, grafana_token, ann)
            new_after = max(new_after, ev_id)

    new_ext = cursor["last_ext_id"]
    for ext in data.get("external_events", []):
        ext_id = int(ext["id"])
        if ext_id > cursor["last_ext_id"]:
            ann = build_external_annotation(ext)
            await post_annotation(client, grafana_url, grafana_token, ann)
            new_ext = max(new_ext, ext_id)

    return {"after_id": new_after, "last_ext_id": new_ext}


async def run_loop() -> None:
    api_url = os.getenv("FLAGTRACE_API_URL", "http://flagtrace-api:8080")
    grafana_url = os.getenv("GRAFANA_URL", "http://grafana:3000")
    grafana_token = os.getenv("GRAFANA_TOKEN", "").strip()
    interval = float(os.getenv("ANNOTATOR_POLL_SECONDS", "3"))
    cursor_path = Path(os.getenv("ANNOTATOR_CURSOR_PATH", "/tmp/annotator_cursor.json"))

    cursor = load_cursor(cursor_path)
    logger.info("Starting FlagTrace Grafana annotator (api=%s, grafana=%s)", api_url, grafana_url)

    async with httpx.AsyncClient() as client:
        while True:
            try:
                updated = await poll_once(client, api_url, grafana_url, grafana_token, cursor)
                if updated != cursor:
                    cursor = updated
                    save_cursor(cursor_path, cursor)
            except Exception as exc:  # noqa: BLE001
                logger.warning("annotator poll cycle failed: %s", exc)
            await asyncio.sleep(interval)


def main() -> None:
    asyncio.run(run_loop())


if __name__ == "__main__":
    main()
