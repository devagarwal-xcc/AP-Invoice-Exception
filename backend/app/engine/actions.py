"""What people do to invoices and threads: approve, send, escalate, hold, reject, override, reply, change rules.

Ported from the mutators in frontend/src/store/store.ts and proven identical by tests/test_actions_parity.py.
Each action changes the AppState in place, writes the audit trail, feed and notifications exactly like the
frontend, and returns a ``Notice`` (the text the frontend shows as a toast).

The frontend hid buttons that did not apply; the server cannot rely on that, so every action first checks that
it is allowed for this role and state and raises ``ActionError`` (403 or 409) otherwise. There is no pay action:
the strongest outcome is "Approved for payment release". Finance releases payments outside this tool.
"""

from dataclasses import dataclass, field
from typing import Literal

from app.engine.agent import (
    AGENT,
    AP_MAILBOX,
    AP_SENDER,
    USERS,
    Actor,
    ReclassifyResult,
    add_feed,
    build_lines,
    log_audit,
    net_days,
    notify,
    reclassify_all,
    requester_actor,
    run_agent,
    supplier_actor,
    totals,
    uid,
    user_actor,
)
from app.engine.defaults import PEOPLE
from app.engine.format import DAY, HOUR, fmt_date, fmt_money, fmt_num, fmt_unit
from app.engine.models import CreditNote, DraftEmail, EmailTemplate, GoodsReceipt, GRNLine, Invoice, POLine
from app.engine.models import PurchaseOrder as PO
from app.engine.numbers import js_round, js_str, round2
from app.engine.policy import is_closed, primary_action
from app.engine.state import AppState, Message, Thread

RULES_LOG_ID = "RULES"
OVERRIDE_LABELS = {"approve": "approve as is", "reject": "reject invoice", "resolve": "mark as resolved"}
MIN_REASON = 10  # override and "not a duplicate" need a real reason (frontend Dialogs.tsx)

Tone = Literal["success", "info", "warning", "error"]


