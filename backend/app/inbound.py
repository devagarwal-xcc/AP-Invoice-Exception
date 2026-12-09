"""Attach a real inbound email to its thread. Idempotent: the same provider message is processed once."""
import copy
import time

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .domain.replies import find_thread_for_inbound, ingest_inbound
from .mail import Inbound, get_mail_provider
from .models import InboundMail, now_iso
from .routers.workspace import get_ws


def summarize(body: str) -> str:
    """One-line gist for the notification. Plain truncation for now; the LLM gateway will rephrase it later
    (it may only restate what the email says, never decide an outcome)."""
    t = " ".join(body.split())
    return t if len(t) <= 160 else t[:159] + "…"


def ingest(db: Session, msg: Inbound) -> str:
    """Returns attached | unmatched | ignored | duplicate."""
    if db.scalar(select(InboundMail).where(InboundMail.provider_message_id == msg.message_id)):
        return "duplicate"
    if msg.from_email.lower() == get_mail_provider().sender.lower():
        outcome, thread_id = "ignored", None  # our own mail
    else:
        ws = get_ws(db, lock=True)
        data = copy.deepcopy(ws.data)
        t = find_thread_for_inbound(data, thread_ref=msg.thread_id, in_reply_to=msg.in_reply_to, from_email=msg.from_email, subject=msg.subject)
        if t:
            ts = msg.ts_ms or int(time.time() * 1000)
            ingest_inbound(data, t, msg.from_name, msg.from_email, msg.body, msg.subject, ts, msg.message_id, summarize(msg.body))
            ws.version, ws.updated_at, ws.data = ws.version + 1, now_iso(), data
            outcome, thread_id = "attached", t["id"]
        else:
            outcome, thread_id = "unmatched", None
    db.add(InboundMail(provider_message_id=msg.message_id, thread_id=thread_id, outcome=outcome))
    try:
        db.commit()
    except IntegrityError:  # a concurrent delivery of the same message won the race
        db.rollback()
        return "duplicate"
    return outcome
