"""Supplier invoices: reads, and the workflow actions people take on them.

Actions are POST sub-resources (``POST /invoices/{id}/approval``). Each one checks the caller's role and the
invoice's state (403 / 409 otherwise), writes the audit trail, and answers with the outcome, a notice for the user
and the updated invoice. There is no payment action: the strongest is "Approved for payment release".
"""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from app.api.commands import IdempotencyKey, invoice_command, notice, send, signature
from app.api.deps import APStaff, NowDep, SessionDep
from app.engine import actions
from app.schemas.commands import (
    ApprovalRequest,
    BulkApprovalRequest,
    BulkApprovalResult,
    BulkItem,
    DraftUpdate,
    EscalationRequest,
    InvoiceActionResult,
    OverrideRequest,
    ReasonRequest,
)
from app.schemas.common import Page
from app.schemas.invoices import InvoiceDetail, InvoiceSummary
from app.services import commands
from app.services import invoices as service

router = APIRouter(prefix="/invoices")

Status = Literal["Processing", "Matched", "Exception", "On hold", "Resolved", "Rejected"]
ExceptionType = Literal["Price variance", "Qty mismatch", "Missing GRN", "Missing PO", "Duplicate"]
Sort = Literal[
    "id", "-id", "vendor", "-vendor", "amount", "-amount", "currency", "-currency",
    "received", "-received", "po", "-po", "status", "-status",
]  # fmt: skip


