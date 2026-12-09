"""Replies and follow-ups on email threads.

Two ways a reply arrives:
- `receive_reply`: the in-app / demo path (a requester answers inside the app, or staff use "Simulate reply").
  Port of the browser's runReply + applyReply: the reply is attached AND its outcome is applied (post the GRN,
  record the credit note, re-run the agent), parity-tested against the TypeScript store.
- `ingest_inbound`: a real email from the mail provider. It is only attached and flagged for a human: the agent
  never decides an outcome from free text.
"""
from typing import Any

from .actions import AP_MAILBOX, ActionError, toast
from .agent import AGENT, add_feed, log_audit, notify, run_agent, uid
from .engine import PEOPLE
from .fmt import DAY, HOUR, fmt_date, fmt_money, fmt_num, fmt_unit, js_round, round2

Dict = dict[str, Any]


def find_thread(s: Dict, thread_id: str) -> Dict:
    t = next((x for x in s["threads"] if x["id"] == thread_id), None)
    if not t:
        raise ActionError(404, f"Thread {thread_id} not found")
    return t


def reply_for(s: Dict, inv: Dict, t: Dict, now: float) -> Dict:
    v = s["vendors"][inv["vendorId"]]
    cls = inv.get("cls") or {}
    ml = cls.get("matchLines") or []
    cur = inv["currency"]
    if t["counterpartType"] == "requester":
        p = PEOPLE.get(t["counterpartName"]) or {"name": t["counterpartName"], "department": ""}
        first = p["name"].split(" ")[0]
        if inv.get("exceptionType") == "Missing GRN":
            items = ", ".join(f"{fmt_num(l['qty'])} × {l['description']}" for l in inv["lines"])
            return {"body": f"Hi,\n\nYes, confirmed: everything arrived on {fmt_date(now - 2 * DAY)} in good condition ({items}). Please go ahead and post the receipt.\n\nThanks,\n{first}\n{p['department']}",
                    "summary": "Delivery confirmed in full"}
        return {"body": f"Hi,\n\nThe PO has now been approved: PO-{s['counters']['po']}. The work was completed on site and I've signed it off as received.\n\nThanks,\n{first}\n{p['department']}",
                "summary": f"PO-{s['counters']['po']} raised and service confirmed"}
    et = inv.get("exceptionType")
    price_only = et == "Qty mismatch" and any(not l["priceOk"] for l in ml) and not any(not l["qtyOk"] for l in ml)
    if et == "Price variance" or price_only:
        bad = [l for l in ml if not l["priceOk"]]
        amt = round2(sum(max(0, l["priceVarianceAmt"] or 0) for l in bad))
        line = bad[0] if bad else None
        cn = "CN-0912" if inv["id"] == "INV-2207" else f"CN-0{s['counters']['cn']}"
        what = f"the PO price of {fmt_unit(line['pricePO'] or 0, cur)} for {line['description']} applies" if len(bad) == 1 and line else "the PO prices apply"
        return {"body": f"Dear Accounts Payable,\n\nThank you for flagging this. You are right: {what}. We have issued credit note {cn} for {fmt_money(amt, cur)} to cover the difference; please find it attached.\n\nKind regards,\n{v['contact']}\n{v['name']}",
                "summary": f"Credit note {cn} for {fmt_money(amt, cur)}"}
    if et == "Qty mismatch":
        bad = [l for l in ml if not l["qtyOk"] or not l["priceOk"]]
        amt = round2(sum(max(0, l["qtyVariance"] or 0) * l["priceInv"] + (0 if l["priceOk"] else max(0, l["priceVarianceAmt"] or 0)) for l in bad))
        cn = f"CN-0{s['counters']['cn']}"
        l = bad[0] if bad else None
        return {"body": f"Dear Accounts Payable,\n\nApologies: we invoiced the full order but only {fmt_num((l or {}).get('qtyGRN') or 0)} × {(l or {}).get('description')} were shipped. The balance is on back-order and will be invoiced separately when delivered. We have issued a partial credit note {cn} for {fmt_money(amt, cur)}.\n\nKind regards,\n{v['contact']}\n{v['name']}",
                "summary": f"Partial credit note {cn} for {fmt_money(amt, cur)}"}
    return {"body": f"Dear Accounts Payable,\n\nThank you, we have noted this and updated our records.\n\nKind regards,\n{v['contact']}\n{v['name']}", "summary": "Acknowledged"}