class ActionError(Exception):
    """The action is not allowed: 403 (this role may not) or 409 (not in this state)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class Notice:
    tone: Tone
    title: str
    message: str | None = None

    def to_json(self) -> dict:
        out = {"tone": self.tone, "title": self.title}
        if self.message is not None:
            out["message"] = self.message
        return out


@dataclass
class Outcome:
    """Result of one action: what happened (``kind``) and the notice for the user."""

    kind: str
    notice: Notice
    extra: dict = field(default_factory=dict)


# ---- helpers ------------------------------------------------------------------------------------------------


def _first(role: str) -> str:
    return USERS[role]["first"]


def _invoice(s: AppState, invoice_id: str) -> Invoice:
    inv = s.invoices.get(invoice_id)
    if inv is None:
        raise ActionError(404, f"Invoice {invoice_id} not found")
    return inv


def _thread(s: AppState, thread_id: str) -> Thread:
    t = next((x for x in s.threads if x.id == thread_id), None)
    if t is None:
        raise ActionError(404, f"Thread {thread_id} not found")
    return t


def _require_open(inv: Invoice) -> None:
    if inv.status == "Processing" or not inv.cls:
        raise ActionError(409, f"{inv.id} is still being processed by the agent")
    if is_closed(inv):
        raise ActionError(409, f"{inv.id} is closed ({inv.status})")


def _require_reason(reason: str, minimum: int = 1) -> str:
    reason = (reason or "").strip()
    if len(reason) < minimum:
        raise ActionError(
            422, "A reason is required" if minimum <= 1 else f"A reason of at least {minimum} characters is required"
        )
    return reason


def _can_edit_draft(inv: Invoice) -> bool:
    return bool(inv.draft) and not is_closed(inv) and not inv.awaiting_reply


def _out_message(s: AppState, d: DraftEmail, now: float, role: str, kind: str) -> Message:
    return Message(
        id=uid("msg"),
        direction="out",
        from_name=AP_SENDER,
        from_email=AP_MAILBOX,
        to_name=d.to_name,
        to_email=d.to,
        cc=d.cc,
        ts=now,
        subject=d.subject,
        body=d.body,
        drafted_by_agent=True,
        approved_by=_first(role),
        kind=kind,
    )


_WHAT = {
    "price": "price query",
    "qty": "quantity query",
    "grn": "delivery confirmation request",
    "po": "PO request",
    "duplicate": "duplicate notice",
}


# ---- the mutators (store.ts mSendDraft, mApproveRelease, mManagerApprove, mConfirmDuplicate, mEscalate) ----------


def _send_draft(s: AppState, inv: Invoice, now: float, role: str, accepted: bool) -> Notice | None:
    d = inv.draft
    if not d:
        return None
    actor = user_actor(role)
    v = s.vendors[inv.vendor_id]
    msg = _out_message(s, d, now, role, "query")
    t = next(
        (x for x in s.threads if x.invoice_id == inv.id and x.counterpart_email == d.to and x.status != "Closed"), None
    )
    if t is None:
        s.threads.append(
            Thread(
                id=uid("th"),
                invoice_id=inv.id,
                counterpart_name=d.to_name,
                counterpart_email=d.to,
                counterpart_type=d.recipient_type,
                subject=d.subject,
                status="Awaiting reply",
                messages=[msg],
                unread=False,
                last_outbound_at=now,
            )
        )
    else:
        t.messages.append(msg)
        t.status = "Awaiting reply"
        t.last_outbound_at = now
    inv.awaiting_reply = True
    inv.human_locked = True
    inv.manual_review = False
    inv.milestones["email"] = now
    if accepted:
        recommended = inv.cls.recommended_action if inv.cls else "Send drafted email"
        log_audit(s, inv.id, actor, "Recommendation approved", recommended, now - 1, "accepted")
    edited = f" (edited by {d.edited_by})" if d.edited else ""
    log_audit(s, inv.id, actor, f"Email sent to {d.to_name}", f"{d.subject}{edited}", now)
    to = v.name if d.recipient_type == "supplier" else d.to_name
    add_feed(s, "email", f"{_first(role)} sent {_WHAT[d.template]} to {to} for {inv.id}", inv.id, actor.name, now)
    return Notice("success", f"Email sent to {d.to_name}", f"{inv.id} is now awaiting reply · see Communications")


def _approve_release(s: AppState, inv: Invoice, now: float, role: str) -> Notice:
    actor = user_actor(role)
    inv.status = "Matched"
    inv.approval = "manager" if role == "manager" else "clerk"
    inv.approved_at = now
    inv.approved_by = actor.name
    inv.human_locked = True
    inv.milestones["resolved"] = now
    diagnosis = inv.cls.diagnosis if inv.cls else ""
    log_audit(
        s,
        inv.id,
        actor,
        "Approved for payment release",
        f"{diagnosis}; agent recommendation accepted. Finance releases payment outside this tool",
        now,
        "accepted",
    )
    add_feed(s, "approve", f"{_first(role)} approved {inv.id} for payment release", inv.id, actor.name, now)
    return Notice("success", f"{inv.id} approved for payment release", "Finance releases the payment outside this tool")


def _manager_approve(s: AppState, inv: Invoice, now: float) -> Notice:
    actor = user_actor("manager")
    v = s.vendors[inv.vendor_id]
    amount = fmt_money(inv.total, inv.currency)
    inv.approval = "manager"
    inv.approved_at = now
    inv.approved_by = actor.name
    inv.human_locked = True
    inv.awaiting_reply = False
    inv.manual_review = False
    if inv.status != "Matched":
        inv.status = "Resolved"
        inv.resolution = "Approved by manager"
        inv.resolved_at = now
    inv.milestones["resolved"] = now
    diagnosis = inv.cls.diagnosis if inv.cls else ""
    log_audit(
        s,
        inv.id,
        actor,
        "Approved by manager: approved for payment release",
        f"{diagnosis}. Accepted by AP Manager ({amount})",
        now,
        "accepted",
    )
    add_feed(s, "approve", f"Daniel approved {inv.id} ({amount}, {v.name}) as manager", inv.id, actor.name, now)
    notify(
        s,
        "approval",
        f"{inv.id} approved by Daniel Weber",
        f"{v.name} · {amount} approved for payment release",
        f"/invoice/{inv.id}",
        now,
    )
    return Notice("success", f"{inv.id} approved by manager", "Approved for payment release · Priya has been notified")


def _confirm_duplicate(s: AppState, inv: Invoice, now: float, role: str) -> Notice:
    actor = user_actor(role)
    v = s.vendors[inv.vendor_id]
    orig = inv.duplicate_of or (inv.cls.duplicate_of if inv.cls else None)
    amount = fmt_money(inv.total, inv.currency)
    inv.status = "Rejected"
    inv.duplicate_of = orig
    inv.resolution = f"Duplicate of {orig}"
    inv.resolved_at = now
    inv.human_locked = True
    inv.manual_review = False
    inv.milestones["resolved"] = now
    log_audit(
        s,
        inv.id,
        actor,
        "Duplicate confirmed",
        f"Rejected as duplicate of {orig}; {amount} double payment prevented",
        now,
        "accepted",
    )
    d = inv.draft
    if d:
        s.threads.append(
            Thread(
                id=uid("th"),
                invoice_id=inv.id,
                counterpart_name=d.to_name,
                counterpart_email=d.to,
                counterpart_type="supplier",
                subject=d.subject,
                status="Closed",
                unread=False,
                last_outbound_at=now,
                messages=[_out_message(s, d, now, role, "notice")],
            )
        )
        inv.milestones["email"] = now
        log_audit(s, inv.id, actor, f"Duplicate notice sent to {d.to_name}", d.subject, now + 1)
    add_feed(
        s,
        "duplicate",
        f"{_first(role)} confirmed {inv.id} as duplicate of {orig}: {amount} double payment prevented ({v.name})",
        inv.id,
        actor.name,
        now,
    )
    return Notice(
        "success",
        f"{inv.id} rejected as duplicate",
        f"Duplicate of {orig} · supplier notified · Duplicates prevented +1",
    )


def _escalate(s: AppState, inv: Invoice, note: str, now: float, role: str, accepted: bool) -> Notice:
    actor = user_actor(role)
    v = s.vendors[inv.vendor_id]
    amount = fmt_money(inv.total, inv.currency)
    was = inv.escalated
    inv.escalated = True
    inv.escalated_by = actor.name
    inv.escalation_note = note or None
    inv.human_locked = True
    inv.manual_review = False
    log_audit(
        s,
        inv.id,
        actor,
        "Escalation note added" if was else "Escalated to manager",
        f"Note: {note}" if note else "Assigned to Daniel Weber (AP Manager)",
        now,
        "accepted" if accepted else None,
    )
    add_feed(s, "escalate", f"{_first(role)} escalated {inv.id} to Daniel Weber ({amount})", inv.id, actor.name, now)
    quoted = f' · "{note}"' if note else ""
    notify(
        s,
        "escalation",
        f"{inv.id} escalated by {actor.name}",
        f"{v.name} · {amount}{quoted}",
        f"/invoice/{inv.id}",
        now,
    )
    return Notice("info", f"{inv.id} escalated to Daniel Weber", "Assigned to the AP Manager for approval")


def _approve(s: AppState, inv: Invoice, now: float, role: str, note: str = "") -> tuple[str, Notice] | None:
    """store.ts mApprove: carry out the role's main action. None when there is nothing to approve."""
    pa = primary_action(inv, role)
    if pa["disabled"]:
        return None
    kind = pa["kind"]
    if kind == "send_email":
        n = _send_draft(s, inv, now, role, True)
        return ("email", n) if n else None
    if kind == "approve_release":
        return "release", _approve_release(s, inv, now, role)
    if kind == "confirm_duplicate":
        return "duplicate", _confirm_duplicate(s, inv, now, role)
    if kind == "escalate":
        return "escalate", _escalate(s, inv, note, now, role, True)
    if kind == "manager_approve":
        return "manager", _manager_approve(s, inv, now)
    return None