@router.get("", response_model=Page[InvoiceSummary], summary="List invoices (search, filter, sort, paginate)")
def list_invoices(
    session: SessionDep,
    now: NowDep,
    _: APStaff,
    q: Annotated[str | None, Query(description="Search invoice id, supplier, PO number or supplier reference")] = None,
    status: Annotated[list[Status] | None, Query(description="One or more statuses")] = None,
    vendor_id: Annotated[str | None, Query(alias="vendorId")] = None,
    exception_type: Annotated[ExceptionType | None, Query(alias="exceptionType")] = None,
    received_from: Annotated[date | None, Query(alias="receivedFrom", description="First day, inclusive")] = None,
    received_to: Annotated[date | None, Query(alias="receivedTo", description="Last day, inclusive")] = None,
    min_amount_usd: Annotated[float | None, Query(alias="minAmountUsd", ge=0)] = None,
    max_amount_usd: Annotated[float | None, Query(alias="maxAmountUsd", ge=0)] = None,
    sort: Annotated[Sort, Query(description="Column, with - for descending")] = "-received",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[InvoiceSummary]:
    if received_from and received_to and received_from > received_to:
        raise HTTPException(400, "receivedFrom is after receivedTo")
    if min_amount_usd is not None and max_amount_usd is not None and min_amount_usd > max_amount_usd:
        raise HTTPException(400, "minAmountUsd is above maxAmountUsd")
    return service.list_invoices(
        session,
        now,
        q=q,
        statuses=status,
        vendor_id=vendor_id,
        exception_type=exception_type,
        received_from=received_from,
        received_to=received_to,
        min_amount_usd=min_amount_usd,
        max_amount_usd=max_amount_usd,
        sort=sort,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{invoice_id}",
    response_model=InvoiceDetail,
    summary="Get one invoice with its supplier, PO, goods receipt, emails, audit trail and the caller's action",
)
def read_invoice(invoice_id: str, session: SessionDep, now: NowDep, user: APStaff) -> InvoiceDetail:
    detail = service.invoice_detail(session, invoice_id, user.role, now)
    if detail is None:
        raise HTTPException(404, f"Invoice {invoice_id} not found")
    return detail


# ---- actions ---------------------------------------------------------------------------------------------------

ACTION = {"response_model": InvoiceActionResult, "responses": {403: {}, 404: {}, 409: {}}}


@router.post(
    "/bulk-approval",
    response_model=BulkApprovalResult,
    summary="Approve several queue items; items the caller cannot approve are skipped and reported",
)
def bulk_approve(
    body: BulkApprovalRequest, request: Request, session: SessionDep, now: NowDep, user: APStaff, key: IdempotencyKey
) -> JSONResponse:
    def respond(_s, _state, o: actions.Outcome) -> BulkApprovalResult:
        return BulkApprovalResult(
            approved=o.extra["approved"],
            counts=o.extra["counts"],
            results=[BulkItem.model_validate(r) for r in o.extra["results"]],
            notice=notice(o),
        )

    return send(
        commands.run_command(
            session,
            role=user.role,
            now=now,
            idempotency_key=key,
            signature=signature(request, body),
            action=lambda s: actions.bulk_approve(s, body.invoice_ids, user.role, now),
            respond=respond,
        )
    )


@router.post(
    "/{invoice_id}/approval",
    **ACTION,
    summary="Approve & Send: carry out the main action (send the draft, approve for payment release, confirm a "
    "duplicate, escalate, or approve as manager)",
)
def approve(
    invoice_id: str,
    request: Request,
    session: SessionDep,
    now: NowDep,
    user: APStaff,
    key: IdempotencyKey,
    body: ApprovalRequest | None = None,
) -> JSONResponse:
    note = body.note if body else ""
    return invoice_command(
        session, user, now, key, request, body, invoice_id,
        lambda s: actions.approve(s, invoice_id, user.role, now, note),
    )  # fmt: skip


@router.post("/{invoice_id}/email", **ACTION, summary="Send the drafted (or edited) email; also ends manual review")
def send_email(
    invoice_id: str, request: Request, session: SessionDep, now: NowDep, user: APStaff, key: IdempotencyKey
) -> JSONResponse:
    return invoice_command(
        session, user, now, key, request, None, invoice_id,
        lambda s: actions.send_draft(s, invoice_id, user.role, now),
    )  # fmt: skip


@router.patch("/{invoice_id}/draft", **ACTION, summary="Edit the drafted email (the first edit is audited)")
def update_draft(
    invoice_id: str,
    body: DraftUpdate,
    request: Request,
    session: SessionDep,
    now: NowDep,
    user: APStaff,
    key: IdempotencyKey,
) -> JSONResponse:
    patch = body.model_dump(exclude_none=True)
    return invoice_command(
        session, user, now, key, request, body, invoice_id,
        lambda s: actions.update_draft(s, invoice_id, user.role, now, patch),
    )  # fmt: skip


@router.post("/{invoice_id}/draft/reset", **ACTION, summary="Discard edits: restore the agent-drafted email")
def reset_draft(
    invoice_id: str, request: Request, session: SessionDep, now: NowDep, user: APStaff, key: IdempotencyKey
) -> JSONResponse:
    return invoice_command(
        session, user, now, key, request, None, invoice_id,
        lambda s: actions.regenerate_draft(s, invoice_id, user.role, now),
    )  # fmt: skip


@router.post("/{invoice_id}/escalation", **ACTION, summary="Escalate to the AP Manager (clerk), with an optional note")
def escalate(
    invoice_id: str,
    request: Request,
    session: SessionDep,
    now: NowDep,
    user: APStaff,
    key: IdempotencyKey,
    body: EscalationRequest | None = None,
) -> JSONResponse:
    note = body.note if body else ""
    return invoice_command(
        session, user, now, key, request, body, invoice_id,
        lambda s: actions.escalate(s, invoice_id, user.role, now, note),
    )  # fmt: skip


@router.post("/{invoice_id}/hold", **ACTION, summary="Put the invoice on hold (reason required)")
def hold(
    invoice_id: str,
    body: ReasonRequest,
    request: Request,
    session: SessionDep,
    now: NowDep,
    user: APStaff,
    key: IdempotencyKey,
) -> JSONResponse:
    return invoice_command(
        session, user, now, key, request, body, invoice_id,
        lambda s: actions.hold(s, invoice_id, user.role, now, body.reason),
    )  # fmt: skip


@router.delete("/{invoice_id}/hold", **ACTION, summary="Release a hold; the agent re-evaluates the invoice")
def release_hold(
    invoice_id: str, request: Request, session: SessionDep, now: NowDep, user: APStaff, key: IdempotencyKey
) -> JSONResponse:
    return invoice_command(
        session, user, now, key, request, None, invoice_id,
        lambda s: actions.release_hold(s, invoice_id, user.role, now),
    )  # fmt: skip


@router.post(
    "/{invoice_id}/recommendation-rejection",
    **ACTION,
    summary="Reject the agent's recommendation (reason required): the invoice moves to manual review",
)
def reject_recommendation(
    invoice_id: str,
    body: ReasonRequest,
    request: Request,
    session: SessionDep,
    now: NowDep,
    user: APStaff,
    key: IdempotencyKey,
) -> JSONResponse:
    return invoice_command(
        session, user, now, key, request, body, invoice_id,
        lambda s: actions.reject_recommendation(s, invoice_id, user.role, now, body.reason),
    )  # fmt: skip


@router.post(
    "/{invoice_id}/override",
    **ACTION,
    summary="Overrule the agent: approve as is, reject the invoice, or mark it resolved (reason of 10+ characters)",
)
def override(
    invoice_id: str,
    body: OverrideRequest,
    request: Request,
    session: SessionDep,
    now: NowDep,
    user: APStaff,
    key: IdempotencyKey,
) -> JSONResponse:
    return invoice_command(
        session, user, now, key, request, body, invoice_id,
        lambda s: actions.override(s, invoice_id, user.role, now, body.action, body.reason),
    )  # fmt: skip


@router.post(
    "/{invoice_id}/not-duplicate",
    **ACTION,
    summary="Release an agent duplicate hold (reason of 10+ characters); the agent re-runs the match",
)
def not_duplicate(
    invoice_id: str,
    body: ReasonRequest,
    request: Request,
    session: SessionDep,
    now: NowDep,
    user: APStaff,
    key: IdempotencyKey,
) -> JSONResponse:
    return invoice_command(
        session, user, now, key, request, body, invoice_id,
        lambda s: actions.not_duplicate(s, invoice_id, user.role, now, body.reason),
    )  # fmt: skip


@router.post(
    "/{invoice_id}/processing",
    **ACTION,
    summary="Finish reading an invoice that is still Processing, and let the agent decide",
)
def complete_processing(
    invoice_id: str, request: Request, session: SessionDep, now: NowDep, user: APStaff, key: IdempotencyKey
) -> JSONResponse:
    return invoice_command(
        session, user, now, key, request, None, invoice_id,
        lambda s: actions.complete_processing(s, invoice_id, now),
    )  # fmt: skip
