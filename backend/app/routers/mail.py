"""Inbound email.

POST /mail/inbound   a provider webhook / forwarder delivers one email (X-Mail-Secret header required)
"""
from typing import Annotated

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from ..config import settings
from ..deps import DB
from ..errors import ApiError
from ..inbound import ingest
from ..mail import Inbound

router = APIRouter(tags=["mail"])


class InboundIn(BaseModel):
    messageId: str = Field(min_length=1, max_length=500)
    threadId: str | None = None
    inReplyTo: str | None = None
    fromName: str = ""
    fromEmail: str = Field(min_length=3, max_length=300)
    subject: str = Field("", max_length=500)
    body: str = Field("", max_length=100_000)
    timestamp: int | None = None


@router.post("/mail/inbound", status_code=202)
def receive(body: InboundIn, db: DB, x_mail_secret: Annotated[str | None, Header()] = None):
    if not settings.mail_webhook_secret:
        raise ApiError(503, "Inbound mail webhook is not configured (set MAIL_WEBHOOK_SECRET)")
    if x_mail_secret != settings.mail_webhook_secret:
        raise ApiError(401, "Invalid mail secret")
    outcome = ingest(db, Inbound(message_id=body.messageId, thread_id=body.threadId, in_reply_to=body.inReplyTo, from_name=body.fromName,
                                 from_email=body.fromEmail, subject=body.subject, body=body.body, ts_ms=body.timestamp or 0))
    return {"outcome": outcome}