# ---- invoice actions ----------------------------------------------------------------------------------------------


def approve(s: AppState, invoice_id: str, role: str, now: float, note: str = "") -> Outcome:
    """The main button ("Approve & Send"): send the draft, approve for release, confirm a duplicate, escalate."""
    inv = _invoice(s, invoice_id)
    pa = primary_action(inv, role)
    if pa["disabled"]:
        status = 403 if pa["label"] == "Requires manager approval" else 409
        raise ActionError(status, f"{inv.id}: {pa['label']}" + (f". {pa['tooltip']}" if pa.get("tooltip") else ""))
    if pa["kind"] == "manual":
        raise ActionError(409, f"{inv.id} is in manual review: send the edited email or use Override")
    res = _approve(s, inv, now, role, note.strip())
    if res is None:
        raise ActionError(409, f"Nothing to approve on {inv.id}")
    return Outcome(res[0], res[1])


def bulk_approve(s: AppState, invoice_ids: list[str], role: str, now: float) -> Outcome:
    """Approve several queue items; items this role cannot approve are skipped and reported."""
    counts: dict[str, int] = {}
    results = []
    n = 0
    for k, invoice_id in enumerate(invoice_ids):
        inv = s.invoices.get(invoice_id)
        if inv is None:
            results.append({"invoiceId": invoice_id, "outcome": None, "error": "not found"})
            continue
        res = _approve(s, inv, now + k, role)
        if res:
            counts[res[0]] = counts.get(res[0], 0) + 1
            n += 1
            results.append({"invoiceId": invoice_id, "outcome": res[0], "error": None})
        else:
            pa = primary_action(inv, role)
            results.append({"invoiceId": invoice_id, "outcome": None, "error": pa.get("tooltip") or pa["label"]})

    def plural(c: int, word: str) -> str:
        return f"{c} {word}{'s' if c > 1 else ''}"

    parts = [
        f"{plural(counts['email'], 'email')} sent" if counts.get("email") else "",
        f"{counts['release']} approved for release" if counts.get("release") else "",
        f"{plural(counts['duplicate'], 'duplicate')} confirmed" if counts.get("duplicate") else "",
        f"{counts['escalate']} escalated" if counts.get("escalate") else "",
        f"{counts['manager']} manager-approved" if counts.get("manager") else "",
    ]
    parts = [p for p in parts if p]
    notice = Notice(
        "success" if n else "warning",
        f"Approved {plural(n, 'item')}" if n else "Nothing approved",
        " · ".join(parts) or "Selected items need a different role or action",
    )
    return Outcome("bulk", notice, {"approved": n, "counts": counts, "results": results})


def send_draft(s: AppState, invoice_id: str, role: str, now: float) -> Outcome:
    """Send the drafted (possibly edited) email. Also the way out of manual review."""
    inv = _invoice(s, invoice_id)
    _require_open(inv)
    if inv.awaiting_reply:
        raise ActionError(409, f"{inv.id} is already awaiting a reply")
    if not inv.draft:
        raise ActionError(409, f"{inv.id} has no draft email")
    if inv.status == "On hold" and inv.held_by != "Agent":
        raise ActionError(409, f"{inv.id} is on hold: release the hold first")
    if role == "clerk" and (inv.escalated or (inv.cls and inv.cls.requires_manager)):
        raise ActionError(403, "Requires manager approval: items above the manager threshold need Daniel Weber")
    accepted = bool(inv.cls and inv.cls.action_kind == "send_email" and not inv.manual_review)
    notice = _send_draft(s, inv, now, role, accepted)
    assert notice is not None
    return Outcome("email", notice)


def escalate(s: AppState, invoice_id: str, role: str, now: float, note: str = "") -> Outcome:
    inv = _invoice(s, invoice_id)
    _require_open(inv)
    if role != "clerk":
        raise ActionError(403, "You are the AP Manager: items are escalated to you")
    if inv.awaiting_reply:
        raise ActionError(409, f"{inv.id} is awaiting a reply")
    accepted = bool(inv.cls and inv.cls.action_kind == "escalate" and not inv.escalated)
    return Outcome("escalate", _escalate(s, inv, note.strip(), now, role, accepted))


def hold(s: AppState, invoice_id: str, role: str, now: float, reason: str) -> Outcome:
    inv = _invoice(s, invoice_id)
    _require_open(inv)
    if inv.status == "On hold":
        raise ActionError(409, f"{inv.id} is already on hold")
    reason = _require_reason(reason)
    actor = user_actor(role)
    inv.status = "On hold"
    inv.hold_reason = reason
    inv.held_by = actor.name
    inv.human_locked = True
    inv.manual_review = False
    log_audit(s, inv.id, actor, "Put on hold", reason, now)
    add_feed(s, "hold", f"{_first(role)} put {inv.id} on hold: {reason}", inv.id, actor.name, now)
    return Outcome("hold", Notice("warning", f"{inv.id} put on hold", reason))