def apply_reply(ctx: Dict, inv: Dict, t: Dict, now: float) -> None:
    s = ctx["s"]
    v = s["vendors"][inv["vendorId"]]
    inv["awaitingReply"] = False
    if t["counterpartType"] == "requester":
        who = t["counterpartName"]
        c = s["counters"]
        if inv.get("exceptionType") == "Missing GRN" and inv.get("poNo"):
            grn_no = f"GRN-{c['grn']}"
            c["grn"] += 1
            s["grns"][inv["poNo"]] = {"no": grn_no, "poNo": inv["poNo"], "receivedAt": now, "postedBy": f"Agent (confirmed by {who})",
                                      "lines": [{"description": l["description"], "qtyReceived": l["qty"]} for l in inv["lines"]]}
            log_audit(s, inv["id"], AGENT, f"{grn_no} posted", f"Delivery confirmed by {who} (Requester); goods receipt posted against {inv['poNo']}", now)
            add_feed(s, "resolve", f"Posted {grn_no} for {inv['id']} after {who} confirmed delivery", inv["id"], "Agent", now)
        else:
            po_no = f"PO-{c['po']}"
            c["po"] += 1
            s["pos"][po_no] = {"no": po_no, "vendorId": inv["vendorId"], "requester": who, "createdAt": now,
                               "lines": [{"description": l["description"], "qty": l["qty"], "unitPrice": l["unitPrice"]} for l in inv["lines"]]}
            grn_no = f"GRN-{c['grn']}"
            c["grn"] += 1
            s["grns"][po_no] = {"no": grn_no, "poNo": po_no, "receivedAt": now, "postedBy": f"Agent (service confirmed by {who})",
                                "lines": [{"description": l["description"], "qtyReceived": l["qty"]} for l in inv["lines"]]}
            inv["poNo"] = po_no
            log_audit(s, inv["id"], AGENT, f"{po_no} linked", f"PO raised by {who}; linked to {inv['id']}", now)
            log_audit(s, inv["id"], AGENT, f"{grn_no} posted", f"Service completion confirmed by {who}", now + 1)
            add_feed(s, "resolve", f"Linked {po_no} and posted {grn_no} for {inv['id']}", inv["id"], "Agent", now)
        inv["humanLocked"] = False
        run_agent(s, inv, now + 2)
        if inv["status"] == "Matched":
            label = "Matched · auto-approved" if inv.get("approval") == "auto" else "Matched · ready for approval"
        else:
            label = inv["status"]
        toast(ctx, "success", f"{inv['id']} re-matched: {label}", "3-way match re-run with the new documents")
        return
    # Supplier credit note
    bad = (inv.get("cls") or {}).get("matchLines") or []
    if inv.get("exceptionType") == "Qty mismatch":
        amt = round2(sum((0 if l["qtyOk"] else max(0, l["qtyVariance"] or 0) * l["priceInv"]) + (0 if l["priceOk"] else max(0, l["priceVarianceAmt"] or 0)) for l in bad))
    else:
        amt = round2(sum(0 if l["priceOk"] else max(0, l["priceVarianceAmt"] or 0) for l in bad))
    if inv["id"] == "INV-2207":
        cn = "CN-0912"
    else:
        cn = f"CN-0{s['counters']['cn']}"
        s["counters"]["cn"] += 1
    inv["creditNote"] = {"no": cn, "amount": amt, "recordedAt": now}
    log_audit(s, inv["id"], AGENT, "Credit note recorded", f"{cn} for {fmt_money(amt, inv['currency'])} from {v['name']}; net invoice now matches PO{' and GRN' if inv.get('exceptionType') == 'Qty mismatch' else ''}", now)
    inv.update(status="Resolved", resolution=f"Credit note {cn}", resolvedAt=now + 1)
    inv["milestones"]["resolved"] = now + 1
    log_audit(s, inv["id"], AGENT, "Resolved", f"Exception closed with credit note {cn}; ready for payment release by finance", now + 1)
    add_feed(s, "resolve", f"Resolved {inv['id']}: credit note {cn} ({fmt_money(amt, inv['currency'])}) recorded from {v['name']}", inv["id"], "Agent", now + 1)
    fx = 1 if inv["currency"] == "USD" else 1.08 if inv["currency"] == "EUR" else 1.27
    toast(ctx, "success", f"{inv['id']} resolved", f"Credit note {cn} recorded · savings +{fmt_money(amt * fx, 'USD')}")


def receive_reply(ctx: Dict, thread_id: str, note: str, mailbox: bool, now: float) -> None:
    """A reply arrives on a thread and its outcome is applied (in-app requester reply / demo supplier reply)."""
    s = ctx["s"]
    t = find_thread(s, thread_id)
    inv = s["invoices"][t["invoiceId"]]
    v = s["vendors"][inv["vendorId"]]
    r = reply_for(s, inv, t, now)
    typed = note.strip()
    if typed:
        r["body"] = f"{typed}\n\n{t['counterpartName'].split(' ')[0]}"
    is_req = t["counterpartType"] == "requester"
    from_email = (PEOPLE.get(t["counterpartName"]) or {}).get("email", t["counterpartEmail"]) if is_req else v["email"]
    t["messages"].append({"id": uid("msg"), "direction": "in", "fromName": t["counterpartName"], "fromEmail": from_email, "toName": "Accounts Payable",
                          "toEmail": AP_MAILBOX, "ts": now, "subject": f"RE: {t['subject']}", "body": r["body"], "kind": "reply"})
    t["status"], t["unread"] = "Replied", True
    inv["milestones"]["reply"] = now
    actor = {"name": t["counterpartName"], "role": "Requester"} if is_req else {"name": f"Supplier: {v['name']}", "role": "Supplier"}
    quoted = f" · \"{typed[:80]}\"" if typed else ""
    log_audit(s, inv["id"], actor, "Reply received", f"{r['summary']}{quoted}{' (sent from requester mailbox)' if mailbox else ''}", now)
    who = t["counterpartName"] if is_req else v["name"]
    add_feed(s, "reply", f"{who} replied on {inv['id']}: {r['summary']}", inv["id"], who, now)
    notify(s, "reply", f"Reply from {who} on {inv['id']}", r["summary"], f"/communications/{t['id']}", now)
    apply_reply(ctx, inv, t, now)


