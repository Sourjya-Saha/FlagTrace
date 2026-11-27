"""Tests for FlagTrace Grafana annotator."""

from __future__ import annotations

import httpx
import respx

from flagtrace_annotator.main import build_flag_annotation, poll_once


async def test_poll_once_posts_annotations_and_advances_cursor() -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.get("http://api.local/events").mock(
            return_value=httpx.Response(
                200,
                json={
                    "events": [
                        {
                            "id": 12,
                            "source_ts": "2026-11-27T08:32:11Z",
                            "received_at": "2026-11-27T08:32:11Z",
                            "env": "production",
                            "flag": "new_checkout",
                            "actor": "priya@example.com",
                            "action": "updated",
                            "source": "webhook",
                        }
                    ],
                    "external_events": [
                        {
                            "id": 4,
                            "ts": "2026-11-27T08:30:00Z",
                            "kind": "deploy",
                            "service": "shopkart",
                            "env": "production",
                            "ref": "release-2026.11.27",
                            "actor": "ci",
                        }
                    ],
                    "next_after_id": 12,
                },
            )
        )
        post_route = mock.post("http://grafana.local/api/annotations").mock(
            return_value=httpx.Response(200, json={"id": 1})
        )

        async with httpx.AsyncClient() as client:
            cursor = await poll_once(
                client,
                "http://api.local",
                "http://grafana.local",
                "tok-123",
                {"after_id": 0, "last_ext_id": 0},
            )

        assert cursor == {"after_id": 12, "last_ext_id": 4}
        assert post_route.call_count == 2


def test_build_flag_annotation_tags() -> None:
    ann = build_flag_annotation(
        {
            "flag": "new_checkout",
            "env": "production",
            "action": "restored",
            "actor": "arjun@example.com",
            "source": "system",
        }
    )
    assert "flagtrace" in ann["tags"]
    assert "flag:new_checkout" in ann["tags"]
    assert "kind:recovery" in ann["tags"]
