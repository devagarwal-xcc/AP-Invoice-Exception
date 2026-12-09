"""Applies the engine's decision to a workspace (propose / hold / escalate / auto-approve) and records the
audit trail, activity feed and notifications. Port of runAgent / reclassifyAll in frontend/src/store/ops.ts.
Never pays: the strongest action is "Approved for payment release"."""
import secrets
from typing import Any

from .engine import classify
from .fmt import HOUR, fmt_money, fmt_pct

Dict = dict[str, Any]
AGENT = {"name": "Agent", "role": "Agent"}
_seq = 0


def uid(prefix: str) -> str:
    global _seq
    _seq += 1
    n, s = _seq, ""
    while n:
        n, r = divmod(n, 36)
        s = "0123456789abcdefghijklmnopqrstuvwxyz"[r] + s
    return f"{prefix}-{s}{secrets.token_hex(2)}"


def log_audit(s: Dict, invoice_id: str, actor: Dict, action: str, reason: str, ts: float, outcome: str | None = None) -> None:
    entry = {"id": uid("au"), "invoiceId": invoice_id, "actor": actor["name"], "role": actor["role"], "timestamp": ts, "action": action, "reason": reason}
    if outcome:
        entry["outcome"] = outcome
    s["audit"].append(entry)


def add_feed(s: Dict, kind: str, text: str, invoice_id: str | None, actor: str, ts: float) -> None:
    item = {"id": uid("fd"), "ts": ts, "kind": kind, "text": text, "actor": actor}
    if invoice_id:
        item["invoiceId"] = invoice_id
    s["feed"].insert(0, item)
    del s["feed"][80:]


def notify(s: Dict, kind: str, title: str, body: str, link: str, ts: float) -> None:
    s["notifications"].insert(0, {"id": uid("nt"), "ts": ts, "kind": kind, "title": title, "body": body, "link": link, "read": False})


def context_for(s: Dict, inv: Dict) -> Dict:
    po = s["pos"].get(inv["poNo"]) if inv.get("poNo") else None
    grn = s["grns"].get(po["no"]) if po else None
    return {"po": po, "grn": grn, "vendor": s["vendors"][inv["vendorId"]], "allInvoices": list(s["invoices"].values())}


def is_locked(inv: Dict, now: float) -> bool:
    if inv["status"] in ("Processing", "Resolved", "Rejected") or inv.get("humanLocked"):
        return True
    if inv.get("approval") and inv["approval"] != "auto":
        return True
    # Auto-approvals older than 24h are treated as released by finance.
    return bool(inv.get("approval") == "auto" and inv.get("approvedAt") and now - inv["approvedAt"] > 24 * HOUR)


def _snap(inv: Dict) -> Dict:
    return {"status": inv["status"], "exceptionType": inv.get("exceptionType"), "escalated": bool(inv.get("escalated")), "approval": inv.get("approval")}


def _clear(inv: Dict, *keys: str) -> None:
    for k in keys:
        inv.pop(k, None)


