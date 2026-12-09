"""Housekeeping that runs on a timer inside the API process: flag due follow-ups, delete expired sessions.
Both are safe to run at any time and by several processes (the workspace row lock serialises the follow-up scan)."""
import asyncio
import copy
import logging
import time

from sqlalchemy import delete
from sqlalchemy.orm import Session

from . import idempotency, workspace_store as store
from .config import settings
from .db import SessionLocal
from .domain.followups import scan_due_followups
from .models import AuthSession, now_iso

log = logging.getLogger("maintenance")


def flag_due_followups(db: Session, now_ms: int | None = None) -> list[str]:
    state = store.load(db, lock=True)
    data = copy.deepcopy(state.data)
    flagged = scan_due_followups(data, now_ms if now_ms is not None else int(time.time() * 1000))
    if flagged:
        store.save(db, state, data)
        db.commit()
    else:
        db.rollback()  # release the row lock
    return flagged


def purge_expired_sessions(db: Session) -> int:
    n = db.execute(delete(AuthSession).where(AuthSession.expires_at < now_iso())).rowcount
    db.commit()
    return n or 0


def run_once() -> dict:
    with SessionLocal() as db:
        flagged = flag_due_followups(db)
    with SessionLocal() as db:
        purged = purge_expired_sessions(db)
    return {"followUpsFlagged": len(flagged), "sessionsPurged": purged, "idempotencyKeysPurged": idempotency.purge_old()}


async def loop() -> None:
    while True:
        await asyncio.sleep(settings.maintenance_seconds)
        try:
            result = await asyncio.to_thread(run_once)
            if any(result.values()):
                log.info("maintenance: %s", result)
        except Exception:
            log.exception("maintenance run failed")
