"""The agent applying its decisions to the workspace state: audit, feed, notifications, locking, re-classification.

Ported from frontend/src/store/ops.ts (and invoiceMath.ts, computeKpis in selectors.ts). Proven identical by
tests/test_seed_parity.py. The agent can propose, hold, escalate or auto-approve a low-risk invoice for payment
release. It never pays: finance releases payment.
"""

import itertools
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Literal

from app.engine.classify import AgentContext, classify
from app.engine.format import DAY, HOUR, fmt_money, fmt_pct
from app.engine.models import Invoice, LineItem, Vendor
from app.engine.numbers import js_str, round2
from app.engine.policy import credit_usd, discount_captured_usd
from app.engine.state import AppNotification, AppState, AuditEntry, FeedItem

ChangeKind = Literal["resolved", "new_exception", "updated", "none"]

AP_MAILBOX = "ap@northwind-mfg.com"
AP_SENDER = "Accounts Payable · Northwind"

# The three demo users (frontend/src/data/people.ts USERS). Replaced by real accounts with login (phase 7).
USERS: dict[str, dict[str, str]] = {
    "clerk": {"name": "Priya Sharma", "first": "Priya", "title": "AP Clerk", "email": "priya.sharma@northwind-mfg.com"},
    "manager": {
        "name": "Daniel Weber",
        "first": "Daniel",
        "title": "AP Manager",
        "email": "daniel.weber@northwind-mfg.com",
    },
    "requester": {
        "name": "Sophie Martin",
        "first": "Sophie",
        "title": "Requester (view only)",
        "email": "sophie.martin@northwind-mfg.com",
    },
}


def now_ms() -> int:
    return int(time.time() * 1000)


_seq = itertools.count(1)


def _base36(n: int) -> str:
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while True:
        n, r = divmod(n, 36)
        out = digits[r] + out
        if n == 0:
            return out


def uid(prefix: str) -> str:
    """Same shape as the frontend's uid(): prefix, a sequence number in base 36 and four random characters."""
    rand = "".join(secrets.choice("0123456789abcdefghijklmnopqrstuvwxyz") for _ in range(4))
    return f"{prefix}-{_base36(next(_seq))}{rand}"


# ---- actors --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Actor:
    name: str
    role: str  # AuditRole


AGENT = Actor("Agent", "Agent")


def user_actor(role: str) -> Actor:
    return Actor(USERS[role]["name"], {"clerk": "Clerk", "manager": "Manager"}.get(role, "Requester"))


def supplier_actor(v: Vendor) -> Actor:
    return Actor(f"Supplier: {v.name}", "Supplier")


def requester_actor(name: str) -> Actor:
    return Actor(name, "Requester")


# ---- writers ---------------------------------------------------------------------------------------------


def log_audit(
    s: AppState,
    invoice_id: str,
    actor: Actor,
    action: str,
    reason: str,
    ts: float | None = None,
    outcome: str | None = None,
) -> None:
    s.audit.append(
        AuditEntry(
            id=uid("au"),
            invoice_id=invoice_id,
            actor=actor.name,
            role=actor.role,
            timestamp=now_ms() if ts is None else ts,
            action=action,
            reason=reason,
            outcome=outcome,
        )
    )


def add_feed(
    s: AppState, kind: str, text: str, invoice_id: str | None = None, actor: str = "Agent", ts: float | None = None
) -> None:
    s.feed.insert(
        0,
        FeedItem(
            id=uid("fd"), ts=now_ms() if ts is None else ts, kind=kind, text=text, invoice_id=invoice_id, actor=actor
        ),
    )
    del s.feed[80:]


def notify(s: AppState, kind: str, title: str, body: str, link: str, ts: float | None = None) -> None:
    s.notifications.insert(
        0,
        AppNotification(
            id=uid("nt"), ts=now_ms() if ts is None else ts, kind=kind, title=title, body=body, link=link, read=False
        ),
    )


# ---- invoice maths ---------------------------------------------------------------------------------------


def net_days(terms: str) -> int:
    m = re.search(r"Net (\d+)", terms)
    return int(m.group(1)) if m else 30