def run_agent(s: Dict, inv: Dict, ts: float, reason: str | None = None, quiet: bool = False) -> str:
    """Classify one invoice and apply the decision. Returns resolved | new_exception | updated | none."""
    before = _snap(inv)
    cls = classify(inv, context_for(s, inv), s["settings"])
    vendor = s["vendors"][inv["vendorId"]]
    settings = s["settings"]
    inv["cls"] = cls
    inv.setdefault("milestones", {}).setdefault("extracted", ts)
    inv["milestones"].setdefault("matched", ts)
    draft = inv.get("draft")

    if cls["status"] == "Duplicate":
        inv.update(status="On hold", exceptionType="Duplicate", hadException=True, holdReason=f"Likely duplicate of {cls['duplicateOf']}",
                   heldBy="Agent", duplicateOf=cls["duplicateOf"], escalated=False, approval=None)
        _clear(inv, "escalatedBy", "approvedAt")
        inv["milestones"].pop("resolved", None)
        inv["milestones"].setdefault("exception", ts)
        if not (draft and draft.get("edited")) or draft.get("template") != "duplicate":
            inv["draft"] = cls["draftEmail"]
    elif cls["status"] == "Exception":
        inv.update(status="Exception", exceptionType=cls["exceptionType"], hadException=True, approval=None, escalated=cls["requiresManager"])
        _clear(inv, "holdReason", "heldBy", "duplicateOf", "approvedAt")
        inv["milestones"].pop("resolved", None)
        inv["milestones"].setdefault("exception", ts)
        if cls["requiresManager"]:
            inv["escalatedBy"] = "Agent"
        else:
            _clear(inv, "escalatedBy")
        new_t = (cls["draftEmail"] or {}).get("template")
        if not (draft and draft.get("edited")) or (draft or {}).get("template") != new_t:
            inv["draft"] = cls["draftEmail"]
    else:
        _clear(inv, "holdReason", "heldBy", "duplicateOf")
        inv["exceptionType"] = None
        inv["draft"] = None
        if inv["status"] == "Matched" and inv.get("approval"):
            pass  # already approved: keep
        elif settings["autonomy"] == "auto" and cls["isLowRisk"]:
            inv.update(status="Matched", approval="auto", approvedAt=ts, approvedBy="Agent", escalated=False)
            _clear(inv, "escalatedBy")
            inv["milestones"]["resolved"] = ts
        else:
            inv.update(status="Matched", approval=None, escalated=cls["requiresManager"])
            if cls["requiresManager"]:
                inv["escalatedBy"] = "Agent"
            else:
                _clear(inv, "escalatedBy")

    after = _snap(inv)
    prefix = "Re-classified: " if reason else ""
    why = f"{reason} · {cls['diagnosis']}" if reason else cls["diagnosis"]
    usd = fmt_money(cls["amountUSD"], "USD")
    thr = fmt_money(settings["managerThreshold"], "USD", no_cents=True)
    templates = settings["templates"]

    if after["status"] == "On hold":
        if before["status"] != "On hold":
            log_audit(s, inv["id"], AGENT, f"{prefix}Placed on hold (likely duplicate)", why, ts)
            if inv.get("draft"):
                log_audit(s, inv["id"], AGENT, "Draft created", f"{templates['duplicate']['name']} → {inv['draft']['toName']}", ts + 1)
            if not quiet:
                add_feed(s, "duplicate", f"Held {inv['id']}: likely duplicate of {cls['duplicateOf']} ({vendor['name']})", inv["id"], "Agent", ts)
    elif after["status"] == "Exception":
        if before["status"] != "Exception" or before["exceptionType"] != after["exceptionType"]:
            log_audit(s, inv["id"], AGENT, f"{prefix}Exception raised: {cls['exceptionType']}", why, ts)
            if inv.get("draft") and not inv["draft"].get("edited"):
                log_audit(s, inv["id"], AGENT, "Draft created", f"{templates[inv['draft']['template']]['name']} → {inv['draft']['toName']}", ts + 1)
            if not quiet and not after["escalated"]:
                et = cls["exceptionType"]
                what = (f"price query to {vendor['name']}" if et == "Price variance" else f"quantity query to {vendor['name']}" if et == "Qty mismatch"
                        else f"delivery confirmation request to {inv['requester']}" if et == "Missing GRN" else f"PO request to {inv['requester']}")
                add_feed(s, "draft", f"Drafted {what} for {inv['id']}", inv["id"], "Agent", ts)
    elif after["status"] == "Matched":
        if after["approval"] == "auto" and before["approval"] != "auto":
            log_audit(s, inv["id"], AGENT, f"{prefix}Auto-approved for payment release",
                      f"{why}; autonomy: Auto-act on low-risk (agent never pays: finance releases payment)", ts)
            if not quiet:
                within = next((l for l in cls["matchLines"] if l["withinTolerance"]), None)
                if within:
                    detail = f"{fmt_pct(within['priceVariancePct'] or 0)}, within {_n(settings['priceTolPct'])}% tolerance"
                elif cls["diagnosis"].startswith("Minor"):
                    detail = f"variance accepted under {fmt_money(settings['autoApproveUnder'], 'USD', no_cents=True)} limit"
                else:
                    detail = "exact 3-way match"
                add_feed(s, "auto", f"Auto-approved {inv['id']} ({detail})", inv["id"], "Agent", ts)
        elif after["approval"] is None and (before["status"] != "Matched" or before["approval"] is not None):
            tail = ("; Suggest only mode: waiting for a human click" if settings["autonomy"] == "suggest"
                    else "" if cls["isLowRisk"] else "; not low-risk, needs a human")
            log_audit(s, inv["id"], AGENT, f"{prefix}Matched: ready for approval", f"{why}{tail}", ts)
            if not quiet and not after["escalated"]:
                add_feed(s, "process", f"{inv['id']} matched: one-click approval ready", inv["id"], "Agent", ts)

    if after["escalated"] and not before["escalated"]:
        log_audit(s, inv["id"], AGENT, "Escalated to manager", f"Amount {usd} is above the {thr} manager threshold", ts + 2)
        if not quiet:
            add_feed(s, "escalate", f"Escalated {inv['id']} to manager ({fmt_money(inv['total'], inv['currency'])})", inv["id"], "Agent", ts + 2)
            notify(s, "escalation", f"{inv['id']} escalated for approval",
                   f"{vendor['name']} · {fmt_money(inv['total'], inv['currency'])} is above the {thr} threshold", f"/invoice/{inv['id']}", ts + 2)
    elif not after["escalated"] and before["escalated"] and before["status"] != "Processing":
        log_audit(s, inv["id"], AGENT, f"{prefix}Escalation withdrawn", why, ts + 2)

    was_open = before["status"] in ("Exception", "On hold")
    is_exc = after["status"] in ("Exception", "On hold")
    if before["status"] == "Processing":
        return "none"
    if was_open and not is_exc:
        return "resolved"
    if not was_open and is_exc:
        return "new_exception"
    if before != after:
        return "updated"
    return "none"


def _n(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else repr(float(x))


def reclassify_all(s: Dict, by_name: str, now: float) -> Dict:
    res = {"evaluated": 0, "resolved": 0, "newExceptions": 0, "updated": 0, "changedIds": []}
    for inv in sorted(s["invoices"].values(), key=lambda i: i["receivedAt"]):
        if is_locked(inv, now):
            continue
        res["evaluated"] += 1
        k = run_agent(s, inv, now, reason=f"Rules changed by {by_name}", quiet=True)
        if k == "resolved":
            res["resolved"] += 1
        if k == "new_exception":
            res["newExceptions"] += 1
        if k == "updated":
            res["updated"] += 1
        if k != "none":
            res["changedIds"].append(inv["id"])
    return res