def release_hold(s: AppState, invoice_id: str, role: str, now: float) -> Outcome:
    inv = _invoice(s, invoice_id)
    if inv.status != "On hold":
        raise ActionError(409, f"{inv.id} is not on hold")
    if inv.held_by == "Agent":
        raise ActionError(
            409, f"{inv.id} is held by the agent as a likely duplicate: confirm it or mark it as not a duplicate"
        )
    actor = user_actor(role)
    log_audit(s, inv.id, actor, "Hold released", "Returned to the agent for re-evaluation", now)
    inv.human_locked = False
    inv.manual_review = False
    inv.held_by = None
    inv.hold_reason = None
    inv.status = "Exception"
    run_agent(s, inv, now + 1)
    add_feed(
        s, "process", f"{_first(role)} released hold on {inv.id}; agent re-evaluated it", inv.id, actor.name, now + 2
    )
    return Outcome("release_hold", Notice("info", f"Hold released on {inv.id}", inv.cls.diagnosis if inv.cls else None))


def reject_recommendation(s: AppState, invoice_id: str, role: str, now: float, reason: str) -> Outcome:
    """Reject the agent's recommendation: the invoice moves to manual review (it is not rejected itself)."""
    inv = _invoice(s, invoice_id)
    _require_open(inv)
    if inv.manual_review:
        raise ActionError(409, f"{inv.id} is already in manual review")
    if inv.awaiting_reply:
        raise ActionError(409, f"{inv.id} is awaiting a reply")
    if primary_action(inv, role)["kind"] == "none":
        raise ActionError(409, f"There is no recommendation to reject on {inv.id}")
    reason = _require_reason(reason)
    actor = user_actor(role)
    inv.manual_review = True
    inv.human_locked = True
    was = inv.cls.recommended_action if inv.cls else None
    log_audit(s, inv.id, actor, "Agent recommendation rejected", f"{reason} (was: {was})", now, "rejected")
    add_feed(
        s,
        "reject",
        f"{_first(role)} rejected the agent's recommendation on {inv.id}: moved to manual review",
        inv.id,
        actor.name,
        now,
    )
    return Outcome("reject", Notice("warning", f"Recommendation rejected · {inv.id}", "Moved to manual review"))


def override(s: AppState, invoice_id: str, role: str, now: float, alt: str, reason: str) -> Outcome:
    """Overrule the agent: approve as is, reject the invoice, or mark it resolved."""
    inv = _invoice(s, invoice_id)
    _require_open(inv)
    if alt not in OVERRIDE_LABELS:
        raise ActionError(422, "action must be approve, reject or resolve")
    reason = _require_reason(reason, MIN_REASON)
    if alt == "approve" and role == "clerk" and (inv.escalated or (inv.cls and inv.cls.requires_manager)):
        raise ActionError(403, "Requires manager approval: only the AP Manager can approve this invoice")
    actor = user_actor(role)
    label = OVERRIDE_LABELS[alt]
    inv.awaiting_reply = False
    inv.manual_review = False
    inv.human_locked = True
    inv.resolved_at = now
    inv.milestones["resolved"] = now
    if alt == "approve":
        inv.status = "Resolved"
        inv.resolution = "Overridden: approved as is"
        inv.approval = "manager" if role == "manager" else "clerk"
        inv.approved_at = now
        inv.approved_by = actor.name
    elif alt == "reject":
        inv.status = "Rejected"
        inv.resolution = f"Rejected by {actor.name}"
        inv.duplicate_of = inv.duplicate_of if inv.exception_type == "Duplicate" else None
    else:
        inv.status = "Resolved"
        inv.resolution = "Marked as resolved manually"
    recommended = inv.cls.recommended_action if inv.cls else None
    log_audit(s, inv.id, actor, f"Override: {label}", f"{reason} (agent recommended: {recommended})", now, "overridden")
    add_feed(s, "override", f"{_first(role)} overrode the agent on {inv.id}: {label}", inv.id, actor.name, now)
    return Outcome(
        "override",
        Notice(
            "success",
            f"Override applied · {inv.id}",
            f"{label[0].upper()}{label[1:]} · counts against agent acceptance rate",
        ),
    )


def not_duplicate(s: AppState, invoice_id: str, role: str, now: float, reason: str) -> Outcome:
    """Release an agent duplicate hold; the agent re-runs the match without the duplicate check."""
    inv = _invoice(s, invoice_id)
    if not (inv.status == "On hold" and inv.held_by == "Agent") or inv.manual_review:
        raise ActionError(409, f"{inv.id} is not held as a likely duplicate")
    reason = _require_reason(reason, MIN_REASON)
    actor = user_actor(role)
    log_audit(s, inv.id, actor, "Override: not a duplicate", reason, now, "overridden")
    inv.not_duplicate = True
    inv.human_locked = False
    inv.manual_review = False
    run_agent(s, inv, now + 1)
    add_feed(
        s,
        "override",
        f"{_first(role)} marked {inv.id} as not a duplicate; agent re-ran the match",
        inv.id,
        actor.name,
        now + 2,
    )
    return Outcome(
        "not_duplicate",
        Notice("info", f"{inv.id} released from duplicate hold", inv.cls.diagnosis if inv.cls else None),
    )


DRAFT_FIELDS = ("subject", "body", "to", "to_name", "cc")


def update_draft(s: AppState, invoice_id: str, role: str, now: float, patch: dict[str, str]) -> Outcome:
    """Edit the drafted email. The first edit is audited ("Draft edited")."""
    inv = _invoice(s, invoice_id)
    if not _can_edit_draft(inv):
        raise ActionError(409, f"The draft of {inv.id} cannot be edited now")
    patch = {k: v for k, v in patch.items() if k in DRAFT_FIELDS and v is not None}
    if not patch:
        raise ActionError(422, "Nothing to change: give subject, body, to, toName or cc")
    # Copy first: run_agent may share this object with cls.draft_email, which must keep the agent's version
    # (the frontend gets the same effect from immer's copy-on-write).
    inv.draft = inv.draft.model_copy(update=patch)
    if not inv.draft.edited:
        actor = user_actor(role)
        inv.draft.edited = True
        inv.draft.edited_by = actor.name
        log_audit(s, inv.id, actor, "Draft edited", f"Edited by {actor.name}", now)
    return Outcome("draft_edited", Notice("success", "Draft saved"))