def build_lines(invoice_id: str, spec_lines: list[list]) -> list[LineItem]:
    return [
        LineItem(id=f"{invoice_id}-L{i + 1}", description=ln[0], qty=ln[1], unit_price=ln[2])
        for i, ln in enumerate(spec_lines)
    ]


def totals(lines: list[LineItem], tax_rate: float) -> dict[str, float]:
    acc = 0.0
    for line in lines:
        acc += line.qty * line.unit_price
    subtotal = round2(acc)
    tax = round2(subtotal * tax_rate)
    return {"subtotal": subtotal, "tax": tax, "total": round2(subtotal + tax)}


# ---- the agent -------------------------------------------------------------------------------------------


def context_for(s: AppState, inv: Invoice) -> AgentContext:
    po = s.pos.get(inv.po_no) if inv.po_no else None
    grn = s.grns.get(po.no) if po else None
    return AgentContext(po=po, grn=grn, vendor=s.vendors[inv.vendor_id], all_invoices=list(s.invoices.values()))


def is_locked(inv: Invoice, now: float) -> bool:
    """No automatic re-classification once closed, processing, or touched by a human."""
    if inv.status in ("Processing", "Resolved", "Rejected"):
        return True
    if inv.human_locked:
        return True
    if inv.approval and inv.approval != "auto":
        return True
    # Auto-approvals older than 24h are treated as released by finance.
    return bool(inv.approval == "auto" and inv.approved_at and now - inv.approved_at > 24 * HOUR)


@dataclass(frozen=True)
class _Snap:
    status: str
    exception_type: str | None
    escalated: bool
    approval: str | None


def _snap(inv: Invoice) -> _Snap:
    return _Snap(inv.status, inv.exception_type, inv.escalated, inv.approval)


