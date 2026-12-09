"""Decisions on invoices and rule changes, applied on the server under the signed-in user's real role.
Each call changes the shared workspace atomically (row lock), bumps its version and returns the new state
plus the toasts the UI should show.

POST /invoices/{id}/actions      approve | send | escalate | hold | release | reject | override | not_duplicate
POST /invoices/bulk-actions      approve several at once
PATCH /invoices/{id}/draft       edit the draft email (marks it edited)
POST /invoices/{id}/draft-resets restore the agent's draft
POST /documents/{id}/confirmations confirm a reviewed document: creates the PO / GRN / invoice, links by PO number, re-checks waiting invoices
POST /documents/{id}/discards    discard a document with a reason
PUT  /settings                   manager: change rules, re-evaluate open invoices
PUT  /settings/templates/{key}   manager: change an email template, refresh open drafts
"""
import copy
import time
from typing import Annotated, Any, Callable, Literal

from fastapi import APIRouter

from ..deps import DB, STAFF, CurrentUser, require_roles
from ..domain import actions, documents as docs
from ..domain.actions import ActionError, make_ctx
from ..errors import ApiError
from ..models import User, now_iso
from ..schemas import BulkAction, DiscardIn, DocForm, DraftPatch, InvoiceAction, SettingsPatch, TemplateIn
from .workspace import get_ws

router = APIRouter(tags=["commands"])


def run(db, user: User, fn: Callable[[dict, dict, int], dict | None]) -> dict[str, Any]:
    ws = get_ws(db, lock=True)
    data = copy.deepcopy(ws.data)
    now = int(time.time() * 1000)
    ctx = make_ctx(data, user.name, user.role)
    try:
        extra = fn(ctx, data, now) or {}
    except ActionError as e:
        raise ApiError(e.status, e.message)
    ws.version, ws.updated_at, ws.data = ws.version + 1, now_iso(), data
    db.commit()
    return {"version": ws.version, "data": data, "toasts": ctx["toasts"], **extra}


def _invoice(data: dict, invoice_id: str) -> dict:
    inv = data["invoices"].get(invoice_id)
    if not inv:
        raise ApiError(404, f"Invoice {invoice_id} not found")
    return inv


@router.post("/invoices/bulk-actions", status_code=201, dependencies=[STAFF])
def bulk_action(body: BulkAction, db: DB, user: CurrentUser):
    return run(db, user, lambda ctx, data, now: {"result": actions.bulk_approve(ctx, body.invoiceIds, now)})


@router.post("/invoices/{invoice_id}/actions", status_code=201, dependencies=[STAFF])
def invoice_action(invoice_id: str, body: InvoiceAction, db: DB, user: CurrentUser):
    if body.action in ("hold", "reject", "override", "not_duplicate") and not (body.reason or "").strip():
        raise ApiError(422, "reason is required for this action")
    if body.action == "override" and not body.alt:
        raise ApiError(422, "alt is required for override")
    args = {"reason": (body.reason or "").strip(), "note": (body.note or "").strip(), "alt": body.alt}
    return run(db, user, lambda ctx, data, now: actions.apply_command(ctx, body.action, _invoice(data, invoice_id), args, now))


@router.patch("/invoices/{invoice_id}/draft", dependencies=[STAFF])
def edit_draft(invoice_id: str, body: DraftPatch, db: DB, user: CurrentUser):
    return run(db, user, lambda ctx, data, now: actions.update_draft(ctx, _invoice(data, invoice_id), body.model_dump(exclude_none=True), now))


@router.post("/invoices/{invoice_id}/draft-resets", status_code=201, dependencies=[STAFF])
def reset_draft(invoice_id: str, db: DB, user: CurrentUser):
    return run(db, user, lambda ctx, data, now: actions.regenerate_draft(ctx, _invoice(data, invoice_id), now))


@router.put("/settings")
def update_settings(body: SettingsPatch, db: DB, manager: Annotated[User, require_roles("manager")]):
    patch = body.model_dump(exclude_none=True)
    label = patch.pop("label", "Rules")

    def go(ctx, data, now):
        result = actions.update_settings(ctx, patch, label, now)
        return {"settings": data["settings"], "result": result}

    return run(db, manager, go)


@router.put("/settings/templates/{key}")
def update_template(key: Literal["price", "qty", "grn", "po", "duplicate"], body: TemplateIn, db: DB, manager: Annotated[User, require_roles("manager")]):
    def go(ctx, data, now):
        return {"refreshed": actions.update_template(ctx, key, body.model_dump(), now)}

    return run(db, manager, go)


@router.post("/documents/{doc_id}/confirmations", status_code=201, dependencies=[STAFF])
def confirm_document(doc_id: str, body: DocForm, db: DB, user: CurrentUser):
    return run(db, user, lambda ctx, data, now: docs.confirm_document(ctx, doc_id, body.model_dump(), now))


@router.post("/documents/{doc_id}/discards", status_code=201, dependencies=[STAFF])
def discard_document(doc_id: str, body: DiscardIn, db: DB, user: CurrentUser):
    return run(db, user, lambda ctx, data, now: docs.discard_document(ctx, doc_id, body.reason.strip(), now))
