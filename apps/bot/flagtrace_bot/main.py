"""Async Slack Bolt Socket Mode bot for FlagTrace approvals."""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

import httpx
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from slack_bolt.async_app import AsyncApp

from flagtrace_bot.cards import build_approval_blocks, build_outcome_blocks, build_triage_blocks

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("flagtrace.bot")


def _api_headers() -> dict[str, str]:
    api_key = os.getenv("FLAGTRACE_API_KEY", "dev-flagtrace-api-key")
    return {"X-FlagTrace-Key": api_key, "Content-Type": "application/json"}


async def _resolve_user_email(client: Any, user_id: str) -> str:
    try:
        info = await client.users_info(user=user_id)
        profile = info.get("user", {}).get("profile", {})
        email = profile.get("email")
        if email:
            return str(email)
        return str(info.get("user", {}).get("name", user_id))
    except Exception:  # noqa: BLE001
        return user_id


async def _submit_decision(
    api_url: str,
    run_id: int,
    action: str,
    approver: str,
    strategy: str = "restore",
    confirm_conflict: bool = False,
) -> tuple[int, dict[str, Any]]:
    endpoint = "approve" if action == "approve" else "dismiss"
    payload: dict[str, Any] = {"approver": approver, "channel": "slack"}
    if action == "approve":
        payload["strategy"] = strategy
        payload["confirm_conflict"] = confirm_conflict
    else:
        payload["reason"] = "Dismissed via Slack"

    async with httpx.AsyncClient() as http:
        resp = await http.post(
            f"{api_url.rstrip('/')}/runs/{run_id}/{endpoint}",
            headers=_api_headers(),
            json=payload,
            timeout=15.0,
        )
        try:
            body = resp.json()
        except Exception:  # noqa: BLE001
            body = {"detail": resp.text}
        return resp.status_code, body


def create_bolt_app(
    bot_token: str,
    api_url: str,
    ui_url: str,
    grafana_url: str,
) -> AsyncApp:
    app = AsyncApp(token=bot_token)

    async def _handle_decision(
        ack: Any,
        body: dict[str, Any],
        client: Any,
        action: str,
        strategy: str = "restore",
        confirm_conflict: bool = False,
    ) -> None:
        await ack()
        user_id = body["user"]["id"]
        channel_id = body["channel"]["id"]
        message_ts = body["message"]["ts"]
        run_id = int(body["actions"][0]["value"])
        approver = await _resolve_user_email(client, user_id)

        status, resp_body = await _submit_decision(
            api_url=api_url,
            run_id=run_id,
            action=action,
            approver=approver,
            strategy=strategy,
            confirm_conflict=confirm_conflict,
        )

        if status == 403:
            await client.chat_postEphemeral(
                channel=channel_id,
                user=user_id,
                text=f"Denied: `{approver}` is not on the FlagTrace approver allow-list.",
            )
            return

        if status == 410:
            await client.chat_postEphemeral(
                channel=channel_id,
                user=user_id,
                text="Approval window has expired for this guardrail run.",
            )
            return

        if status == 409:
            await client.chat_postEphemeral(
                channel=channel_id,
                user=user_id,
                text="Conflict detected: flag state changed after the breach.",
                blocks=[
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": (
                                ":warning: *Conflict detected:* Flag state changed after the breach. "
                                "Review in Recovery Center or confirm override."
                            ),
                        },
                    },
                    {
                        "type": "actions",
                        "elements": [
                            {
                                "type": "button",
                                "text": {"type": "plain_text", "text": "Confirm anyway"},
                                "style": "danger",
                                "action_id": "flagtrace_confirm_conflict",
                                "value": str(run_id),
                            }
                        ],
                    },
                ],
            )
            return

        if status >= 400:
            await client.chat_postEphemeral(
                channel=channel_id,
                user=user_id,
                text=f"FlagTrace API error ({status}): {resp_body}",
            )
            return

        outcome = "RECOVERY STARTED" if action == "approve" else "DISMISSED"
        await client.chat_update(
            channel=channel_id,
            ts=message_ts,
            text=f"FlagTrace Run #{run_id} — {outcome}",
            blocks=build_outcome_blocks(run_id, outcome, approver),
        )

    @app.action("flagtrace_approve")
    async def on_approve(ack: Any, body: dict[str, Any], client: Any) -> None:
        await _handle_decision(ack, body, client, action="approve", strategy="restore")

    @app.action("flagtrace_disable")
    async def on_disable(ack: Any, body: dict[str, Any], client: Any) -> None:
        await _handle_decision(ack, body, client, action="approve", strategy="disable")

    @app.action("flagtrace_confirm_conflict")
    async def on_confirm_conflict(ack: Any, body: dict[str, Any], client: Any) -> None:
        await _handle_decision(
            ack, body, client, action="approve", strategy="restore", confirm_conflict=True
        )

    @app.action("flagtrace_dismiss")
    async def on_dismiss(ack: Any, body: dict[str, Any], client: Any) -> None:
        await _handle_decision(ack, body, client, action="dismiss")

    return app