def send_follow_up(ctx: Dict, thread_id: str, now: float) -> None:
    s, actor = ctx["s"], ctx["actor"]
    t = find_thread(s, thread_id)
    inv = s["invoices"][t["invoiceId"]]
    first = t["counterpartName"].split(" ")[0]
    hours = js_round((now - t["lastOutboundAt"]) / HOUR)
    ago = f"{js_round(hours / 24)} days" if hours >= 48 else f"{hours} hours"
    t["messages"].append({"id": uid("msg"), "direction": "out", "fromName": "Accounts Payable · Northwind", "fromEmail": AP_MAILBOX, "toName": t["counterpartName"], "toEmail": t["counterpartEmail"],
                          "ts": now, "subject": f"Follow-up: {t['subject']}",
                          "body": f"Dear {first},\n\nFollowing up on our message from {ago} ago about invoice {inv['vendorRef']} ({inv['id']}). We are holding the invoice until this is resolved, which may affect your payment date.\n\nCould you please reply at your earliest convenience?\n\nKind regards,\nAccounts Payable\nNorthwind Manufacturing",
                          "draftedByAgent": True, "approvedBy": ctx["first"], "kind": "followup"})
    t["status"], t["lastOutboundAt"] = "Follow-up sent", now
    log_audit(s, inv["id"], actor, "Follow-up sent", f"Drafted by Agent: no reply after {hours}h (interval {s['settings']['followUpHours']}h)", now)
    add_feed(s, "email", f"{ctx['first']} sent follow-up to {t['counterpartName']} for {inv['id']}", inv["id"], actor["name"], now)
    toast(ctx, "success", f"Follow-up sent to {t['counterpartName']}", f"{inv['id']} · thread marked Follow-up sent")


def find_thread_for_inbound(s: Dict, *, thread_ref: str | None, in_reply_to: str | None, from_email: str, subject: str) -> Dict | None:
    """Link a real email to our thread: provider thread id, then In-Reply-To, then sender + subject."""
    for t in s["threads"]:
        for m in t["messages"]:
            d = m.get("delivery") or {}
            if (thread_ref and d.get("providerThreadId") == thread_ref) or (in_reply_to and d.get("providerMessageId") == in_reply_to):
                return t
    clean = subject.lower().removeprefix("re:").strip()
    for t in s["threads"]:
        if t["counterpartEmail"].lower() == from_email.lower() and t["status"] != "Closed" and clean in t["subject"].lower():
            return t
    return None


def ingest_inbound(s: Dict, t: Dict, from_name: str, from_email: str, body: str, subject: str, ts: float, provider_message_id: str, summary: str) -> Dict:
    """A real inbound email: attach it, tell the team, keep the human in charge (no outcome is applied)."""
    inv = s["invoices"][t["invoiceId"]]
    is_req = t["counterpartType"] == "requester"
    v = s["vendors"][inv["vendorId"]]
    t["messages"].append({"id": uid("msg"), "direction": "in", "fromName": from_name or t["counterpartName"], "fromEmail": from_email, "toName": "Accounts Payable", "toEmail": AP_MAILBOX,
                          "ts": ts, "subject": subject, "body": body, "kind": "reply", "delivery": {"status": "received", "providerMessageId": provider_message_id}, "summary": summary})
    t["status"], t["unread"] = "Replied", True
    inv["milestones"]["reply"] = ts
    inv["awaitingReply"] = False
    who = t["counterpartName"] if is_req else v["name"]
    actor = {"name": t["counterpartName"], "role": "Requester"} if is_req else {"name": f"Supplier: {v['name']}", "role": "Supplier"}
    log_audit(s, inv["id"], actor, "Reply received", f"{summary} (email; review and decide the next step)", ts)
    add_feed(s, "reply", f"{who} replied on {inv['id']}: {summary}", inv["id"], who, ts)
    notify(s, "reply", f"Reply from {who} on {inv['id']}", summary, f"/communications/{t['id']}", ts)
    return inv
