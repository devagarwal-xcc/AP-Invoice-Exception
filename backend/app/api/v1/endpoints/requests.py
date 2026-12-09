"""The requester's inbox: what Accounts Payable asked her to confirm. Never shows prices."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from app.api.commands import IdempotencyKey, notice, send, signature
from app.api.deps import NowDep, Requester, SessionDep
from app.engine import actions
from app.schemas.commands import RequesterReplyRequest, RequesterReplyResult
from app.schemas.invoices import RequesterRequest
from app.services import commands, workspace

router = APIRouter()


@router.get("/my-requests", response_model=list[RequesterRequest], summary="Requests sent to me (requester only)")
def read_my_requests(session: SessionDep, user: Requester) -> list[RequesterRequest]:
    return workspace.requester_requests(session, user.name)


@router.post(
    "/my-requests/{thread_id}/reply",
    response_model=RequesterReplyResult,
    summary="Answer a request (confirm delivery, or give the PO); the agent re-runs the match at once",
)
def reply(
    thread_id: str,
    body: RequesterReplyRequest,
    request: Request,
    session: SessionDep,
    now: NowDep,
    user: Requester,
    key: IdempotencyKey,
) -> JSONResponse:
    thread = workspace.get_thread(session, thread_id)
    if thread is None or thread.counterpart_type != "requester" or thread.counterpart_name != user.name:
        raise HTTPException(404, f"Request {thread_id} not found")  # other people's threads stay invisible

    def respond(s, _state, o: actions.Outcome) -> RequesterReplyResult:
        mine = next(r for r in workspace.requester_requests(s, user.name) if r.thread.id == thread_id)
        return RequesterReplyResult(notice=notice(o), request=mine)

    return send(
        commands.run_command(
            session,
            role=user.role,
            now=now,
            idempotency_key=key,
            signature=signature(request, body),
            action=lambda s: actions.receive_reply(s, thread_id, now, body.note, from_requester=True),
            respond=respond,
        )
    )
