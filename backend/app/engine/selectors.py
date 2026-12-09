"""Queue, dashboard and report figures computed from the workspace state.

Ported from frontend/src/store/selectors.ts (compute_kpis lives in agent.py because the seed needs it too).
Proven identical by tests/test_seed_parity.py. Calendar days use the server's local time zone, like the
browser does; run the server in the business's time zone.
"""

import time
from datetime import datetime

from app.engine.agent import closure_time, compute_kpis
from app.engine.format import DAY, HOUR
from app.engine.models import Invoice
from app.engine.numbers import js_round, to_fixed
from app.engine.policy import amount_usd, credit_usd, discount_captured_usd, is_open, primary_action, priority
from app.engine.state import AppState

EXCEPTION_TYPES = ["Price variance", "Qty mismatch", "Missing GRN", "Missing PO", "Duplicate"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def start_of_day(ts: float) -> float:
    """Local midnight of the day containing ``ts`` (epoch ms)."""
    d = datetime.fromtimestamp(ts / 1000)
    midnight = d.replace(hour=0, minute=0, second=0, microsecond=0)
    return time.mktime(midnight.timetuple()) * 1000


def day_label(ts: float) -> str:
    """Like toLocaleDateString('en-US', {month: 'short', day: 'numeric'}): "Dec 8"."""
    d = datetime.fromtimestamp(ts / 1000)
    return f"{MONTHS[d.month - 1]} {d.day}"


def queue_items(s: AppState, role: str, now: float) -> list[dict]:
    """Open invoices, highest priority (amount in USD x age) first, with the role's main action."""
    items = [
        {"inv": inv, "priority": priority(inv, now), "action": primary_action(inv, role)}
        for inv in s.invoices.values()
        if is_open(inv)
    ]
    items.sort(key=lambda x: -x["priority"])
    for rank, item in enumerate(items, 1):
        item["rank"] = rank
    return items


def needs_attention(s: AppState, role: str, now: float) -> dict[str, int]:
    def keep(inv: Invoice) -> bool:
        if inv.awaiting_reply:
            return False
        return not (role == "clerk" and (inv.escalated or (inv.cls and inv.cls.requires_manager)))

    items = [q["inv"] for q in queue_items(s, role, now) if keep(q["inv"])]
    high = [i for i in items if amount_usd(i) > s.settings.manager_threshold or now - i.received_at > 48 * HOUR]
    return {"count": len(items), "high": len(high), "managerPending": sum(1 for i in items if i.escalated)}


def exceptions_by_type(s: AppState) -> list[dict]:
    open_inv = [i for i in s.invoices.values() if i.status in ("Exception", "On hold") and i.exception_type]
    return [{"name": t, "value": sum(1 for i in open_inv if i.exception_type == t)} for t in EXCEPTION_TYPES]


def resolved_per_day(s: AppState, now: float) -> list[dict]:
    out = []
    today0 = start_of_day(now)
    with_exception = [i for i in s.invoices.values() if i.had_exception]
    base_list = s.history.resolved_per_day_base
    for k in range(13, -1, -1):
        d0 = today0 - k * DAY
        d1 = d0 + DAY
        live = 0
        for i in with_exception:
            t = closure_time(i)
            if t is not None and d0 <= t < d1:
                live += 1
        base = base_list[13 - k] if 13 - k < len(base_list) else 0
        out.append({"day": str(int(d0)), "label": "Today" if k == 0 else day_label(d0), "resolved": base + live})
    return out


def acceptance(s: AppState) -> dict[str, float]:
    """How often people accepted, overrode or rejected the agent's recommendation (human in the loop)."""
    counts = {"accepted": 0, "overridden": 0, "rejected": 0}
    for a in s.audit:
        if a.outcome in counts:
            counts[a.outcome] += 1
    total = sum(counts.values())
    return {**counts, "total": total, "rate": counts["accepted"] / total * 100 if total else 0}


def weekly_reports(s: AppState, now: float) -> dict:
    k = compute_kpis(s, now)
    all_inv = list(s.invoices.values())
    week_ago = now - 7 * DAY
    disc = cred = 0.0
    for i in all_inv:
        d = discount_captured_usd(i)
        t = i.approved_at if i.approved_at is not None else i.resolved_at
        if d and t and t >= week_ago:
            disc += d
        if i.credit_note and i.credit_note.recorded_at >= week_ago:
            cred += credit_usd(i)

    weeks = s.history.weekly_savings
    savings = []
    for idx, w in enumerate(weeks):
        current = idx == len(weeks) - 1
        savings.append(
            {
                "week": "This wk" if current else f"W-{len(weeks) - 1 - idx}",
                "discounts": js_round(disc if current else w.discounts),
                "credits": js_round(cred if current else w.credits),
            }
        )
    days = s.history.weekly_resolution_days
    resolution = []
    for idx, d in enumerate(days):
        current = idx == len(days) - 1
        value = (d + k["avgDays"]) / 2 if current else d
        resolution.append(
            {"week": "This wk" if current else f"W-{len(days) - 1 - idx}", "days": float(to_fixed(value, 2))}
        )

    vendor_counts = dict(s.history.vendor_exception_base)
    for i in all_inv:
        if i.had_exception:
            vendor_counts[i.vendor_id] = vendor_counts.get(i.vendor_id, 0) + 1
    top = [{"id": vid, "name": s.vendors[vid].name, "count": count} for vid, count in vendor_counts.items()]
    top.sort(key=lambda x: -x["count"])
    total_savings = sum(w["discounts"] + w["credits"] for w in savings)
    return {"savings": savings, "resolution": resolution, "topVendors": top[:5], "totalSavings": total_savings}


def unread_threads(s: AppState) -> int:
    return sum(1 for t in s.threads if t.unread)