async def poll_and_notify(
    bolt_app: AsyncApp,
    api_url: str,
    channel: str,
    ui_url: str,
    grafana_url: str,
    interval: float = 3.0,
) -> None:
    async with httpx.AsyncClient() as http:
        while True:
            try:
                resp = await http.get(
                    f"{api_url.rstrip('/')}/runs",
                    params={"state": "awaiting_approval", "notified": "false"},
                    timeout=10.0,
                )
                if resp.status_code == 200:
                    runs = resp.json()
                    if isinstance(runs, dict):
                        runs = runs.get("items", [])
                    for run in runs:
                        blocks = build_approval_blocks(run, ui_url, grafana_url)
                        await bolt_app.client.chat_postMessage(
                            channel=channel,
                            text=f"FlagTrace guardrail breach on {run.get('flag')}",
                            blocks=blocks,
                        )
                        await http.post(
                            f"{api_url.rstrip('/')}/runs/{run['id']}/notified",
                            headers=_api_headers(),
                            timeout=10.0,
                        )
                        if isinstance(run.get("triage"), dict) and run.get("incident_id"):
                            await http.post(
                                f"{api_url.rstrip('/')}/incidents/{run['incident_id']}/triage/notified",
                                headers=_api_headers(),
                                timeout=10.0,
                            )

                triage_resp = await http.get(
                    f"{api_url.rstrip('/')}/runs",
                    params={"state": "awaiting_approval", "limit": 20},
                    timeout=10.0,
                )
                if triage_resp.status_code == 200:
                    active_runs = triage_resp.json()
                    if isinstance(active_runs, dict):
                        active_runs = active_runs.get("items", [])
                    seen_incidents: set[int] = set()
                    for run in active_runs:
                        inc_id = run.get("incident_id")
                        triage = run.get("triage")
                        if (
                            inc_id
                            and inc_id not in seen_incidents
                            and isinstance(triage, dict)
                            and not triage.get("slack_notified", False)
                        ):
                            seen_incidents.add(int(inc_id))
                            t_blocks = build_triage_blocks(int(inc_id), triage, ui_url)
                            await bolt_app.client.chat_postMessage(
                                channel=channel,
                                text=f"FlagTrace AI Triage Brief for Incident #{inc_id}",
                                blocks=t_blocks,
                            )
                            await http.post(
                                f"{api_url.rstrip('/')}/incidents/{inc_id}/triage/notified",
                                headers=_api_headers(),
                                timeout=10.0,
                            )
            except Exception as exc:  # noqa: BLE001
                logger.warning("slack poll failed: %s", exc)
            await asyncio.sleep(interval)


async def run_bot() -> None:
    bot_token = os.getenv("SLACK_BOT_TOKEN", "").strip()
    app_token = os.getenv("SLACK_APP_TOKEN", "").strip()
    channel = os.getenv("SLACK_CHANNEL", "#incidents")
    api_url = os.getenv("FLAGTRACE_API_URL", "http://flagtrace-api:8080")
    ui_url = os.getenv("FLAGTRACE_UI_URL", "http://localhost:3000")
    grafana_url = os.getenv("GRAFANA_URL", "http://localhost:3001")

    if not bot_token or not app_token:
        logger.warning(
            "SLACK_BOT_TOKEN or SLACK_APP_TOKEN not set; Slack bot idling (dashboard approvals remain active)."
        )
        while True:
            await asyncio.sleep(60)

    bolt_app = create_bolt_app(bot_token, api_url, ui_url, grafana_url)
    handler = AsyncSocketModeHandler(bolt_app, app_token)
    await asyncio.gather(
        handler.start_async(),
        poll_and_notify(bolt_app, api_url, channel, ui_url, grafana_url),
    )


def main() -> None:
    asyncio.run(run_bot())


if __name__ == "__main__":
    main()