def regenerate_draft(s: AppState, invoice_id: str, role: str, now: float) -> Outcome:
    inv = _invoice(s, invoice_id)
    if not _can_edit_draft(inv) or not (inv.cls and inv.cls.draft_email):
        raise ActionError(409, f"The draft of {inv.id} cannot be reset now")
    inv.draft = inv.cls.draft_email.model_copy(update={"edited": False})
    log_audit(s, inv.id, user_actor(role), "Draft reset to agent version", "Edits discarded", now)
    return Outcome("draft_reset", Notice("info", "Draft reset", "Restored the agent-drafted email"))


# ---- threads: follow-ups and replies --------------------------------------------------------------------------------


def _require_awaiting(s: AppState, t: Thread) -> Invoice:
    inv = s.invoices[t.invoice_id]
    if t.status == "Closed" or not inv.awaiting_reply:
        raise ActionError(409, f"No reply is awaited on this thread ({inv.id})")
    return inv


def send_follow_up(s: AppState, thread_id: str, role: str, now: float) -> Outcome:
    t = _thread(s, thread_id)
    inv = _require_awaiting(s, t)
    since = now - t.last_outbound_at
    if since <= s.settings.follow_up_hours * HOUR:
        raise ActionError(
            409, f"A follow-up is due {js_str(s.settings.follow_up_hours)}h after the last email; it is too early"
        )
    actor = user_actor(role)
    first = t.counterpart_name.split(" ")[0]
    hours = js_round(since / HOUR)
    ago = f"{js_round(hours / 24)} days" if hours >= 48 else f"{hours} hours"
    t.messages.append(
        Message(
            id=uid("msg"),
            direction="out",
            from_name=AP_SENDER,
            from_email=AP_MAILBOX,
            to_name=t.counterpart_name,
            to_email=t.counterpart_email,
            ts=now,
            subject=f"Follow-up: {t.subject}",
            body=(
                f"Dear {first},\n\nFollowing up on our message from {ago} ago about invoice {inv.vendor_ref} "
                f"({inv.id}). "
                "We are holding the invoice until this is resolved, which may affect your payment date.\n\n"
                "Could you please reply at your earliest convenience?\n\n"
                "Kind regards,\nAccounts Payable\nNorthwind Manufacturing"
            ),
            drafted_by_agent=True,
            approved_by=_first(role),
            kind="followup",
        )
    )
    t.status = "Follow-up sent"
    t.last_outbound_at = now
    log_audit(
        s,
        inv.id,
        actor,
        "Follow-up sent",
        f"Drafted by Agent: no reply after {hours}h (interval {js_str(s.settings.follow_up_hours)}h)",
        now,
    )
    add_feed(s, "email", f"{_first(role)} sent follow-up to {t.counterpart_name} for {inv.id}", inv.id, actor.name, now)
    return Outcome(
        "follow_up",
        Notice("success", f"Follow-up sent to {t.counterpart_name}", f"{inv.id} · thread marked Follow-up sent"),
    )


def _reply_for(s: AppState, inv: Invoice, t: Thread, now: float) -> tuple[str, str]:
    """store.ts replyFor: the simulated counterpart's answer (body, summary)."""
    v = s.vendors[inv.vendor_id]
    cls = inv.cls
    cur = inv.currency
    lines = cls.match_lines if cls else []
    if t.counterpart_type == "requester":
        p = PEOPLE.get(t.counterpart_name)
        name, department = (p.name, p.department) if p else (t.counterpart_name, "")
        first = name.split(" ")[0]
        if inv.exception_type == "Missing GRN":
            items = ", ".join(f"{fmt_num(ln.qty)} × {ln.description}" for ln in inv.lines)
            return (
                f"Hi,\n\nYes, confirmed: everything arrived on {fmt_date(now - 2 * DAY)} in good condition ({items}). "
                f"Please go ahead and post the receipt.\n\nThanks,\n{first}\n{department}",
                "Delivery confirmed in full",
            )
        po = f"PO-{s.counters.po}"
        return (
            f"Hi,\n\nThe PO has now been approved: {po}. The work was completed on site and I've signed it off as "
            f"received.\n\nThanks,\n{first}\n{department}",
            f"{po} raised and service confirmed",
        )
    price_only = (
        inv.exception_type == "Qty mismatch"
        and any(not ln.price_ok for ln in lines)
        and not any(not ln.qty_ok for ln in lines)
    )
    if inv.exception_type == "Price variance" or price_only:
        bad = [ln for ln in lines if not ln.price_ok]
        acc = 0.0
        for ln in bad:
            acc += max(0, ln.price_variance_amt or 0)
        amt = round2(acc)
        cn = "CN-0912" if inv.id == "INV-2207" else f"CN-0{s.counters.cn}"
        which = (
            f"the PO price of {fmt_unit(bad[0].price_po or 0, cur)} for {bad[0].description} applies"
            if len(bad) == 1
            else "the PO prices apply"
        )
        return (
            f"Dear Accounts Payable,\n\nThank you for flagging this. You are right: {which}. We have issued "
            f"credit note "
            f"{cn} for {fmt_money(amt, cur)} to cover the difference; please find it attached.\n\n"
            f"Kind regards,\n{v.contact}\n{v.name}",
            f"Credit note {cn} for {fmt_money(amt, cur)}",
        )
    if inv.exception_type == "Qty mismatch":
        bad = [ln for ln in lines if not ln.qty_ok or not ln.price_ok]
        acc = 0.0
        for ln in bad:
            acc += max(0, ln.qty_variance or 0) * ln.price_inv + (
                0 if ln.price_ok else max(0, ln.price_variance_amt or 0)
            )
        amt = round2(acc)
        cn = f"CN-0{s.counters.cn}"
        first_bad = bad[0] if bad else None
        shipped = fmt_num((first_bad.qty_grn if first_bad else None) or 0)
        what = first_bad.description if first_bad else "undefined"
        return (
            f"Dear Accounts Payable,\n\nApologies: we invoiced the full order but only {shipped} × {what} were "
            "shipped. The balance is on back-order and will be invoiced separately when delivered. We have issued a "
            f"partial credit note {cn} for {fmt_money(amt, cur)}.\n\nKind regards,\n{v.contact}\n{v.name}",
            f"Partial credit note {cn} for {fmt_money(amt, cur)}",
        )
    return (
        f"Dear Accounts Payable,\n\nThank you, we have noted this and updated our records.\n\n"
        f"Kind regards,\n{v.contact}\n{v.name}",
        "Acknowledged",
    )


