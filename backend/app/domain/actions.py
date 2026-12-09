"""Human decisions on invoices, applied on the server under the signed-in user's real role.
Port of the mutators in frontend/src/store/store.ts (parity-tested against it). Each function mutates the
workspace dict and appends UI toasts to `ctx["toasts"]`; the caller persists the workspace."""
from typing import Any

from .agent import AGENT, add_feed, log_audit, notify, reclassify_all, run_agent, uid
from .engine import primary_action
from .fmt import fmt_money

Dict = dict[str, Any]
AP_MAILBOX = "ap@northwind-mfg.com"
RULES_LOG_ID = "RULES"
ROLE_LABEL = {"clerk": "Clerk", "manager": "Manager", "requester": "Requester"}


class ActionError(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message


def make_ctx(s: Dict, user_name: str, role: str, manager_name: str = "Daniel Weber") -> Dict:
    """`manager_name` is who escalations go to (the router resolves it from the real accounts and settings)."""
    return {"s": s, "role": role, "actor": {"name": user_name, "role": ROLE_LABEL[role]}, "first": user_name.split(" ")[0], "manager": manager_name, "toasts": []}


def toast(ctx: Dict, tone: str, title: str, message: str | None = None) -> None:
    t = {"tone": tone, "title": title}
    if message is not None:
        t["message"] = message
    ctx["toasts"].append(t)


_WHAT = {"price": "price query", "qty": "quantity query", "grn": "delivery confirmation request", "po": "PO request", "duplicate": "duplicate notice"}


def _message(d: Dict, ctx: Dict, now: float, kind: str) -> Dict:
    m = {"id": uid("msg"), "direction": "out", "fromName": "Accounts Payable · Northwind", "fromEmail": AP_MAILBOX, "toName": d["toName"], "toEmail": d["to"],
         "cc": d["cc"], "ts": now, "subject": d["subject"], "body": d["body"], "draftedByAgent": True, "approvedBy": ctx["first"], "kind": kind}
    return m


def send_draft(ctx: Dict, inv: Dict, now: float, accepted: bool, quiet: bool = False) -> bool:
    s, d, actor = ctx["s"], inv.get("draft"), ctx["actor"]
    if not d:
        return False
    v = s["vendors"][inv["vendorId"]]
    msg = _message(d, ctx, now, "query")
    t = next((x for x in s["threads"] if x["invoiceId"] == inv["id"] and x["counterpartEmail"] == d["to"] and x["status"] != "Closed"), None)
    if not t:
        s["threads"].append({"id": uid("th"), "invoiceId": inv["id"], "counterpartName": d["toName"], "counterpartEmail": d["to"], "counterpartType": d["recipientType"],
                             "subject": d["subject"], "status": "Awaiting reply", "messages": [msg], "unread": False, "lastOutboundAt": now})
    else:
        t["messages"].append(msg)
        t["status"], t["lastOutboundAt"] = "Awaiting reply", now
    inv.update(awaitingReply=True, humanLocked=True, manualReview=False)
    inv["milestones"]["email"] = now
    if accepted:
        log_audit(s, inv["id"], actor, "Recommendation approved", (inv.get("cls") or {}).get("recommendedAction") or "Send drafted email", now - 1, "accepted")
    edited = f" (edited by {d.get('editedBy')})" if d.get("edited") else ""
    log_audit(s, inv["id"], actor, f"Email sent to {d['toName']}", f"{d['subject']}{edited}", now)
    to = v["name"] if d["recipientType"] == "supplier" else d["toName"]
    add_feed(s, "email", f"{ctx['first']} sent {_WHAT[d['template']]} to {to} for {inv['id']}", inv["id"], actor["name"], now)
    if not quiet:
        toast(ctx, "success", f"Email sent to {d['toName']}", f"{inv['id']} is now awaiting reply · see Communications")
    return True


def approve_release(ctx: Dict, inv: Dict, now: float, quiet: bool = False) -> None:
    s, actor = ctx["s"], ctx["actor"]
    inv.update(status="Matched", approval="manager" if ctx["role"] == "manager" else "clerk", approvedAt=now, approvedBy=actor["name"], humanLocked=True)
    inv["milestones"]["resolved"] = now
    log_audit(s, inv["id"], actor, "Approved for payment release", f"{(inv.get('cls') or {}).get('diagnosis') or ''}; agent recommendation accepted. Finance releases payment outside this tool", now, "accepted")
    add_feed(s, "approve", f"{ctx['first']} approved {inv['id']} for payment release", inv["id"], actor["name"], now)
    if not quiet:
        toast(ctx, "success", f"{inv['id']} approved for payment release", "Finance releases the payment outside this tool")


def manager_approve(ctx: Dict, inv: Dict, now: float, quiet: bool = False) -> None:
    s, actor = ctx["s"], ctx["actor"]
    v = s["vendors"][inv["vendorId"]]
    inv.update(approval="manager", approvedAt=now, approvedBy=actor["name"], humanLocked=True, awaitingReply=False, manualReview=False)
    if inv["status"] != "Matched":
        inv.update(status="Resolved", resolution="Approved by manager", resolvedAt=now)
    inv["milestones"]["resolved"] = now
    amt = fmt_money(inv["total"], inv["currency"])
    log_audit(s, inv["id"], actor, "Approved by manager: approved for payment release", f"{(inv.get('cls') or {}).get('diagnosis') or ''}. Accepted by AP Manager ({amt})", now, "accepted")
    add_feed(s, "approve", f"{ctx['first']} approved {inv['id']} ({amt}, {v['name']}) as manager", inv["id"], actor["name"], now)
    notify(s, "approval", f"{inv['id']} approved by {actor['name']}", f"{v['name']} · {amt} approved for payment release", f"/invoice/{inv['id']}", now)
    if not quiet:
        toast(ctx, "success", f"{inv['id']} approved by manager", "Approved for payment release · The AP team has been notified")


def confirm_duplicate(ctx: Dict, inv: Dict, now: float, quiet: bool = False) -> None:
    s, actor = ctx["s"], ctx["actor"]
    v = s["vendors"][inv["vendorId"]]
    orig = inv.get("duplicateOf") or (inv.get("cls") or {}).get("duplicateOf")
    inv.update(status="Rejected", duplicateOf=orig, resolution=f"Duplicate of {orig}", resolvedAt=now, humanLocked=True, manualReview=False)
    inv["milestones"]["resolved"] = now
    amt = fmt_money(inv["total"], inv["currency"])
    log_audit(s, inv["id"], actor, "Duplicate confirmed", f"Rejected as duplicate of {orig}; {amt} double payment prevented", now, "accepted")
    d = inv.get("draft")
    if d:
        s["threads"].append({"id": uid("th"), "invoiceId": inv["id"], "counterpartName": d["toName"], "counterpartEmail": d["to"], "counterpartType": "supplier",
                             "subject": d["subject"], "status": "Closed", "unread": False, "lastOutboundAt": now, "messages": [_message(d, ctx, now, "notice")]})
        inv["milestones"]["email"] = now
        log_audit(s, inv["id"], actor, f"Duplicate notice sent to {d['toName']}", d["subject"], now + 1)
    add_feed(s, "duplicate", f"{ctx['first']} confirmed {inv['id']} as duplicate of {orig}: {amt} double payment prevented ({v['name']})", inv["id"], actor["name"], now)
    if not quiet:
        toast(ctx, "success", f"{inv['id']} rejected as duplicate", f"Duplicate of {orig} · supplier notified · Duplicates prevented +1")


def escalate(ctx: Dict, inv: Dict, note: str, now: float, accepted: bool, quiet: bool = False) -> None:
    s, actor = ctx["s"], ctx["actor"]
    v = s["vendors"][inv["vendorId"]]
    was = inv.get("escalated")
    inv.update(escalated=True, escalatedBy=actor["name"], humanLocked=True, manualReview=False)
    if note:
        inv["escalationNote"] = note
    else:
        inv.pop("escalationNote", None)
    amt = fmt_money(inv["total"], inv["currency"])
    log_audit(s, inv["id"], actor, "Escalation note added" if was else "Escalated to manager", f"Note: {note}" if note else f"Assigned to {ctx['manager']} (AP Manager)", now, "accepted" if accepted else None)
    add_feed(s, "escalate", f"{ctx['first']} escalated {inv['id']} to {ctx['manager']} ({amt})", inv["id"], actor["name"], now)
    notify(s, "escalation", f"{inv['id']} escalated by {actor['name']}", f"{v['name']} · {amt}{f' · \"{note}\"' if note else ''}", f"/invoice/{inv['id']}", now)
    if not quiet:
        toast(ctx, "info", f"{inv['id']} escalated to {ctx['manager']}", "Assigned to the AP Manager for approval")


def approve(ctx: Dict, inv: Dict, now: float, quiet: bool = False) -> str | None:
    pa = primary_action(inv, ctx["role"])
    if pa["disabled"]:
        return None
    k = pa["kind"]
    if k == "send_email":
        return "email" if send_draft(ctx, inv, now, True, quiet) else None
    if k == "approve_release":
        approve_release(ctx, inv, now, quiet)
        return "release"
    if k == "confirm_duplicate":
        confirm_duplicate(ctx, inv, now, quiet)
        return "duplicate"
    if k == "escalate":
        escalate(ctx, inv, "", now, True, quiet)
        return "escalate"
    if k == "manager_approve":
        manager_approve(ctx, inv, now, quiet)
        return "manager"
    return None


def bulk_approve(ctx: Dict, ids: list[str], now: float) -> Dict:
    counts: dict[str, int] = {}
    n = 0
    for k, i in enumerate(ids):
        inv = ctx["s"]["invoices"].get(i)
        if not inv:
            continue
        r = approve(ctx, inv, now + k, True)
        if r:
            counts[r] = counts.get(r, 0) + 1
            n += 1
    parts = [p for p in (
        f"{counts['email']} email{'s' if counts['email'] > 1 else ''} sent" if counts.get("email") else "",
        f"{counts['release']} approved for release" if counts.get("release") else "",
        f"{counts['duplicate']} duplicate{'s' if counts['duplicate'] > 1 else ''} confirmed" if counts.get("duplicate") else "",
        f"{counts['escalate']} escalated" if counts.get("escalate") else "",
        f"{counts['manager']} manager-approved" if counts.get("manager") else "",
    ) if p]
    toast(ctx, "success" if n else "warning", f"Approved {n} item{'s' if n > 1 else ''}" if n else "Nothing approved", " · ".join(parts) or "Selected items need a different role or action")
    return {"applied": n, "counts": counts}


def send_draft_command(ctx: Dict, inv: Dict, now: float) -> None:
    accepted = (inv.get("cls") or {}).get("actionKind") == "send_email" and not inv.get("manualReview")
    if ctx["role"] == "clerk" and (inv.get("escalated") or (inv.get("cls") or {}).get("requiresManager")):
        raise ActionError(403, "Requires manager approval: items above the manager threshold need the AP Manager")
    if not send_draft(ctx, inv, now, accepted):
        raise ActionError(409, "This invoice has no draft email to send")


def hold(ctx: Dict, inv: Dict, reason: str, now: float) -> None:
    s, actor = ctx["s"], ctx["actor"]
    inv.update(status="On hold", holdReason=reason, heldBy=actor["name"], humanLocked=True, manualReview=False)
    log_audit(s, inv["id"], actor, "Put on hold", reason, now)
    add_feed(s, "hold", f"{ctx['first']} put {inv['id']} on hold: {reason}", inv["id"], actor["name"], now)
    toast(ctx, "warning", f"{inv['id']} put on hold", reason)


def release_hold(ctx: Dict, inv: Dict, now: float) -> None:
    s, actor = ctx["s"], ctx["actor"]
    log_audit(s, inv["id"], actor, "Hold released", "Returned to the agent for re-evaluation", now)
    inv.update(humanLocked=False, manualReview=False, status="Exception")
    inv.pop("heldBy", None)
    inv.pop("holdReason", None)
    run_agent(s, inv, now + 1)
    add_feed(s, "process", f"{ctx['first']} released hold on {inv['id']}; agent re-evaluated it", inv["id"], actor["name"], now + 2)
    toast(ctx, "info", f"Hold released on {inv['id']}", (inv.get("cls") or {}).get("diagnosis"))


def reject(ctx: Dict, inv: Dict, reason: str, now: float) -> None:
    s, actor = ctx["s"], ctx["actor"]
    inv.update(manualReview=True, humanLocked=True)
    log_audit(s, inv["id"], actor, "Agent recommendation rejected", f"{reason} (was: {(inv.get('cls') or {}).get('recommendedAction')})", now, "rejected")
    add_feed(s, "reject", f"{ctx['first']} rejected the agent's recommendation on {inv['id']}: moved to manual review", inv["id"], actor["name"], now)
    toast(ctx, "warning", f"Recommendation rejected · {inv['id']}", "Moved to manual review")


_ALT = {"approve": "approve as is", "reject": "reject invoice", "resolve": "mark as resolved"}


def override(ctx: Dict, inv: Dict, alt: str, reason: str, now: float) -> None:
    s, actor = ctx["s"], ctx["actor"]
    inv.update(awaitingReply=False, manualReview=False, humanLocked=True, resolvedAt=now)
    inv["milestones"]["resolved"] = now
    if alt == "approve":
        inv.update(status="Resolved", resolution="Overridden: approved as is", approval="manager" if ctx["role"] == "manager" else "clerk", approvedAt=now, approvedBy=actor["name"])
    elif alt == "reject":
        inv.update(status="Rejected", resolution=f"Rejected by {actor['name']}")
        if inv.get("exceptionType") != "Duplicate":
            inv.pop("duplicateOf", None)
    else:
        inv.update(status="Resolved", resolution="Marked as resolved manually")
    label = _ALT[alt]
    log_audit(s, inv["id"], actor, f"Override: {label}", f"{reason} (agent recommended: {(inv.get('cls') or {}).get('recommendedAction')})", now, "overridden")
    add_feed(s, "override", f"{ctx['first']} overrode the agent on {inv['id']}: {label}", inv["id"], actor["name"], now)
    toast(ctx, "success", f"Override applied · {inv['id']}", f"{label[0].upper()}{label[1:]} · counts against agent acceptance rate")


def not_duplicate(ctx: Dict, inv: Dict, reason: str, now: float) -> None:
    s, actor = ctx["s"], ctx["actor"]
    log_audit(s, inv["id"], actor, "Override: not a duplicate", reason, now, "overridden")
    inv.update(notDuplicate=True, humanLocked=False, manualReview=False)
    run_agent(s, inv, now + 1)
    add_feed(s, "override", f"{ctx['first']} marked {inv['id']} as not a duplicate; agent re-ran the match", inv["id"], actor["name"], now + 2)
    toast(ctx, "info", f"{inv['id']} released from duplicate hold", (inv.get("cls") or {}).get("diagnosis"))


def update_draft(ctx: Dict, inv: Dict, patch: Dict, now: float) -> None:
    d = inv.get("draft")
    if not d:
        raise ActionError(409, "This invoice has no draft email")
    d.update({k: v for k, v in patch.items() if v is not None})
    if not d.get("edited"):
        d["edited"], d["editedBy"] = True, ctx["actor"]["name"]
        log_audit(ctx["s"], inv["id"], ctx["actor"], "Draft edited", f"Edited by {ctx['actor']['name']}", now)


def regenerate_draft(ctx: Dict, inv: Dict, now: float) -> None:
    c = (inv.get("cls") or {}).get("draftEmail")
    if not c:
        raise ActionError(409, "The agent has no draft for this invoice")
    inv["draft"] = {**c, "edited": False}
    inv["draft"].pop("editedBy", None)
    log_audit(ctx["s"], inv["id"], ctx["actor"], "Draft reset to agent version", "Edits discarded", now)
    toast(ctx, "info", "Draft reset", "Restored the agent-drafted email")


def update_settings(ctx: Dict, patch: Dict, label: str, now: float) -> Dict:
    """Manager changes the rules; every open invoice is re-evaluated (port of updateSettings)."""
    s, actor = ctx["s"], ctx["actor"]
    keys = [k for k, v in patch.items() if s["settings"].get(k) != v]
    if not keys:
        return {"evaluated": 0, "resolved": 0, "newExceptions": 0, "updated": 0, "changedIds": []}
    s["settings"].update(patch)
    by = actor["name"]
    r = reclassify_all(s, by, now)
    rule = ("tolerance" if any(k.startswith("priceTol") or k == "qtyTolPct" for k in keys) else "sensitivity" if "dupSensitivity" in keys
            else "autonomy setting" if "autonomy" in keys else "interval" if "followUpHours" in keys else "threshold")
    pl = lambda n, w: f"{n} {w}{'' if n == 1 else 's'}"
    parts = [f"{pl(r['resolved'], 'exception')} resolved by the new {rule}", f"{pl(r['newExceptions'], 'new exception')}"]
    if r["updated"]:
        parts.append(f"{pl(r['updated'], 'other update')}")
    total = len(s["invoices"])
    ids = f" ({', '.join(r['changedIds'])})" if r["changedIds"] else ""
    log_audit(s, RULES_LOG_ID, actor, f"Rule changed: {label}", f"Re-classified {total} invoices: {r['evaluated']} open re-evaluated, {r['resolved']} resolved, {pl(r['newExceptions'], 'new exception')}{ids}", now)
    toast(ctx, "info", f"{label} · re-classified {total} invoices", f"{r['evaluated']} open re-evaluated: {', '.join(parts)}")
    add_feed(s, "rules", f"{by} changed {label}: re-classified {total} invoices ({r['resolved']} resolved, {pl(r['newExceptions'], 'new exception')})", None, by, now)
    if r["changedIds"]:
        more = "…" if len(r["changedIds"]) > 4 else ""
        notify(s, "rules", "Rules changed: invoices re-classified", f"{label}: {', '.join(r['changedIds'][:4])}{more}", "/queue", now)
    return r


def update_template(ctx: Dict, key: str, tpl: Dict, now: float) -> int:
    s, actor = ctx["s"], ctx["actor"]
    s["settings"]["templates"][key] = tpl
    n = 0
    for inv in s["invoices"].values():
        d = inv.get("draft")
        if d and d["template"] == key and not d.get("edited") and not inv.get("awaitingReply") and not inv.get("humanLocked") and inv["status"] not in ("Resolved", "Rejected"):
            run_agent(s, inv, now, quiet=True)
            n += 1
    s_ = "" if n == 1 else "s"
    log_audit(s, RULES_LOG_ID, actor, f"Template updated: {tpl['name']}", f"{n} open draft{s_} refreshed with the new wording", now)
    add_feed(s, "rules", f"{actor['name']} updated the \"{tpl['name']}\" template ({n} draft{s_} refreshed)", None, actor["name"], now)
    toast(ctx, "success", "Template saved", f"{n} open draft{s_} refreshed with the new wording")
    return n


ACTIONS = ("approve", "send", "escalate", "hold", "release", "reject", "override", "not_duplicate")


def apply_command(ctx: Dict, action: str, inv: Dict, args: Dict, now: float) -> None:
    """Run one named decision on one invoice. Raises ActionError (403/409) when it is not allowed."""
    if action == "approve":
        pa = primary_action(inv, ctx["role"])
        if pa["disabled"]:
            raise ActionError(403 if pa["label"] == "Requires manager approval" else 409, pa.get("tooltip") or pa["label"])
        approve(ctx, inv, now)
    elif action == "send":
        send_draft_command(ctx, inv, now)
    elif action == "escalate":
        escalate(ctx, inv, args.get("note") or "", now, (inv.get("cls") or {}).get("actionKind") == "escalate" and not inv.get("escalated"))
    elif action == "hold":
        hold(ctx, inv, args["reason"], now)
    elif action == "release":
        release_hold(ctx, inv, now)
    elif action == "reject":
        reject(ctx, inv, args["reason"], now)
    elif action == "override":
        override(ctx, inv, args["alt"], args["reason"], now)
    elif action == "not_duplicate":
        not_duplicate(ctx, inv, args["reason"], now)
    else:
        raise ActionError(422, f"Unknown action {action}")
