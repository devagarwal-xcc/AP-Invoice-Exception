"""Shared plumbing for the command endpoints: the Idempotency-Key header and turning a command into a response."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import User
from app.engine.actions import Outcome
from app.engine.state import AppState
from app.schemas.commands import InvoiceActionResult, Notice
from app.services import commands
from app.services.invoices import invoice_detail


def _idempotency_key(
    key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            min_length=1,
            max_length=200,
            description="Optional. Send the same key when retrying, and the command runs only once.",
        ),
    ] = None,
) -> str | None:
    return key


IdempotencyKey = Annotated[str | None, Depends(_idempotency_key)]


def signature(request: Request, body: BaseModel | None) -> dict:
    """What makes two requests the same request (for Idempotency-Key)."""
    return {
        "method": request.method,
        "path": request.url.path,
        "body": body.model_dump(mode="json") if body is not None else None,
    }


def send(result: commands.CommandResponse) -> JSONResponse:
    headers = {"Idempotent-Replayed": "true"} if result.replayed else None
    return JSONResponse(result.body, status_code=result.status, headers=headers)


def notice(o: Outcome) -> Notice:
    return Notice.model_validate(o.notice.to_json())


def invoice_command(
    session: Session,
    user: User,
    now: float,
    key: str | None,
    request: Request,
    body: BaseModel | None,
    invoice_id: str,
    act: Callable[[AppState], Outcome],
) -> JSONResponse:
    """Run an action on one invoice and answer with the outcome, the notice and the updated invoice."""

    def respond(s: Session, _: AppState, o: Outcome) -> InvoiceActionResult:
        detail = invoice_detail(s, invoice_id, user.role, now)
        return InvoiceActionResult(outcome=o.kind, notice=notice(o), invoice=detail)

    return send(
        commands.run_command(
            session,
            role=user.role,
            now=now,
            idempotency_key=key,
            signature=signature(request, body),
            action=act,
            respond=respond,
        )
    )
