"""Invoice assistant: deterministic, read-only lookups over stored invoices, threads and the audit trail.
Every answer is read from records, so it can never invent a status. (An LLM may later rephrase these facts
but must not decide them.) Port of frontend/src/agent/chat.ts, parity-tested."""
import re
from typing import Any

from .engine import is_open
from .fmt import DAY, HOUR, fmt_money, js_round

Dict = dict[str, Any]


def clip(s: str, n: int = 220) -> str:
    t = re.sub(r"\s+", " ", s).strip()
    return t[: n - 1] + "…" if len(t) > n else t


def fmt_relative(ts: float, now: float) -> str:
    diff = now - ts
    if diff < 45_000:
        return "just now"
    if diff < HOUR:
        return f"{js_round(diff / 60000)}m ago"
    if diff < DAY:
        return f"{js_round(diff / HOUR)}h ago"
    return f"{js_round(diff / DAY)}d ago"


def find_invoice(q: str, invoices: Dict) -> Dict | None:
    allv = list(invoices.values())
    m = re.search(r"\bINV[-\s_]?(\d{3,})\b", q, re.I)
    if m:
        return invoices.get(f"INV-{m[1]}")
    m = re.search(r"\bPO[-\s_]?(\d{3,})\b", q, re.I)
    if m:
        return next((i for i in allv if i.get("poNo") == f"PO-{m[1]}"), None)
    m = re.search(r"\b(\d{4,})\b", q)
    if m:
        hit = invoices.get(f"INV-{m[1]}") or next((i for i in allv if m[1] in i["vendorRef"].lower()), None)
        if hit:
            return hit
    low = q.lower()
    return next((i for i in allv if i.get("vendorRef") and i["vendorRef"].lower() in low), None)


def _fact(label: str, value: str, tone: str | None = None) -> Dict:
    return {"label": label, "value": value, **({"tone": tone} if tone else {})}


def _status_line(inv: Dict) -> Dict:
    st, ap = inv["status"], inv.get("approval")
    if st == "Matched":
        if ap:
            who = "automatically" if ap == "auto" else f"by {inv.get('approvedBy') or ap}"
            return _fact("Status", f"Matched · approved ({who})", "ok")
        return _fact("Status", "Matched · ready for approval", "ok")
    if st == "Resolved":
        return _fact("Status", "Resolved", "ok")
    if st == "Rejected":
        return _fact("Status", "Rejected", "bad")
    if st == "On hold":
        return _fact("Status", f"On hold{' · ' + inv['holdReason'] if inv.get('holdReason') else ''}", "warn")
    if st == "Exception":
        return _fact("Status", f"Exception · {inv.get('exceptionType') or 'needs review'}{' · escalated to manager' if inv.get('escalated') else ''}", "warn")
    return _fact("Status", "Processing")


def _updates(inv: Dict, threads: list[Dict], audit: list[Dict]) -> list[Dict]:
    out: list[Dict] = []
    for t in (x for x in threads if x["invoiceId"] == inv["id"]):
        for m in t["messages"]:
            if m["direction"] == "in":
                out.append({"who": m["fromName"], "kind": "Buyer" if t["counterpartType"] == "requester" else "Supplier", "when": m["ts"], "text": clip(m["body"])})
            elif t["counterpartType"] == "requester":
                out.append({"who": "AP → " + m["toName"], "kind": "AP", "when": m["ts"], "text": f"Asked: {clip(m['subject'], 120)}"})
    for a in (x for x in audit if x["invoiceId"] == inv["id"] and x["role"] == "Requester"):
        out.append({"who": a["actor"], "kind": "Buyer", "when": a["timestamp"], "text": clip(f"{a['action']}{' — ' + a['reason'] if a['reason'] else ''}")})
    return sorted(out, key=lambda u: u["when"], reverse=True)


def answer_question(q: str, s: Dict, now: float) -> Dict:
    text = q.strip()
    inv = find_invoice(text, s["invoices"])
    if inv:
        vendor = s["vendors"].get(inv["vendorId"], {}).get("name", inv["vendorId"])
        updates = _updates(inv, s["threads"], s["audit"])
        buyer = [u for u in updates if u["kind"] == "Buyer"]
        wants_buyer = bool(re.search(r"buyer|requester|reply|replied|update|response|said|confirm", text, re.I))
        cls = inv.get("cls") or {}
        facts = [_status_line(inv), _fact("Supplier", f"{vendor} · {inv['vendorRef']}"), _fact("Amount", fmt_money(inv["total"], inv["currency"])),
                 _fact("PO", inv["poNo"] or "None found", None if inv.get("poNo") else "bad")]
        if cls.get("diagnosis") and inv["status"] != "Matched":
            facts.append(_fact("Agent diagnosis", clip(cls["diagnosis"], 260)))
        if cls.get("recommendedAction") and is_open(inv):
            facts.append(_fact("Next step", cls["recommendedAction"]))
        if inv.get("awaitingReply"):
            facts.append(_fact("Waiting on", "A reply to the email AP sent", "warn"))
        if inv.get("resolution"):
            facts.append(_fact("Resolution", inv["resolution"], "ok"))
        if buyer:
            heading = f"{inv['id']}: the buyer has updated this invoice {fmt_relative(buyer[0]['when'], now)}."
        elif wants_buyer:
            heading = f"{inv['id']}: no buyer update has been recorded yet."
        else:
            heading = f"Here is where {inv['id']} stands."
        out = {"text": heading, "invoiceId": inv["id"], "facts": facts, "updates": updates[:4], "suggestions": [f"Open {inv['id']}"]}
        if updates:
            out["updatesTitle"] = "Latest updates from the Invoice Inbox"
        return out

    if re.search(r"\b(INV|PO)[-\s_]?\d+|\b\d{4,}\b", text, re.I):
        return {"text": "I could not find that invoice in the Invoice Inbox. Check the number (for example INV-2207) or try a PO number.", "suggestions": ["Which invoices are open?"]}

    allv = list(s["invoices"].values())
    vname = lambda i: s["vendors"].get(i["vendorId"], {}).get("name", "")
    if re.search(r"open|exception|pending|need|attention|queue", text, re.I):
        opened = sorted((i for i in allv if is_open(i)), key=lambda i: i["receivedAt"], reverse=True)
        head = (f"{len(opened)} invoice{' is' if len(opened) == 1 else 's are'} open. Ask about any of them by number:" if opened else "No invoices are open right now.")
        return {"text": head, "facts": [_fact(i["id"], f"{vname(i)} · {i.get('exceptionType') or i['status']}", "warn") for i in opened[:6]]}
    if re.search(r"awaiting|waiting|reply|replied", text, re.I):
        w = [i for i in allv if i.get("awaitingReply")]
        head = f"{len(w)} invoice{' is' if len(w) == 1 else 's are'} waiting for a reply." if w else "Nothing is waiting for a reply."
        return {"text": head, "facts": [_fact(i["id"], vname(i)) for i in w[:6]]}
    return {"text": "Give me an invoice number (like INV-2207) or a PO number and I will tell you its status and any updates from the buyer.",
            "suggestions": ["Which invoices are open?", "Which invoices are awaiting a reply?"]}