def run_agent(s: AppState, inv: Invoice, ts: float, reason: str | None = None, quiet: bool = False) -> ChangeKind:
    """Run the agent on one invoice and apply its decision (propose / hold / escalate / auto-approve)."""
    before = _snap(inv)
    cls = classify(inv, context_for(s, inv), s.settings)
    vendor = s.vendors[inv.vendor_id]
    inv.cls = cls
    if inv.milestones.get("extracted") is None:
        inv.milestones["extracted"] = ts
    if inv.milestones.get("matched") is None:
        inv.milestones["matched"] = ts

    if cls.status == "Duplicate":
        inv.status = "On hold"
        inv.exception_type = "Duplicate"
        inv.had_exception = True
        inv.hold_reason = f"Likely duplicate of {cls.duplicate_of}"
        inv.held_by = "Agent"
        inv.duplicate_of = cls.duplicate_of
        inv.escalated = False
        inv.escalated_by = None
        inv.approval = None
        inv.approved_at = None
        inv.milestones.pop("resolved", None)
        if inv.milestones.get("exception") is None:
            inv.milestones["exception"] = ts
        if not (inv.draft and inv.draft.edited) or inv.draft.template != "duplicate":
            inv.draft = cls.draft_email
    elif cls.status == "Exception":
        inv.status = "Exception"
        inv.exception_type = cls.exception_type
        inv.had_exception = True
        inv.hold_reason = None
        inv.held_by = None
        inv.duplicate_of = None
        inv.approval = None
        inv.approved_at = None
        inv.milestones.pop("resolved", None)
        if inv.milestones.get("exception") is None:
            inv.milestones["exception"] = ts
        inv.escalated = cls.requires_manager
        inv.escalated_by = "Agent" if cls.requires_manager else None
        drafted_template = cls.draft_email.template if cls.draft_email else None
        if not (inv.draft and inv.draft.edited) or inv.draft.template != drafted_template:
            inv.draft = cls.draft_email
    else:
        inv.hold_reason = None
        inv.held_by = None
        inv.duplicate_of = None
        inv.exception_type = None
        inv.draft = None
        if inv.status == "Matched" and inv.approval:
            pass  # already approved: keep
        elif s.settings.autonomy == "auto" and cls.is_low_risk:
            inv.status = "Matched"
            inv.approval = "auto"
            inv.approved_at = ts
            inv.approved_by = "Agent"
            inv.escalated = False
            inv.escalated_by = None
            inv.milestones["resolved"] = ts
        else:
            inv.status = "Matched"
            inv.approval = None
            inv.escalated = cls.requires_manager
            inv.escalated_by = "Agent" if cls.requires_manager else None

    after = _snap(inv)
    prefix = "Re-classified: " if reason else ""
    why = f"{reason} · {cls.diagnosis}" if reason else cls.diagnosis
    usd = fmt_money(cls.amount_usd, "USD")
    thr = fmt_money(s.settings.manager_threshold, "USD", no_cents=True)
    templates = s.settings.templates

    if after.status == "On hold":
        if before.status != "On hold":
            log_audit(s, inv.id, AGENT, f"{prefix}Placed on hold (likely duplicate)", why, ts)
            if inv.draft:
                log_audit(
                    s, inv.id, AGENT, "Draft created", f"{templates['duplicate'].name} → {inv.draft.to_name}", ts + 1
                )
            if not quiet:
                add_feed(
                    s,
                    "duplicate",
                    f"Held {inv.id}: likely duplicate of {cls.duplicate_of} ({vendor.name})",
                    inv.id,
                    "Agent",
                    ts,
                )
    elif after.status == "Exception":
        if before.status != "Exception" or before.exception_type != after.exception_type:
            log_audit(s, inv.id, AGENT, f"{prefix}Exception raised: {cls.exception_type}", why, ts)
            if inv.draft and not inv.draft.edited:
                log_audit(
                    s,
                    inv.id,
                    AGENT,
                    "Draft created",
                    f"{templates[inv.draft.template].name} → {inv.draft.to_name}",
                    ts + 1,
                )
            if not quiet and not after.escalated:
                if cls.exception_type == "Price variance":
                    what = f"price query to {vendor.name}"
                elif cls.exception_type == "Qty mismatch":
                    what = f"quantity query to {vendor.name}"
                elif cls.exception_type == "Missing GRN":
                    what = f"delivery confirmation request to {inv.requester}"
                else:
                    what = f"PO request to {inv.requester}"
                add_feed(s, "draft", f"Drafted {what} for {inv.id}", inv.id, "Agent", ts)
    elif after.status == "Matched":
        if after.approval == "auto" and before.approval != "auto":
            log_audit(
                s,
                inv.id,
                AGENT,
                f"{prefix}Auto-approved for payment release",
                f"{why}; autonomy: Auto-act on low-risk (agent never pays: finance releases payment)",
                ts,
            )
            if not quiet:
                within = next((ml for ml in cls.match_lines if ml.within_tolerance), None)
                tol = js_str(s.settings.price_tol_pct)
                limit = fmt_money(s.settings.auto_approve_under, "USD", no_cents=True)
                if within:
                    detail = f"{fmt_pct(within.price_variance_pct or 0)}, within {tol}% tolerance"
                elif cls.diagnosis.startswith("Minor"):
                    detail = f"variance accepted under {limit} limit"
                else:
                    detail = "exact 3-way match"
                add_feed(s, "auto", f"Auto-approved {inv.id} ({detail})", inv.id, "Agent", ts)
        elif after.approval is None and (before.status != "Matched" or before.approval is not None):
            if s.settings.autonomy == "suggest":
                note = "; Suggest only mode: waiting for a human click"
            elif cls.is_low_risk:
                note = ""
            else:
                note = "; not low-risk, needs a human"
            log_audit(s, inv.id, AGENT, f"{prefix}Matched: ready for approval", f"{why}{note}", ts)
            if not quiet and not after.escalated:
                add_feed(s, "process", f"{inv.id} matched: one-click approval ready", inv.id, "Agent", ts)

    if after.escalated and not before.escalated:
        log_audit(
            s, inv.id, AGENT, "Escalated to manager", f"Amount {usd} is above the {thr} manager threshold", ts + 2
        )
        if not quiet:
            amount = fmt_money(inv.total, inv.currency)
            add_feed(s, "escalate", f"Escalated {inv.id} to manager ({amount})", inv.id, "Agent", ts + 2)
            notify(
                s,
                "escalation",
                f"{inv.id} escalated for approval",
                f"{vendor.name} · {amount} is above the {thr} threshold",
                f"/invoice/{inv.id}",
                ts + 2,
            )
    elif not after.escalated and before.escalated and before.status != "Processing":
        log_audit(s, inv.id, AGENT, f"{prefix}Escalation withdrawn", why, ts + 2)

    was_open_exception = before.status in ("Exception", "On hold")
    is_exception = after.status in ("Exception", "On hold")
    if before.status == "Processing":
        return "none"
    if was_open_exception and not is_exception:
        return "resolved"
    if not was_open_exception and is_exception:
        return "new_exception"
    if before != after:
        return "updated"
    return "none"


