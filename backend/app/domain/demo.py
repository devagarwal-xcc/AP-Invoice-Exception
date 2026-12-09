"""The "process a new invoice" demo flow (a supplier invoice arrives and the agent works it), plus the small
read-state flags. Port of processNewInvoice / markThreadRead / markNotificationRead in the browser store."""
from typing import Any

from .actions import AP_MAILBOX, ActionError, toast
from .agent import AGENT, add_feed, log_audit, notify, run_agent
from .fmt import DAY, HOUR, fmt_money, round2

Dict = dict[str, Any]


def _net_days(terms: str) -> int:
    import re

    m = re.search(r"Net (\d+)", terms)
    return int(m[1]) if m else 30


def create_demo_invoice(ctx: Dict, now: float) -> str:
    """A new invoice (with its PO and goods receipt) from the next catalog template. Starts in Processing."""
    s = ctx["s"]
    templates = s["catalog"]["newInvoiceTemplates"]
    if not templates:
        raise ActionError(409, "There are no demo invoice templates")
    c = s["counters"]
    tpl = templates[c["newTpl"] % len(templates)]
    v = s["vendors"][tpl["v"]]
    meta = s["catalog"]["vendorMeta"][tpl["v"]]
    inv_id = f"INV-{c['invoice']}"
    c["invoice"] += 1
    po_no = f"PO-{c['po']}"
    c["po"] += 1
    requester = tpl.get("req") or meta["requester"]
    price = lambda l: l[3] if len(l) > 3 and l[3] is not None else l[2]
    recv = lambda l: l[4] if len(l) > 4 and l[4] is not None else l[1]
    s["pos"][po_no] = {"no": po_no, "vendorId": v["id"], "requester": requester, "createdAt": now - 12 * DAY,
                       "lines": [{"description": l[0], "qty": l[1], "unitPrice": price(l)} for l in tpl["lines"]]}
    s["grns"][po_no] = {"no": f"GRN-{5560 + c['newTpl']}", "poNo": po_no, "receivedAt": now - 20 * HOUR, "postedBy": "Warehouse (SAP MIGO)",
                        "lines": [{"description": l[0], "qtyReceived": recv(l)} for l in tpl["lines"]]}
    c["newTpl"] += 1
    lines = [{"id": f"{inv_id}-L{i + 1}", "description": l[0], "qty": l[1], "unitPrice": l[2]} for i, l in enumerate(tpl["lines"])]
    tax_rate = tpl["tax"] if tpl.get("tax") is not None else meta["tax"]
    subtotal = round2(sum(l["qty"] * l["unitPrice"] for l in lines))
    tax = round2(subtotal * tax_rate)
    total = round2(subtotal + tax)
    invoice_date = now - DAY
    s["invoices"][inv_id] = {
        "id": inv_id, "vendorId": v["id"], "vendorRef": f"{v['refPrefix']}{50000 + c['invoice']}", "currency": v["currency"], "invoiceDate": invoice_date,
        "receivedAt": now, "dueDate": invoice_date + _net_days(meta["terms"]) * DAY, "terms": meta["terms"], "poNo": po_no, "requester": requester,
        "lines": lines, "taxRate": tax_rate, "subtotal": subtotal, "tax": tax, "total": total, "extractionConfidence": 97, "status": "Processing",
        "approval": None, "exceptionType": None, "hadException": False, "escalated": False, "awaitingReply": False, "manualReview": False,
        "humanLocked": False, "draft": None, "cls": None, "milestones": {"received": now},
    }
    log_audit(s, inv_id, AGENT, "Invoice received", f"PDF received via {AP_MAILBOX} from {v['email']}", now)
    add_feed(s, "receive", f"Received {inv_id} from {v['name']} ({fmt_money(total, v['currency'])})", inv_id, "Agent", now)
    return inv_id


def process_invoice(ctx: Dict, inv_id: str, now: float) -> Dict:
    """Extraction + the agent's decision for an invoice that is in Processing."""
    s = ctx["s"]
    inv = s["invoices"].get(inv_id)
    if not inv:
        raise ActionError(404, f"Invoice {inv_id} not found")
    if inv["status"] != "Processing":
        raise ActionError(409, f"{inv_id} has already been processed")
    inv["milestones"]["extracted"] = now
    log_audit(s, inv_id, AGENT, f"Extracted {len(inv['lines'])} line items", f"OCR confidence {inv['extractionConfidence']}%; header fields, PO reference, totals and terms captured", now)
    run_agent(s, inv, now)
    cls = inv["cls"]
    vendor = s["vendors"][inv["vendorId"]]
    if inv["status"] == "Matched" and inv.get("approval") == "auto":
        out = {"result": f"Auto-approved: {cls['diagnosis']}", "tone": "success"}
        toast(ctx, "success", f"{inv_id} auto-approved", cls["diagnosis"])
        notify(s, "auto", f"Auto-approved {inv_id}", f"{vendor['name']} · {fmt_money(inv['total'], inv['currency'])} · {cls['diagnosis']}", f"/invoice/{inv_id}", now)
    elif inv["status"] == "Matched":
        out = {"result": f"Ready for one-click approval: {cls['diagnosis']}", "tone": "success"}
        toast(ctx, "info", f"{inv_id} matched: ready for approval", "Suggest only mode: approve it from the Exception Queue" if s["settings"]["autonomy"] == "suggest" else cls["diagnosis"])
    else:
        out = {"result": f"{inv['exceptionType']}: {cls['diagnosis']}", "tone": "warning"}
        toast(ctx, "warning", f"{inv_id}: {inv['exceptionType']}", cls["recommendedAction"])
    return out


def mark_thread_read(s: Dict, thread_id: str) -> None:
    t = next((x for x in s["threads"] if x["id"] == thread_id), None)
    if not t:
        raise ActionError(404, f"Thread {thread_id} not found")
    t["unread"] = False


def mark_notifications_read(s: Dict, ids: list[str] | None) -> None:
    for n in s["notifications"]:
        if ids is None or n["id"] in ids:
            n["read"] = True


def visible_to_requester(data: Dict, email: str) -> Dict:
    """What a requester may see: only the requests addressed to them and the invoices/suppliers those refer to."""
    threads = [t for t in data["threads"] if t["counterpartEmail"].lower() == email.lower()]
    ids = {t["invoiceId"] for t in threads}
    invoices = {k: v for k, v in data["invoices"].items() if k in ids}
    vendor_ids = {i["vendorId"] for i in invoices.values()}
    empty = {k: ([] if isinstance(v, list) else {}) for k, v in data.items()}
    return {**empty, "threads": threads, "invoices": invoices, "vendors": {k: v for k, v in data["vendors"].items() if k in vendor_ids},
            "audit": [a for a in data["audit"] if a["invoiceId"] in ids and a["role"] == "Requester"],
            "settings": data["settings"], "counters": data["counters"], "catalog": {"vendorMeta": {}, "newInvoiceTemplates": []},
            "history": data["history"], "yesterday": data["yesterday"], "documents": []}
