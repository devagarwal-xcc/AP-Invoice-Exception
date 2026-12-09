"""Follow-ups that are due. The agent only FLAGS them (a notification and a feed line); a person sends the follow-up,
because the design requires human approval before any outbound email."""
from typing import Any

from .agent import add_feed, notify
from .fmt import HOUR, js_round

Dict = dict[str, Any]


def scan_due_followups(s: Dict, now: float) -> list[str]:
    """Flag each open thread that has waited longer than the configured interval since our last email, once per email.
    Returns the ids of the threads flagged."""
    interval = s["settings"]["followUpHours"] * HOUR
    flagged = []
    for t in s["threads"]:
        if t["status"] not in ("Awaiting reply", "Follow-up sent"):
            continue
        if now - t["lastOutboundAt"] < interval or t.get("dueNotifiedFor") == t["lastOutboundAt"]:
            continue
        inv = s["invoices"].get(t["invoiceId"])
        if not inv or inv["status"] in ("Resolved", "Rejected"):
            continue
        hours = js_round((now - t["lastOutboundAt"]) / HOUR)
        t["dueNotifiedFor"] = t["lastOutboundAt"]  # one flag per outbound email, so it is not repeated every scan
        notify(s, "reply", f"Follow-up due on {inv['id']}", f"No reply from {t['counterpartName']} after {hours}h (interval {s['settings']['followUpHours']}h)", f"/communications/{t['id']}", now)
        add_feed(s, "process", f"Follow-up due for {inv['id']}: no reply from {t['counterpartName']} after {hours}h", inv["id"], "Agent", now)
        flagged.append(t["id"])
    return flagged
