"""Email threads with suppliers and requesters."""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.commands import IdempotencyKey, notice, send, signature
from app.api.deps import APStaff, CurrentUser, NowDep, SessionDep, User, require_roles
from app.engine import actions
from app.engine.state import AppState, Thread
from app.schemas.commands import ThreadActionResult
from app.services import commands, workspace
from app.services.invoices import invoice_detail

router = APIRouter(prefix="/threads")

ThreadStatus = Literal["Awaiting reply", "Replied", "Follow-up sent", "Closed"]


@router.get("", response_model=list[Thread], summary="List email threads (newest activity first)")
def list_threads(
    session: SessionDep,
    user: CurrentUser,
    invoice_id: Annotated[str | None, Query(alias="invoiceId")] = None,
    status: ThreadStatus | None = None,
) -> list[Thread]:
    require_roles("clerk", "manager", "requester")(user)
    # A requester only ever sees the threads addressed to her.
    counterpart = user.name if user.role == "requester" else None
    return workspace.list_threads(session, invoice_id, status, counterpart)


@router.get("/{thread_id}", response_model=Thread, summary="Get one email thread")
def read_thread(thread_id: str, session: SessionDep, user: CurrentUser) -> Thread:
    thread = workspace.get_thread(session, thread_id)
    visible = thread is not None and (
        user.role != "requester" or (thread.counterpart_type == "requester" and thread.counterpart_name == user.name)
    )
    if not visible:  # 404 rather than 403, so ids of other people's threads are not revealed
        raise HTTPException(404, f"Thread {thread_id} not found")
    return thread


# ---- actions (AP staff) ----------------------------------------------------------------------------------------


def _thread_command(session: Session, user: User, now: float, key: str | None, request: Request, thread_id: str, act):
    def respond(s: Session, state: AppState, o: actions.Outcome) -> ThreadActionResult:
        thread = workspace.get_thread(s, thread_id)
        return ThreadActionResult(
            outcome=o.kind,
            notice=notice(o),
            thread=thread,
            invoice=invoice_detail(s, thread.invoice_id, user.role, now),
        )

    return send(
        commands.run_command(
            session,
            role=user.role,
            now=now,
            idempotency_key=key,
            signature=signature(request, None),
            action=act,
            respond=respond,
        )
    )


@router.post(
    "/{thread_id}/follow-ups",
    response_model=ThreadActionResult,
    summary="Send a follow-up (allowed once the follow-up interval has passed without a reply)",
)
def send_follow_up(
    thread_id: str, request: Request, session: SessionDep, now: NowDep, user: APStaff, key: IdempotencyKey
) -> JSONResponse:
    return _thread_command(
        session, user, now, key, request, thread_id, lambda s: actions.send_follow_up(s, thread_id, user.role, now)
    )


@router.post(
    "/{thread_id}/simulated-replies",
    response_model=ThreadActionResult,
    summary="Simulate the counterpart's reply (until the mailbox is connected); the agent processes it at once",
)
def simulate_reply(
    thread_id: str, request: Request, session: SessionDep, now: NowDep, user: APStaff, key: IdempotencyKey
) -> JSONResponse:
    return _thread_command(
        session, user, now, key, request, thread_id, lambda s: actions.receive_reply(s, thread_id, now)
    )


@router.post("/{thread_id}/read", status_code=204, summary="Mark the thread as read")
def mark_read(thread_id: str, session: SessionDep, _: APStaff) -> Response:
    if not commands.mark_thread_read(session, thread_id):
        raise HTTPException(404, f"Thread {thread_id} not found")
    return Response(status_code=204)