@dataclass
class ReclassifyResult:
    evaluated: int = 0
    resolved: int = 0
    new_exceptions: int = 0
    updated: int = 0
    changed_ids: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        return {
            "evaluated": self.evaluated,
            "resolved": self.resolved,
            "newExceptions": self.new_exceptions,
            "updated": self.updated,
            "changedIds": self.changed_ids,
        }


def reclassify_all(s: AppState, by_name: str, now: float) -> ReclassifyResult:
    """Re-run the agent on every unlocked invoice after a rule change (oldest first)."""
    res = ReclassifyResult()
    for inv in sorted(s.invoices.values(), key=lambda i: i.received_at):
        if is_locked(inv, now):
            continue
        res.evaluated += 1
        k = run_agent(s, inv, now, reason=f"Rules changed by {by_name}", quiet=True)
        if k == "resolved":
            res.resolved += 1
        elif k == "new_exception":
            res.new_exceptions += 1
        elif k == "updated":
            res.updated += 1
        if k != "none":
            res.changed_ids.append(inv.id)
    return res


# ---- dashboard numbers -------------------------------------------------------------------------------------


def closure_time(inv: Invoice) -> float | None:
    if inv.status in ("Resolved", "Rejected"):
        return inv.resolved_at
    if inv.status == "Matched" and inv.approval:
        return inv.approved_at
    return None


def compute_kpis(s: AppState, now: float) -> dict[str, float]:
    """The dashboard KPI numbers (frontend selectors.ts computeKpis)."""
    all_inv = list(s.invoices.values())
    today = sum(1 for i in all_inv if i.received_at >= now - DAY)
    yesterday = sum(1 for i in all_inv if now - 2 * DAY <= i.received_at < now - DAY)
    done = [i for i in all_inv if i.status != "Processing"]
    auto_matched_pct = sum(1 for i in done if not i.had_exception) / max(1, len(done)) * 100
    open_exceptions = sum(1 for i in all_inv if i.status in ("Exception", "On hold"))

    total_days = s.history.resolved_base.total_days
    n = s.history.resolved_base.n
    for i in all_inv:
        closed = i.status in ("Resolved", "Rejected") or (i.status == "Matched" and i.approval)
        if not (i.had_exception and closed):
            continue
        t = closure_time(i)
        if t:
            total_days += (t - i.received_at) / DAY
            n += 1
    avg_days = total_days / max(1, n)

    discounts = discounts_today = credits = credits_today = 0.0
    for i in all_inv:
        d = discount_captured_usd(i)
        discounts += d
        t = i.approved_at if i.approved_at is not None else i.resolved_at
        if d and t and t >= now - DAY:
            discounts_today += d
        c = credit_usd(i)
        credits += c
        if c and i.credit_note and i.credit_note.recorded_at >= now - DAY:
            credits_today += c
    duplicates = sum(1 for i in all_inv if i.status == "Rejected" and i.duplicate_of)

    return {
        "invoicesToday": today,
        "invoicesYesterday": yesterday,
        "autoMatchedPct": auto_matched_pct,
        "openExceptions": open_exceptions,
        "avgDays": avg_days,
        "savings": discounts + credits,
        "discounts": discounts,
        "credits": credits,
        "savingsToday": discounts_today + credits_today,
        "duplicates": duplicates,
    }