_FX = {"USD": 1, "EUR": 1.08, "GBP": 1.27}


def _apply_reply(s: AppState, inv: Invoice, t: Thread, now: float) -> Notice:
    """store.ts mApplyReply: post the GRN / link the PO (requester), or record the credit note (supplier)."""
    v = s.vendors[inv.vendor_id]
    inv.awaiting_reply = False
    if t.counterpart_type == "requester":
        who = t.counterpart_name
        if inv.exception_type == "Missing GRN" and inv.po_no:
            grn_no = f"GRN-{s.counters.grn}"
            s.counters.grn += 1
            s.grns[inv.po_no] = GoodsReceipt(
                no=grn_no,
                po_no=inv.po_no,
                received_at=now,
                posted_by=f"Agent (confirmed by {who})",
                lines=[GRNLine(description=ln.description, qty_received=ln.qty) for ln in inv.lines],
            )
            log_audit(
                s,
                inv.id,
                AGENT,
                f"{grn_no} posted",
                f"Delivery confirmed by {who} (Requester); goods receipt posted against {inv.po_no}",
                now,
            )
            add_feed(s, "resolve", f"Posted {grn_no} for {inv.id} after {who} confirmed delivery", inv.id, "Agent", now)
        else:
            po_no = f"PO-{s.counters.po}"
            s.counters.po += 1
            s.pos[po_no] = PO(
                no=po_no,
                vendor_id=inv.vendor_id,
                requester=who,
                created_at=now,
                lines=[POLine(description=ln.description, qty=ln.qty, unit_price=ln.unit_price) for ln in inv.lines],
            )
            grn_no = f"GRN-{s.counters.grn}"
            s.counters.grn += 1
            s.grns[po_no] = GoodsReceipt(
                no=grn_no,
                po_no=po_no,
                received_at=now,
                posted_by=f"Agent (service confirmed by {who})",
                lines=[GRNLine(description=ln.description, qty_received=ln.qty) for ln in inv.lines],
            )
            inv.po_no = po_no
            log_audit(s, inv.id, AGENT, f"{po_no} linked", f"PO raised by {who}; linked to {inv.id}", now)
            log_audit(s, inv.id, AGENT, f"{grn_no} posted", f"Service completion confirmed by {who}", now + 1)
            add_feed(s, "resolve", f"Linked {po_no} and posted {grn_no} for {inv.id}", inv.id, "Agent", now)
        inv.human_locked = False
        run_agent(s, inv, now + 2)
        if inv.status == "Matched":
            result = "Matched · auto-approved" if inv.approval == "auto" else "Matched · ready for approval"
        else:
            result = inv.status
        return Notice("success", f"{inv.id} re-matched: {result}", "3-way match re-run with the new documents")

    lines = inv.cls.match_lines if inv.cls else []
    acc = 0.0
    if inv.exception_type == "Qty mismatch":
        for ln in lines:
            acc += (0 if ln.qty_ok else max(0, ln.qty_variance or 0) * ln.price_inv) + (
                0 if ln.price_ok else max(0, ln.price_variance_amt or 0)
            )
    else:
        for ln in lines:
            acc += 0 if ln.price_ok else max(0, ln.price_variance_amt or 0)
    amt = round2(acc)
    if inv.id == "INV-2207":
        cn = "CN-0912"
    else:
        cn = f"CN-0{s.counters.cn}"
        s.counters.cn += 1
    inv.credit_note = CreditNote(no=cn, amount=amt, recorded_at=now)
    also = " and GRN" if inv.exception_type == "Qty mismatch" else ""
    log_audit(
        s,
        inv.id,
        AGENT,
        "Credit note recorded",
        f"{cn} for {fmt_money(amt, inv.currency)} from {v.name}; net invoice now matches PO{also}",
        now,
    )
    inv.status = "Resolved"
    inv.resolution = f"Credit note {cn}"
    inv.resolved_at = now + 1
    inv.milestones["resolved"] = now + 1
    log_audit(
        s,
        inv.id,
        AGENT,
        "Resolved",
        f"Exception closed with credit note {cn}; ready for payment release by finance",
        now + 1,
    )
    add_feed(
        s,
        "resolve",
        f"Resolved {inv.id}: credit note {cn} ({fmt_money(amt, inv.currency)}) recorded from {v.name}",
        inv.id,
        "Agent",
        now + 1,
    )
    return Notice(
        "success",
        f"{inv.id} resolved",
        f"Credit note {cn} recorded · savings +{fmt_money(amt * _FX[inv.currency], 'USD')}",
    )


