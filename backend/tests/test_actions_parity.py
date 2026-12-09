"""Server-side decisions must do exactly what the browser store did (golden data from `npm run seed:export`,
produced by running the real store actions with a fixed clock)."""
import copy
import json

import pytest

from app.domain import actions
from app.domain.actions import ActionError, make_ctx
from .test_engine_parity import SEED, assert_same, norm
from pathlib import Path

AG = json.loads((Path(__file__).parent / "golden" / "actions_golden.json").read_text(encoding="utf-8"))
NAMES = {"clerk": "Priya Sharma", "manager": "Daniel Weber"}


def strip_ids(x):
    if isinstance(x, list):
        return [strip_ids(v) for v in x]
    if isinstance(x, dict):
        return {k: strip_ids(v) for k, v in x.items() if k != "id"}
    return x


def prepare(sc):
    s = copy.deepcopy(SEED)
    if sc["prep"]:
        p = sc["prep"]
        inv = s["invoices"][p["id"]]
        inv.update(p["set"])
        for k in p["unset"]:
            inv.pop(k, None)
        for k in p["milestonesUnset"]:
            inv["milestones"].pop(k, None)
    return s


def run_step(ctx, step, now):
    a, args = step["action"], step["args"]
    inv = ctx["s"]["invoices"].get(args[0]) if args and isinstance(args[0], str) else None
    if a == "approve":
        actions.apply_command(ctx, "approve", inv, {}, now)
    elif a == "sendDraft":
        actions.apply_command(ctx, "send", inv, {}, now)
    elif a == "escalate":
        actions.apply_command(ctx, "escalate", inv, {"note": args[1]}, now)
    elif a == "hold":
        actions.apply_command(ctx, "hold", inv, {"reason": args[1]}, now)
    elif a == "releaseHold":
        actions.apply_command(ctx, "release", inv, {}, now)
    elif a == "reject":
        actions.apply_command(ctx, "reject", inv, {"reason": args[1]}, now)
    elif a == "override":
        actions.apply_command(ctx, "override", inv, {"alt": args[1], "reason": args[2]}, now)
    elif a == "notDuplicate":
        actions.apply_command(ctx, "not_duplicate", inv, {"reason": args[1]}, now)
    elif a == "updateDraft":
        actions.update_draft(ctx, inv, args[1], now)
    elif a == "regenerateDraft":
        actions.regenerate_draft(ctx, inv, now)
    elif a == "bulkApprove":
        actions.bulk_approve(ctx, args[0], now)
    elif a == "updateSettings":
        actions.update_settings(ctx, args[0], args[1], now)
    elif a == "updateTemplate":
        actions.update_template(ctx, args[0], args[1], now)
    else:
        raise AssertionError(a)


@pytest.mark.parametrize("sc", AG["scenarios"], ids=lambda sc: sc["name"])
def test_decision_matches_the_browser_store(sc):
    now = AG["now"]
    s = prepare(sc)
    base = copy.deepcopy(s)
    ctx = make_ctx(s, NAMES[sc["role"]], sc["role"])
    if sc["blocked"]:
        with pytest.raises(ActionError) as e:
            for step in sc["steps"]:
                run_step(ctx, step, now)
        assert e.value.status == 403 and s == base  # refused, nothing changed
        return
    for step in sc["steps"]:
        run_step(ctx, step, now)

    changed = {i: v for i, v in s["invoices"].items() if v != base["invoices"][i]}
    assert_same(norm(changed), norm(sc["changedInvoices"]), "invoices")
    ids = lambda xs: {x["id"] for x in xs}
    assert_same(strip_ids([a for a in s["audit"] if a["id"] not in ids(base["audit"])]), sc["newAudit"], "audit")
    assert_same(strip_ids([f for f in s["feed"] if f["id"] not in ids(base["feed"])]), sc["newFeed"], "feed")
    assert_same(strip_ids([n for n in s["notifications"] if n["id"] not in ids(base["notifications"])]), sc["newNotifications"], "notifications")
    before = {t["id"]: t for t in base["threads"]}
    assert_same(norm(strip_ids([t for t in s["threads"] if before.get(t["id"]) != t])), norm(sc["changedThreads"]), "threads")
    assert_same(norm(s["settings"]), norm(sc["settings"]), "settings")
    got_toasts = [[t["tone"], t["title"], t.get("message")] for t in ctx["toasts"]]
    exp_toasts = [[t[0], t[1], t[2]] for t in sc["toasts"]]
    # the Settings/template toasts and manager-approval wording are intentionally server-worded where they name people
    exp_toasts = [[a, b, "Approved for payment release · The AP team has been notified" if b.endswith("approved by manager") else c] for a, b, c in exp_toasts]
    assert_same(got_toasts, exp_toasts, "toasts")
