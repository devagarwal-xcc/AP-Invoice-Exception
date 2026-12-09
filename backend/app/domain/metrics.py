"""Dashboard, exception queue and report numbers, computed from the stored workspace (never from the UI).
Port of frontend/src/store/selectors.ts, parity-tested against it."""
from datetime import datetime, timezone
from typing import Any

from .engine import amount_usd, credit_usd, discount_captured_usd, is_open, primary_action, priority
from .fmt import DAY, to_fixed

Dict = dict[str, Any]
EXCEPTION_TYPES = ["Price variance", "Qty mismatch", "Missing GRN", "Missing PO", "Duplicate"]


def closure_time(inv: Dict) -> float | None:
    if inv["status"] in ("Resolved", "Rejected"):
        return inv.get("resolvedAt")
    if inv["status"] == "Matched" and inv.get("approval"):
        return inv.get("approvedAt")
    return None


def compute_kpis(s: Dict, now: float) -> Dict:
    allv = list(s["invoices"].values())
    today = sum(1 for i in allv if i["receivedAt"] >= now - DAY)
    yesterday = sum(1 for i in allv if now - 2 * DAY <= i["receivedAt"] < now - DAY)
    done = [i for i in allv if i["status"] != "Processing"]
    auto_pct = sum(1 for i in done if not i["hadException"]) / max(1, len(done)) * 100
    open_exc = sum(1 for i in allv if i["status"] in ("Exception", "On hold"))

    total_days, n = s["history"]["resolvedBase"]["totalDays"], s["history"]["resolvedBase"]["n"]
    for i in allv:
        if i["hadException"] and (i["status"] in ("Resolved", "Rejected") or (i["status"] == "Matched" and i.get("approval"))):
            t = closure_time(i)
            if t:
                total_days += (t - i["receivedAt"]) / DAY
                n += 1
    discounts = discounts_today = credits = credits_today = 0.0
    for i in allv:
        d = discount_captured_usd(i)
        discounts += d
        t = i.get("approvedAt") or i.get("resolvedAt")
        if d and t and t >= now - DAY:
            discounts_today += d
        c = credit_usd(i)
        credits += c
        if c and i.get("creditNote") and i["creditNote"]["recordedAt"] >= now - DAY:
            credits_today += c
    return {"invoicesToday": today, "invoicesYesterday": yesterday, "autoMatchedPct": auto_pct, "openExceptions": open_exc, "avgDays": total_days / max(1, n),
            "savings": discounts + credits, "discounts": discounts, "credits": credits, "savingsToday": discounts_today + credits_today,
            "duplicates": sum(1 for i in allv if i["status"] == "Rejected" and i.get("duplicateOf"))}


def queue_items(s: Dict, role: str, now: float) -> list[Dict]:
    open_ = [i for i in s["invoices"].values() if is_open(i)]
    items = sorted(({"inv": i, "priority": priority(i, now), "action": primary_action(i, role)} for i in open_), key=lambda x: x["priority"], reverse=True)
    return [{**x, "rank": k + 1} for k, x in enumerate(items)]


def needs_attention(s: Dict, role: str, now: float) -> Dict:
    items = [q for q in queue_items(s, role, now) if not q["inv"].get("awaitingReply")
             and not (role == "clerk" and (q["inv"].get("escalated") or (q["inv"].get("cls") or {}).get("requiresManager")))]
    high = [q for q in items if amount_usd(q["inv"]) > s["settings"]["managerThreshold"] or now - q["inv"]["receivedAt"] > 48 * 3_600_000]
    return {"count": len(items), "high": len(high), "managerPending": sum(1 for q in items if q["inv"].get("escalated"))}


def exceptions_by_type(s: Dict) -> list[Dict]:
    open_ = [i for i in s["invoices"].values() if i["status"] in ("Exception", "On hold") and i.get("exceptionType")]
    return [{"name": t, "value": sum(1 for i in open_ if i["exceptionType"] == t)} for t in EXCEPTION_TYPES]


def resolved_per_day(s: Dict, now: float) -> list[Dict]:
    today0 = int(now // DAY) * DAY  # UTC day boundaries (the server has no user time zone)
    exc = [i for i in s["invoices"].values() if i["hadException"]]
    out = []
    for k in range(13, -1, -1):
        d0 = today0 - k * DAY
        live = sum(1 for i in exc if (t := closure_time(i)) is not None and d0 <= t < d0 + DAY)
        base = s["history"]["resolvedPerDayBase"][13 - k] if 13 - k < len(s["history"]["resolvedPerDayBase"]) else 0
        d = datetime.fromtimestamp(d0 / 1000, timezone.utc)
        out.append({"day": str(int(d0)), "label": "Today" if k == 0 else f"{d:%b} {d.day}", "resolved": base + live})
    return out


def acceptance(s: Dict) -> Dict:
    c = {"accepted": 0, "overridden": 0, "rejected": 0}
    for a in s["audit"]:
        if a.get("outcome") in c:
            c[a["outcome"]] += 1
    total = sum(c.values())
    return {**c, "total": total, "rate": c["accepted"] / total * 100 if total else 0}


def _js_round(x: float) -> int:
    import math

    return math.floor(x + 0.5)


def weekly_reports(s: Dict, now: float) -> Dict:
    k = compute_kpis(s, now)
    allv = list(s["invoices"].values())
    week_ago = now - 7 * DAY
    disc = cred = 0.0
    for i in allv:
        d = discount_captured_usd(i)
        t = i.get("approvedAt") or i.get("resolvedAt")
        if d and t and t >= week_ago:
            disc += d
        if i.get("creditNote") and i["creditNote"]["recordedAt"] >= week_ago:
            cred += credit_usd(i)
    ws = s["history"]["weeklySavings"]
    savings = [{"week": "This wk" if idx == len(ws) - 1 else f"W-{len(ws) - 1 - idx}",
                "discounts": _js_round(disc if idx == len(ws) - 1 else w["discounts"]), "credits": _js_round(cred if idx == len(ws) - 1 else w["credits"])} for idx, w in enumerate(ws)]
    wr = s["history"]["weeklyResolutionDays"]
    resolution = [{"week": "This wk" if idx == len(wr) - 1 else f"W-{len(wr) - 1 - idx}", "days": float(to_fixed((d + k["avgDays"]) / 2 if idx == len(wr) - 1 else d, 2))} for idx, d in enumerate(wr)]
    counts = dict(s["history"]["vendorExceptionBase"])
    for i in allv:
        if i["hadException"]:
            counts[i["vendorId"]] = counts.get(i["vendorId"], 0) + 1
    top = sorted(({"id": v, "name": s["vendors"][v]["name"], "count": c} for v, c in counts.items()), key=lambda x: x["count"], reverse=True)[:5]
    return {"savings": savings, "resolution": resolution, "topVendors": top, "totalSavings": sum(w["discounts"] + w["credits"] for w in savings)}


def unread_threads(s: Dict) -> int:
    return sum(1 for t in s["threads"] if t.get("unread"))


def dashboard(s: Dict, role: str, now: float) -> Dict:
    return {"kpis": compute_kpis(s, now), "exceptionsByType": exceptions_by_type(s), "resolvedPerDay": resolved_per_day(s, now),
            "needsAttention": needs_attention(s, role, now), "acceptance": acceptance(s), "unreadThreads": unread_threads(s)}