def receive_reply(s: AppState, thread_id: str, now: float, note: str = "", from_requester: bool = False) -> Outcome:
    """A reply arrives on a thread (store.ts runReply) and the agent processes it at once (mApplyReply).

    Until the mailbox is connected (phase 8) replies are simulated: AP staff press "Simulate reply", and the
    requester answers in her inbox (``from_requester``, with her typed ``note``).
    """
    t = _thread(s, thread_id)
    inv = _require_awaiting(s, t)
    v = s.vendors[inv.vendor_id]
    body, summary = _reply_for(s, inv, t, now)
    typed = note.strip()
    if typed:
        body = f"{typed}\n\n{t.counterpart_name.split(' ')[0]}"
    is_req = t.counterpart_type == "requester"
    person = PEOPLE.get(t.counterpart_name)
    from_email = (person.email if person else t.counterpart_email) if is_req else v.email
    t.messages.append(
        Message(
            id=uid("msg"),
            direction="in",
            from_name=t.counterpart_name,
            from_email=from_email,
            to_name="Accounts Payable",
            to_email=AP_MAILBOX,
            ts=now,
            subject=f"RE: {t.subject}",
            body=body,
            kind="reply",
        )
    )
    t.status = "Replied"
    t.unread = True
    inv.milestones["reply"] = now
    who = t.counterpart_name if is_req else v.name
    quoted = f' · "{typed[:80]}"' if typed else ""
    mailbox = " (sent from requester mailbox)" if from_requester else ""
    actor: Actor = requester_actor(t.counterpart_name) if is_req else supplier_actor(v)
    log_audit(s, inv.id, actor, "Reply received", f"{summary}{quoted}{mailbox}", now)
    add_feed(s, "reply", f"{who} replied on {inv.id}: {summary}", inv.id, who, now)
    notify(s, "reply", f"Reply from {who} on {inv.id}", summary, f"/communications/{t.id}", now)
    notice = _apply_reply(s, inv, t, now)
    return Outcome("reply", notice, {"summary": summary})


# ---- reading marks ------------------------------------------------------------------------------------------------


def mark_thread_read(s: AppState, thread_id: str) -> None:
    _thread(s, thread_id).unread = False


def mark_notification_read(s: AppState, notification_id: str) -> None:
    n = next((x for x in s.notifications if x.id == notification_id), None)
    if n is None:
        raise ActionError(404, f"Notification {notification_id} not found")
    n.read = True


def mark_all_notifications_read(s: AppState) -> int:
    changed = sum(1 for n in s.notifications if not n.read)
    for n in s.notifications:
        n.read = True
    return changed


# ---- rules (manager) ----------------------------------------------------------------------------------------------

SETTING_FIELDS = (
    "price_tol_pct",
    "price_tol_amt",
    "qty_tol_pct",
    "auto_approve_under",
    "manager_threshold",
    "dup_sensitivity",
    "follow_up_hours",
    "autonomy",
)


def update_settings(s: AppState, patch: dict, label: str, role: str, now: float) -> Outcome:
    """Change rules, then re-classify every unlocked invoice (store.ts updateSettings)."""
    keys = [k for k in SETTING_FIELDS if k in patch and patch[k] is not None and getattr(s.settings, k) != patch[k]]
    if not keys:
        return Outcome("unchanged", Notice("info", "No changes"), {"changed": [], "reclassify": ReclassifyResult()})
    for k in keys:
        setattr(s.settings, k, patch[k])
    by_name = USERS[role]["name"]
    r = reclassify_all(s, by_name, now)
    if any(k.startswith("price_tol") or k == "qty_tol_pct" for k in keys):
        rule = "tolerance"
    elif "dup_sensitivity" in keys:
        rule = "sensitivity"
    elif "autonomy" in keys:
        rule = "autonomy setting"
    elif "follow_up_hours" in keys:
        rule = "interval"
    else:
        rule = "threshold"

    def s_(n: int) -> str:
        return "" if n == 1 else "s"

    parts = [
        f"{r.resolved} exception{s_(r.resolved)} resolved by the new {rule}",
        f"{r.new_exceptions} new exception{s_(r.new_exceptions)}",
    ]
    if r.updated:
        parts.append(f"{r.updated} other update{s_(r.updated)}")
    total = len(s.invoices)
    ids = f" ({', '.join(r.changed_ids)})" if r.changed_ids else ""
    log_audit(
        s,
        RULES_LOG_ID,
        user_actor(role),
        f"Rule changed: {label}",
        f"Re-classified {total} invoices: {r.evaluated} open re-evaluated, {r.resolved} resolved, "
        f"{r.new_exceptions} new exception{s_(r.new_exceptions)}{ids}",
        now,
    )
    add_feed(
        s,
        "rules",
        f"{by_name} changed {label}: re-classified {total} invoices ({r.resolved} resolved, "
        f"{r.new_exceptions} new exception{s_(r.new_exceptions)})",
        None,
        by_name,
        now,
    )
    if r.changed_ids:
        more = "…" if len(r.changed_ids) > 4 else ""
        notify(
            s,
            "rules",
            "Rules changed: invoices re-classified",
            f"{label}: {', '.join(r.changed_ids[:4])}{more}",
            "/queue",
            now,
        )
    camel = {k: "".join(w.capitalize() if i else w for i, w in enumerate(k.split("_"))) for k in keys}
    return Outcome(
        "settings",
        Notice(
            "info", f"{label} · re-classified {total} invoices", f"{r.evaluated} open re-evaluated: {', '.join(parts)}"
        ),
        {"changed": [camel[k] for k in keys], "reclassify": r},
    )


