"""Running a command: load the workspace, apply the action, save it and answer, in one transaction.

- One command at a time (a process lock; SQLite allows one writer anyway). Two people approving the same invoice
  cannot both succeed: the second finds it already approved and gets 409.
- Every action writes its audit entries (app/engine/actions.py); a refused action changes nothing.
- ``Idempotency-Key``: a retried request with the same key gets the first answer again (header
  ``Idempotent-Replayed: true``) instead of running twice. The same key for a different request is a 422.

The whole state is read and written for each command, which keeps the server identical to the proven engine.
That is fast enough for this workspace (about 50 invoices); targeted row updates replace it when data grows.
"""

import hashlib
import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.db.state_io import load_state, save_changes, save_state
from app.engine.actions import ActionError
from app.engine.format import fmt_num
from app.engine.numbers import js_str
from app.engine.state import AppState
from app.models import IdempotencyKeyRow, NotificationRow, ThreadRow, WorkspaceRevisionRow
from app.seed.build import build_initial_state
from app.services import files

_write_lock = threading.Lock()


@dataclass
class CommandResponse:
    status: int
    body: dict
    replayed: bool = False


def _hash(signature: dict) -> str:
    return hashlib.sha256(json.dumps(signature, sort_keys=True, default=str).encode()).hexdigest()


def find_replay(session: Session, role: str, idempotency_key: str | None, signature: dict) -> CommandResponse | None:
    """The stored answer for a retried request, checked before expensive work (reading an upload)."""
    if not idempotency_key:
        return None
    row = session.get(IdempotencyKeyRow, (idempotency_key, role))
    if row is None:
        return None
    if row.request_hash != _hash(signature):
        raise HTTPException(422, "Idempotency-Key was already used for a different request")
    return CommandResponse(row.status_code, row.body, replayed=True)


def bump_revision(session: Session, now: float | None = None) -> None:
    """Count one more write (call before committing it), so other tabs see that the workspace changed."""
    now = time.time() * 1000 if now is None else now
    row = session.get(WorkspaceRevisionRow, 1)
    if row is None:
        session.add(WorkspaceRevisionRow(id=1, revision=1, updated_at=now))
    else:
        row.revision += 1
        row.updated_at = now


def current_revision(session: Session) -> tuple[int, float | None]:
    row = session.get(WorkspaceRevisionRow, 1)
    return (row.revision, row.updated_at) if row else (0, None)


def run_command[T](
    session: Session,
    *,
    role: str,
    now: float,
    idempotency_key: str | None,
    signature: dict,
    action: Callable[[AppState], T],
    respond: Callable[[Session, AppState, T], BaseModel],
    status: int = 200,
) -> CommandResponse:
    """Apply ``action`` to the stored state and save it; ``respond`` builds the answer from the saved data."""
    request_hash = _hash(signature)
    with _write_lock:
        if replay := find_replay(session, role, idempotency_key, signature):
            return replay
        state = load_state(session)
        before = state.to_json()
        try:
            result = action(state)
        except ActionError as e:
            session.rollback()
            raise HTTPException(e.status, e.message) from None
        save_changes(session, before, state)
        session.flush()
        session.expire_all()
        body = respond(session, state, result).model_dump(mode="json", by_alias=True)
        if idempotency_key:
            session.add(
                IdempotencyKeyRow(
                    key=idempotency_key,
                    role=role,
                    request_hash=request_hash,
                    status_code=status,
                    body=body,
                    created_at=now,
                )
            )
        bump_revision(session, now)
        session.commit()
    return CommandResponse(status, body)


def reset_workspace(session: Session, now: float) -> dict[str, int]:
    """Demo reset: replace everything with a fresh seed, forget idempotency keys, delete uploaded files."""
    with _write_lock:
        state = build_initial_state(now)
        save_state(session, state)
        session.execute(delete(IdempotencyKeyRow))
        bump_revision(session, now)
        session.commit()
        files.clear_uploads()
    return {
        "vendors": len(state.vendors),
        "invoices": len(state.invoices),
        "purchaseOrders": len(state.pos),
        "goodsReceipts": len(state.grns),
        "threads": len(state.threads),
        "documents": len(state.documents),
        "auditEntries": len(state.audit),
    }


# ---- read marks: single-row updates, no audit (the frontend does not audit them either) -------------------------


def mark_thread_read(session: Session, thread_id: str) -> bool:
    with _write_lock:
        done = session.execute(update(ThreadRow).where(ThreadRow.id == thread_id).values(unread=False)).rowcount > 0
        bump_revision(session)
        session.commit()
    return done


def mark_notification_read(session: Session, notification_id: str) -> bool:
    with _write_lock:
        done = (
            session.execute(
                update(NotificationRow).where(NotificationRow.id == notification_id).values(read=True)
            ).rowcount
            > 0
        )
        bump_revision(session)
        session.commit()
    return done


def mark_all_notifications_read(session: Session) -> int:
    with _write_lock:
        n = len(session.scalars(select(NotificationRow.id).where(NotificationRow.read.is_(False))).all())
        session.execute(update(NotificationRow).values(read=True))
        bump_revision(session)
        session.commit()
    return n


# ---- the audit wording of a rule change, as the Settings page writes it ------------------------------------------


def _grouped(v: float) -> str:
    return fmt_num(v) if float(v).is_integer() else js_str(v)


def settings_label(changes: dict) -> str:
    """``price tolerance → 3%; manager threshold → $2,000`` (frontend Settings.tsx wording)."""
    labels = {
        "price_tol_pct": lambda v: f"price tolerance → {js_str(v)}%",
        "price_tol_amt": lambda v: f"fixed price tolerance → ${js_str(v)}",
        "qty_tol_pct": lambda v: f"quantity tolerance → {js_str(v)}%",
        "auto_approve_under": lambda v: f"auto-approve limit → ${js_str(v)}",
        "manager_threshold": lambda v: f"manager threshold → ${_grouped(v)}",
        "dup_sensitivity": lambda v: f"duplicate sensitivity → {v}",
        "follow_up_hours": lambda v: f"follow-up interval → {'5 days' if v >= 120 else f'{js_str(v)}h'}",
        "autonomy": lambda v: f"agent autonomy → {'Suggest only' if v == 'suggest' else 'Auto-act on low-risk'}",
    }
    return "; ".join(labels[k](v) for k, v in changes.items() if k in labels)
