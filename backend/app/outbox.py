"""Outbox: a command first saves its outbound emails as `queued`, then delivery is attempted and each message
becomes `sent` or `failed`. A failed send is visible (never shown as sent) and can be retried; a sent message is
never sent twice."""
import copy
import logging
import time
from typing import Any

from sqlalchemy.orm import Session

from .domain.agent import add_feed
from .mail import MailError, Outbound, get_mail_provider
from .models import now_iso
from .routers.workspace import get_ws

log = logging.getLogger("outbox")
Dict = dict[str, Any]


def message_ids(data: Dict) -> set[str]:
    return {m["id"] for t in data["threads"] for m in t["messages"]}


def queue_new(data: Dict, before: set[str]) -> None:
    for t in data["threads"]:
        for m in t["messages"]:
            if m["id"] not in before and m["direction"] == "out" and "delivery" not in m:
                m["delivery"] = {"status": "queued", "attempts": 0}


def _attempt(t: Dict, m: Dict) -> Dict | None:
    """Try to send one message. Returns a toast on failure."""
    d = m["delivery"]
    prev = [x for x in t["messages"] if x is not m and (x.get("delivery") or {}).get("providerMessageId")]
    last = prev[-1]["delivery"] if prev else {}
    out = Outbound(to=m["toEmail"], cc=m.get("cc") or "", subject=m["subject"], body=m["body"], thread_id=last.get("providerThreadId"), in_reply_to=last.get("providerMessageId"))
    d["attempts"] = d.get("attempts", 0) + 1
    try:
        sent = get_mail_provider().send(out)
    except MailError as e:
        d.update(status="failed", error=str(e)[:300])
        return {"tone": "error", "title": f"Email to {m['toName']} failed to send", "message": "It was not sent. Retry it from Communications."}
    d.update(status="sent", providerMessageId=sent.message_id, providerThreadId=sent.thread_id, sentAt=int(time.time() * 1000))
    d.pop("error", None)
    return None


def flush(db: Session) -> tuple[Dict, int, list[Dict]]:
    """Deliver every queued message. Returns the (possibly updated) workspace data, its version and failure toasts."""
    ws = get_ws(db, lock=True)
    data = copy.deepcopy(ws.data)
    toasts: list[Dict] = []
    changed = False
    for t in data["threads"]:
        for m in t["messages"]:
            if (m.get("delivery") or {}).get("status") == "queued":
                changed = True
                toast = _attempt(t, m)
                if toast:
                    toasts.append(toast)
    if changed:
        ws.version, ws.updated_at, ws.data = ws.version + 1, now_iso(), data
        db.commit()
    else:
        db.rollback()  # release the row lock
    return data, ws.version, toasts


def retry(db: Session, thread_id: str, message_id: str) -> tuple[Dict, int, list[Dict], str]:
    """Retry one failed/queued message. Returns data, version, toasts and the outcome ('sent' | 'failed' | 'missing' | 'already_sent')."""
    ws = get_ws(db, lock=True)
    data = copy.deepcopy(ws.data)
    t = next((x for x in data["threads"] if x["id"] == thread_id), None)
    m = next((x for x in (t or {"messages": []})["messages"] if x["id"] == message_id), None)
    if not t or not m or m["direction"] != "out":
        db.rollback()
        return data, ws.version, [], "missing"
    status = (m.get("delivery") or {}).get("status", "sent")  # seed messages have no delivery record: they were sent
    if status == "sent":
        db.rollback()
        return data, ws.version, [], "already_sent"
    m.setdefault("delivery", {"attempts": 0})
    toast = _attempt(t, m)
    if not toast:
        add_feed(data, "email", f"Delivered the email to {m['toName']} on {t['invoiceId']} after a retry", t["invoiceId"], "Agent", int(time.time() * 1000))
    ws.version, ws.updated_at, ws.data = ws.version + 1, now_iso(), data
    db.commit()
    return data, ws.version, [toast] if toast else [], m["delivery"]["status"]
