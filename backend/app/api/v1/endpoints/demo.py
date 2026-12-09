"""Demo-only commands: process a sample invoice, and reset everything to the seed.

Available while ``AP_DEMO_MODE`` is on (the default for this prototype); otherwise these routes answer 404.
"""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from app.api.commands import IdempotencyKey, notice, send, signature
from app.api.deps import APStaff, CurrentUser, NowDep, SessionDep
from app.core.config import get_settings
from app.engine import actions
from app.schemas.commands import NewInvoiceResult, Notice, ResetResult
from app.services import commands
from app.services.invoices import invoice_detail

router = APIRouter(prefix="/demo")


def _require_demo() -> None:
    if not get_settings().demo_mode:
        raise HTTPException(404, "Not found")


@router.post(
    "/invoices",
    status_code=201,
    response_model=NewInvoiceResult,
    summary="Process new invoice: the next sample invoice (with PO and goods receipt), read and decided by the agent",
)
def process_new_invoice(
    request: Request, session: SessionDep, now: NowDep, user: APStaff, key: IdempotencyKey
) -> JSONResponse:
    _require_demo()

    def respond(s, _state, o: actions.Outcome) -> NewInvoiceResult:
        return NewInvoiceResult(notice=notice(o), invoice=invoice_detail(s, o.extra["invoiceId"], user.role, now))

    return send(
        commands.run_command(
            session,
            role=user.role,
            now=now,
            idempotency_key=key,
            signature=signature(request, None),
            action=lambda s: actions.process_new_invoice(s, now),
            respond=respond,
            status=201,
        )
    )


@router.post("/reset", response_model=ResetResult, summary="Reset demo: replace all data with a fresh seed")
def reset(session: SessionDep, now: NowDep, _: CurrentUser) -> ResetResult:
    _require_demo()
    counts = commands.reset_workspace(session, now)
    return ResetResult(
        notice=Notice(
            tone="success",
            title="Demo reset",
            message="The backend re-seeded the database: all invoices, threads and settings are back to the seed data",
        ),
        counts=counts,
    )
