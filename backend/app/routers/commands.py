"""Decisions on invoices and rule changes, applied on the server under the signed-in user's real role.
Each call changes the shared workspace atomically (row lock), bumps its version and returns the new state
plus the toasts the UI should show.

POST /invoices/{id}/actions      approve | send | escalate | hold | release | reject | override | not_duplicate
POST /invoices/bulk-actions      approve several at once
PATCH /invoices/{id}/draft       edit the draft email (marks it edited)
POST /invoices/{id}/draft-resets restore the agent's draft
POST /threads/{id}/follow-ups      send a follow-up on a thread awaiting a reply
POST /threads/{id}/replies        a requester answers a request from inside the app (applies the outcome)
POST /threads/{id}/simulated-replies  demo only (MAIL_PROVIDER=fake): the other side answers
POST /threads/{tid}/messages/{mid}/deliveries  retry an email that failed to send
POST /demo/invoices              demo: a supplier invoice arrives (not available when APP_ENV=production)
POST /invoices/{id}/processings  demo: extraction + the agent's decision for an invoice in Processing
PATCH /threads/{id}              mark a thread read
POST /notifications/reads        mark notifications read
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
from .. import outbox
from ..config import settings
from ..domain import actions, demo, documents as docs, replies
from ..domain.demo import visible_to_requester
from ..domain.actions import ActionError, make_ctx
from ..errors import ApiError
from ..models import User, now_iso
from ..schemas import NotificationsRead, ReplyIn, ThreadPatch, BulkAction, DiscardIn, DocForm, DraftPatch, InvoiceAction, SettingsPatch, TemplateIn
from .. import workspace_store as store
from .workspace import get_ws

router = APIRouter(tags=["commands"])


def escalation_manager(db, settings_: dict) -> str:
    """Who escalations are assigned to: the manager named in Settings if they are still active, else the longest-standing active manager."""
    from sqlalchemy import select

    managers = db.scalars(select(User).where(User.role == "manager", User.status == "active").order_by(User.created_at)).all()
    named = settings_.get("escalationManager")
    if named and any(m.name == named for m in managers):
        return named
    return managers[0].name if managers else "the AP Manager"


def run(db, user: User, fn: Callable[[dict, dict, int], dict | None], slim: bool = False) -> dict[str, Any]:
    ws = get_ws(db, lock=True)
    data = copy.deepcopy(ws.data)
    before = outbox.message_ids(data)
    now = int(time.time() * 1000)
    ctx = make_ctx(data, user.name, user.role, escalation_manager(db, data["settings"]))
    try:
        extra = fn(ctx, data, now) or {}
    except ActionError as e:
        raise ApiError(e.status, e.message)
    outbox.queue_new(data, before)  # emails created by this command are saved as queued, then delivered below
    store.save(db, ws, data)
    db.commit()
    data, version, failures = outbox.flush(db)
    if slim:  # frequent tiny writes (typing in a draft, marking read): no need to ship the whole workspace back
        return {"version": version}
    if user.role == "requester":
        data = visible_to_requester(data, user.email)
    return {"version": version, "data": data, "toasts": [*ctx["toasts"], *failures], **extra}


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
    return run(db, user, lambda ctx, data, now: actions.update_draft(ctx, _invoice(data, invoice_id), body.model_dump(exclude_none=True), now), slim=True)


@router.post("/invoices/{invoice_id}/draft-resets", status_code=201, dependencies=[STAFF])
def reset_draft(invoice_id: str, db: DB, user: CurrentUser):
    return run(db, user, lambda ctx, data, now: actions.regenerate_draft(ctx, _invoice(data, invoice_id), now))


@router.put("/settings")
def update_settings(body: SettingsPatch, db: DB, manager: Annotated[User, require_roles("manager")]):
    patch = body.model_dump(exclude_none=True)
    label = patch.pop("label", "Rules")
    if "escalationManager" in patch:
        from sqlalchemy import select

        if not db.scalar(select(User).where(User.role == "manager", User.status == "active", User.name == patch["escalationManager"])):
            raise ApiError(422, "escalationManager must be the name of an active manager")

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


@router.post("/threads/{thread_id}/follow-ups", status_code=201, dependencies=[STAFF])
def follow_up(thread_id: str, db: DB, user: CurrentUser):
    return run(db, user, lambda ctx, data, now: replies.send_follow_up(ctx, thread_id, now))


@router.post("/threads/{thread_id}/simulated-replies", status_code=201, dependencies=[STAFF])
def simulated_reply(thread_id: str, db: DB, user: CurrentUser):
    if settings.mail_provider != "fake":
        raise ApiError(409, "Simulated replies are only available with MAIL_PROVIDER=fake; real replies arrive by email")
    return run(db, user, lambda ctx, data, now: replies.receive_reply(ctx, thread_id, "", False, now))


@router.post("/threads/{thread_id}/replies", status_code=201, dependencies=[require_roles("requester")])
def requester_reply(thread_id: str, body: ReplyIn, db: DB, user: CurrentUser):
    def go(ctx, data, now):
        t = replies.find_thread(data, thread_id)
        if t["counterpartType"] != "requester" or t["counterpartEmail"].lower() != user.email.lower():
            raise ActionError(403, "That request was not sent to you")
        replies.receive_reply(ctx, thread_id, body.body, True, now)

    return run(db, user, go)


@router.post("/threads/{thread_id}/messages/{message_id}/deliveries", status_code=201, dependencies=[STAFF])
def retry_delivery(thread_id: str, message_id: str, db: DB):
    data, version, toasts, outcome = outbox.retry(db, thread_id, message_id)
    if outcome == "missing":
        raise ApiError(404, "Message not found")
    if outcome == "already_sent":
        raise ApiError(409, "That email was already sent")
    return {"version": version, "data": data, "toasts": toasts, "outcome": outcome}


def _not_in_production() -> None:
    if settings.app_env == "production":
        raise ApiError(404, "Not found")


@router.post("/demo/invoices", status_code=201, dependencies=[STAFF])
def demo_invoice(db: DB, user: CurrentUser):
    _not_in_production()
    return run(db, user, lambda ctx, data, now: {"invoiceId": demo.create_demo_invoice(ctx, now)})


@router.post("/invoices/{invoice_id}/processings", status_code=201, dependencies=[STAFF])
def process_invoice(invoice_id: str, db: DB, user: CurrentUser):
    _not_in_production()
    return run(db, user, lambda ctx, data, now: demo.process_invoice(ctx, invoice_id, now))


@router.patch("/threads/{thread_id}")
def patch_thread(thread_id: str, body: ThreadPatch, db: DB, user: CurrentUser):
    def go(ctx, data, now):
        t = replies.find_thread(data, thread_id)
        if user.role == "requester" and t["counterpartEmail"].lower() != user.email.lower():
            raise ActionError(403, "That thread is not yours")
        demo.mark_thread_read(data, thread_id)

    return run(db, user, go, slim=True)


@router.post("/notifications/reads", status_code=201, dependencies=[STAFF])
def read_notifications(body: NotificationsRead, db: DB, user: CurrentUser):
    return run(db, user, lambda ctx, data, now: demo.mark_notifications_read(data, body.ids), slim=True)
