"""Replies, requester answers and follow-ups on the server must do exactly what the browser store did
(golden data from `npm run seed:export`: real store actions with a fixed clock)."""
import copy
import json
from pathlib import Path

import pytest

from app.domain import actions
from app.domain.actions import make_ctx
from app.domain.replies import receive_reply, send_follow_up
from .test_actions_parity import strip_ids
from .test_engine_parity import SEED, assert_same, norm

RG = json.loads((Path(__file__).parent / "golden" / "replies_golden.json").read_text(encoding="utf-8"))
NAMES = {"clerk": "Priya Sharma", "manager": "Daniel Weber", "requester": "Sophie Martin"}


import re


def mask(x):
    """Thread ids are random per run; they appear inside notification links."""
    return json.loads(re.sub(r"th-[a-z0-9]+", "th-X", json.dumps(x)))


def diff_map(after, before):
    return {k: v for k, v in after.items() if v != before.get(k)}


@pytest.mark.parametrize("sc", RG["scenarios"], ids=lambda sc: sc["name"])
def test_reply_flow_matches_the_browser_store(sc):
    now = RG["now"]
    s = copy.deepcopy(SEED)
    if sc["prep"]:
        next(t for t in s["threads"] if t["id"] == sc["prep"]["threadId"])["lastOutboundAt"] = sc["prep"]["lastOutboundAt"]
    base = copy.deepcopy(s)
    role = "clerk"
    ctx = make_ctx(s, NAMES[role], role)
    thread_for = lambda inv: next(t for t in s["threads"] if t["invoiceId"] == inv and t["status"] != "Closed")["id"]
    for step in sc["steps"]:
        a = step["action"]
        if a == "as":
            role = step["role"]
            toasts = ctx["toasts"]
            ctx = make_ctx(s, NAMES[role], role)
            ctx["toasts"] = toasts
        elif a == "approve":
            actions.apply_command(ctx, "approve", s["invoices"][step["invoice"]], {}, now)
        elif a == "simulateReply":
            receive_reply(ctx, thread_for(step["invoice"]), "", False, now)
        elif a == "requesterReply":
            receive_reply(ctx, thread_for(step["invoice"]), step["note"], True, now)
        else:
            send_follow_up(ctx, thread_for(step["invoice"]), now)

    assert_same(norm(diff_map(s["invoices"], base["invoices"])), norm(sc["changedInvoices"]), "invoices")
    assert_same(norm(diff_map(s["pos"], base["pos"])), norm(sc["changedPos"]), "pos")
    assert_same(norm(diff_map(s["grns"], base["grns"])), norm(sc["changedGrns"]), "grns")
    assert_same(s["counters"], sc["counters"], "counters")
    before = {t["id"]: t for t in base["threads"]}
    assert_same(norm(strip_ids([t for t in s["threads"] if before.get(t["id"]) != t])), norm(sc["changedThreads"]), "threads")
    ids = lambda xs: {x["id"] for x in xs}
    assert_same(strip_ids([a for a in s["audit"] if a["id"] not in ids(base["audit"])]), sc["newAudit"], "audit")
    assert_same(strip_ids([f for f in s["feed"] if f["id"] not in ids(base["feed"])]), sc["newFeed"], "feed")
    assert_same(mask(strip_ids([n for n in s["notifications"] if n["id"] not in ids(base["notifications"])])), mask(sc["newNotifications"]), "notifications")
    assert_same([[t["tone"], t["title"], t.get("message")] for t in ctx["toasts"]], sc["toasts"], "toasts")
