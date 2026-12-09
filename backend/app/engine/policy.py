"""Queue maths and role policy: priority, SLA, discounts, open/closed, the main action per role, status labels."""

import re

from app.engine.format import DAY, HOUR, to_usd
from app.engine.models import Invoice

TEMPLATE_FOR: dict[str, str] = {
    "Price variance": "price",
    "Qty mismatch": "qty",
    "Missing GRN": "grn",
    "Missing PO": "po",
    "Duplicate": "duplicate",
}


def age_hours(inv: Invoice, now: float) -> float:
    return max(0.1, (now - inv.received_at) / HOUR)


def amount_usd(inv: Invoice) -> float:
    return to_usd(inv.total, inv.currency)


def priority(inv: Invoice, now: float) -> float:
    """Queue order: bigger and older first."""
    return amount_usd(inv) * age_hours(inv, now)


def sla_level(inv: Invoice, now: float) -> str:
    h = age_hours(inv, now)
    if h > 120:
        return "red"
    if h > 48:
        return "amber"
    return "normal"


_DISCOUNT = re.compile(r"^(\d+(?:\.\d+)?)/(\d+)")


def parse_discount(terms: str) -> tuple[float, int] | None:
    """'2/10 Net 30' -> (2.0, 10)."""
    m = _DISCOUNT.match(terms)
    return (float(m.group(1)), int(m.group(2))) if m else None


def discount_captured_usd(inv: Invoice) -> float:
    """Early-payment discount captured (USD) if the invoice was approved inside the discount window."""
    d = parse_discount(inv.terms)
    if not d:
        return 0
    approved_at = inv.approved_at
    if approved_at is None and inv.status == "Resolved" and inv.resolution != "Marked as resolved manually":
        approved_at = inv.resolved_at
    if not approved_at:
        return 0
    if inv.status == "Rejected":
        return 0
    pct, days = d
    if approved_at - inv.invoice_date > days * DAY:
        return 0
    return to_usd(inv.total, inv.currency) * (pct / 100)


def credit_usd(inv: Invoice) -> float:
    return to_usd(inv.credit_note.amount, inv.currency) if inv.credit_note else 0


def is_closed(inv: Invoice) -> bool:
    return inv.status in ("Resolved", "Rejected") or (inv.status == "Matched" and inv.approval is not None)


def is_open(inv: Invoice) -> bool:
    return inv.status != "Processing" and not is_closed(inv)


def _action(kind: str, label: str, disabled: bool, tooltip: str | None = None) -> dict:
    a: dict = {"kind": kind, "label": label, "disabled": disabled}
    if tooltip is not None:
        a["tooltip"] = tooltip
    return a


def primary_action(inv: Invoice, role: str) -> dict:
    """The main button for this invoice and role: ``{kind, label, disabled, tooltip?}``."""
    cls = inv.cls
    if not cls or inv.status == "Processing":
        return _action("none", "Processing", True)
    if is_closed(inv):
        return _action("none", "Closed", True)
    if inv.awaiting_reply:
        return _action("none", "Awaiting reply", True, "Waiting for a reply. See Communications")
    if inv.manual_review:
        return _action("manual", "Manual review", False, "Agent recommendation rejected; resolve manually")
    if inv.status == "On hold" and inv.held_by != "Agent":
        return _action("none", "On hold", True, inv.hold_reason)
    if cls.action_kind == "confirm_duplicate":
        return _action("confirm_duplicate", "Approve", False)
    if inv.escalated or cls.requires_manager:
        if role == "manager":
            return _action("manager_approve", "Approve", False, "Approve for payment release as AP Manager")
        tooltip = (
            "Over the manager threshold: only the AP Manager can approve. You can escalate."
            if cls.requires_manager
            else "Escalated to the AP Manager"
        )
        return _action("none", "Requires manager approval", True, tooltip)
    if cls.action_kind == "escalate" and role == "manager":
        return _action("manager_approve", "Approve", False)
    return _action(cls.action_kind, "Approve", False)


def status_label(inv: Invoice) -> str:
    match inv.status:
        case "Processing":
            return "Processing"
        case "Matched":
            if inv.approval == "auto":
                return "Auto-approved"
            if inv.approval == "manager":
                return "Approved by manager"
            if inv.approval == "clerk":
                return "Approved for release"
            return "Awaiting manager" if inv.escalated else "Ready for approval"
        case "Exception":
            if inv.manual_review:
                return "Manual review"
            if inv.awaiting_reply:
                return "Awaiting reply"
            if inv.escalated:
                return "Escalated"
            return "Exception"
        case "On hold":
            if inv.duplicate_of:
                return "Likely duplicate"
            if inv.held_by and inv.held_by != "Agent":
                return f"Held by {inv.held_by.split(' ')[0]}"
            return "Held by agent"
        case "Resolved":
            return inv.resolution or "Resolved"
        case "Rejected":
            return "Rejected (duplicate)" if inv.duplicate_of else "Rejected"
    return inv.status


def _first(name: str | None) -> str:
    return (name or "").split(" ")[0]


def agent_action_text(inv: Invoice) -> str:
    """The Inbox's "Agent action" column (frontend pages/Inbox.tsx agentActionText)."""
    if inv.status == "Processing":
        return "Reading invoice…"
    if inv.status == "Matched":
        if inv.approval == "auto":
            return "Auto-approved for release"
        if inv.approval:
            return f"Approved by {_first(inv.approved_by)}"
        return "Escalated to manager" if inv.escalated else "Recommend: approve for release"
    if inv.status == "Resolved":
        if inv.credit_note:
            return f"Credit note {inv.credit_note.no} recorded"
        return inv.resolution or "Resolved"
    if inv.status == "Rejected":
        return f"Duplicate of {inv.duplicate_of} rejected" if inv.duplicate_of else "Rejected"
    if inv.status == "On hold":
        if inv.held_by == "Agent":
            return f"Held: duplicate of {inv.duplicate_of}?"
        return f"Held by {_first(inv.held_by)}"
    if inv.awaiting_reply:
        return "Query sent · awaiting reply"
    if inv.manual_review:
        return "Manual review"
    if inv.escalated:
        return "Escalated to manager"
    return inv.cls.recommended_action if inv.cls else ""