def update_template(s: AppState, key: str, tpl: EmailTemplate, role: str, now: float) -> Outcome:
    """Replace an email template and refresh the open, unedited drafts that use it."""
    if key not in s.settings.templates:
        raise ActionError(404, f"Template {key} not found")
    s.settings.templates[key] = tpl
    n = 0
    for inv in list(s.invoices.values()):
        d = inv.draft
        if (
            d
            and d.template == key
            and not d.edited
            and not inv.awaiting_reply
            and not inv.human_locked
            and inv.status not in ("Resolved", "Rejected")
        ):
            run_agent(s, inv, now, quiet=True)
            n += 1
    drafts = f"{n} open draft{'' if n == 1 else 's'}"
    name = USERS[role]["name"]
    log_audit(
        s,
        RULES_LOG_ID,
        user_actor(role),
        f"Template updated: {tpl.name}",
        f"{drafts} refreshed with the new wording",
        now,
    )
    add_feed(
        s,
        "rules",
        f'{name} updated the "{tpl.name}" template ({n} draft{"" if n == 1 else "s"} refreshed)',
        None,
        name,
        now,
    )
    return Outcome(
        "template", Notice("success", "Template saved", f"{drafts} refreshed with the new wording"), {"refreshed": n}
    )


# ---- processing (demo intake until documents and the mailbox arrive) ------------------------------------------------


def _finish_processing(s: AppState, inv: Invoice, now: float) -> Notice:
    run_agent(s, inv, now)
    cls = inv.cls
    assert cls is not None
    if inv.status == "Matched" and inv.approval == "auto":
        v = s.vendors[inv.vendor_id]
        notify(
            s,
            "auto",
            f"Auto-approved {inv.id}",
            f"{v.name} · {fmt_money(inv.total, inv.currency)} · {cls.diagnosis}",
            f"/invoice/{inv.id}",
            now,
        )
        return Notice("success", f"{inv.id} auto-approved", cls.diagnosis)
    if inv.status == "Matched":
        message = (
            "Suggest only mode: approve it from the Exception Queue"
            if s.settings.autonomy == "suggest"
            else cls.diagnosis
        )
        return Notice("info", f"{inv.id} matched: ready for approval", message)
    return Notice("warning", f"{inv.id}: {inv.exception_type}", cls.recommended_action)


def process_new_invoice(s: AppState, now: float) -> Outcome:
    """Demo intake ("Process new invoice"): the next sample invoice with its PO and goods receipt through the agent.

    store.ts processNewInvoice + runProcessing, without the animation.
    """
    templates = s.catalog.new_invoice_templates
    if not templates:
        raise ActionError(409, "No demo invoice templates")
    tpl = templates[s.counters.new_tpl % len(templates)]
    v = s.vendors[tpl.v]
    meta = s.catalog.vendor_meta[tpl.v]
    invoice_id = f"INV-{s.counters.invoice}"
    s.counters.invoice += 1
    po_no = f"PO-{s.counters.po}"
    s.counters.po += 1
    requester = tpl.req or meta.requester
    s.pos[po_no] = PO(
        no=po_no,
        vendor_id=v.id,
        requester=requester,
        created_at=now - 12 * DAY,
        lines=[
            POLine(description=ln[0], qty=ln[1], unit_price=ln[3] if len(ln) > 3 and ln[3] is not None else ln[2])
            for ln in tpl.lines
        ],
    )
    s.grns[po_no] = GoodsReceipt(
        no=f"GRN-{5560 + s.counters.new_tpl}",
        po_no=po_no,
        received_at=now - 20 * HOUR,
        posted_by="Warehouse (SAP MIGO)",
        lines=[
            GRNLine(description=ln[0], qty_received=ln[4] if len(ln) > 4 and ln[4] is not None else ln[1])
            for ln in tpl.lines
        ],
    )
    s.counters.new_tpl += 1
    lines = build_lines(invoice_id, tpl.lines)
    tax_rate = tpl.tax if tpl.tax is not None else meta.tax
    t = totals(lines, tax_rate)
    invoice_date = now - DAY
    inv = Invoice(
        id=invoice_id,
        vendor_id=v.id,
        vendor_ref=f"{v.ref_prefix}{50000 + s.counters.invoice}",
        currency=v.currency,
        invoice_date=invoice_date,
        received_at=now,
        due_date=invoice_date + net_days(meta.terms) * DAY,
        terms=meta.terms,
        po_no=po_no,
        requester=requester,
        lines=lines,
        tax_rate=tax_rate,
        **t,
        extraction_confidence=97,
        status="Processing",
        milestones={"received": now},
    )
    s.invoices[invoice_id] = inv
    log_audit(s, invoice_id, AGENT, "Invoice received", f"PDF received via {AP_MAILBOX} from {v.email}", now)
    add_feed(
        s,
        "receive",
        f"Received {invoice_id} from {v.name} ({fmt_money(t['total'], v.currency)})",
        invoice_id,
        "Agent",
        now,
    )
    inv.milestones["extracted"] = now
    log_audit(
        s,
        invoice_id,
        AGENT,
        f"Extracted {len(inv.lines)} line items",
        f"OCR confidence {js_str(inv.extraction_confidence)}%; header fields, PO reference, totals and terms captured",
        now,
    )
    return Outcome("processed", _finish_processing(s, inv, now), {"invoiceId": invoice_id})


def complete_processing(s: AppState, invoice_id: str, now: float) -> Outcome:
    """Finish an invoice that is still Processing (the seed starts two that way): store.ts completeSeedProcessing."""
    inv = _invoice(s, invoice_id)
    if inv.status != "Processing":
        raise ActionError(409, f"{inv.id} is not processing")
    n = len(inv.lines)
    log_audit(
        s,
        inv.id,
        AGENT,
        f"Extracted {n} line item{'s' if n > 1 else ''}",
        f"OCR confidence {js_str(inv.extraction_confidence)}%",
        now - 2000,
    )
    run_agent(s, inv, now)
    if inv.status == "Matched":
        label = "auto-approved" if inv.approval == "auto" else "ready for approval"
    else:
        label = f"{inv.exception_type} flagged"
    notice = Notice(
        "info" if inv.status == "Matched" else "warning",
        f"{inv.id} processed: {label}",
        inv.cls.diagnosis if inv.cls else None,
    )
    return Outcome("processed", notice)
