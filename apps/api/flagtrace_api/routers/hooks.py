"""Webhook receiver and quarantine inspection endpoints."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from flagtrace_api.collector.service import WebhookRejectedError, ingest_flagsmith_webhook
from flagtrace_api.config import Settings, get_settings
from flagtrace_api.db import get_db
from flagtrace_api.models import Quarantine
from flagtrace_api.schemas import QuarantineItemOut, WebhookIngestResponse

router = APIRouter(tags=["webhooks"])


@router.post("/hooks/flagsmith", response_model=WebhookIngestResponse)
async def receive_flagsmith_webhook(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    """Verify Flagsmith webhook signature, deduplicate, snapshot, and arm guardrails."""
    raw_body = await request.body()
    headers = dict(request.headers)
    try:
        return ingest_flagsmith_webhook(db=db, raw_body=raw_body, headers=headers, settings=settings)
    except WebhookRejectedError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content=WebhookIngestResponse(
                status="quarantined",
                quarantine_id=exc.quarantine_id,
                reason=exc.reason,
            ).model_dump(mode="json"),
        )


@router.get("/quarantine", response_model=list[QuarantineItemOut])
def list_quarantined_webhooks(
    limit: int = 50,
    db: Session = Depends(get_db),
) -> list[QuarantineItemOut]:
    """List quarantined webhooks kept for inspection."""
    rows = (
        db.execute(select(Quarantine).order_by(desc(Quarantine.id)).limit(min(200, max(1, limit))))
        .scalars()
        .all()
    )
    return [
        QuarantineItemOut(
            id=q.id,
            received_at=q.received_at,
            reason=q.reason,
            raw_headers=dict(q.raw_headers or {}),
            raw_body=q.raw_body,
        )
        for q in rows
    ]
