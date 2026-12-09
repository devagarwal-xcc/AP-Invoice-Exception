"""The server's 'process a new invoice' flow must do exactly what the browser store did."""
import copy
import json
from pathlib import Path

import pytest

from app.domain import demo
from app.domain.actions import make_ctx
from .test_actions_parity import strip_ids
from .test_engine_parity import SEED, assert_same, norm

DG = json.loads((Path(__file__).parent / "golden" / "demo_golden.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("sc", DG["scenarios"], ids=lambda sc: sc["name"])
def test_demo_flow_matches_the_browser_store(sc):
    now = DG["now"]
    s = copy.deepcopy(SEED)
    base = copy.deepcopy(s)
    ctx = make_ctx(s, "Priya Sharma", "clerk")
    outcomes = []
    for _ in range(sc["runs"]):
        inv_id = demo.create_demo_invoice(ctx, now)
        assert s["invoices"][inv_id]["status"] == "Processing"
        outcomes.append(demo.process_invoice(ctx, inv_id, now))
    assert_same(norm(outcomes), norm(sc["outcomes"]), "outcomes")
    dm = lambda a, b: {k: v for k, v in a.items() if v != b.get(k)}
    assert_same(norm(dm(s["invoices"], base["invoices"])), norm(sc["changedInvoices"]), "invoices")
    assert_same(norm(dm(s["pos"], base["pos"])), norm(sc["changedPos"]), "pos")
    assert_same(norm(dm(s["grns"], base["grns"])), norm(sc["changedGrns"]), "grns")
    assert_same(s["counters"], sc["counters"], "counters")
    ids = lambda xs: {x["id"] for x in xs}
    assert_same(strip_ids([a for a in s["audit"] if a["id"] not in ids(base["audit"])]), sc["newAudit"], "audit")
    assert_same(strip_ids([f for f in s["feed"] if f["id"] not in ids(base["feed"])]), sc["newFeed"], "feed")
    assert_same(strip_ids([n for n in s["notifications"] if n["id"] not in ids(base["notifications"])]), sc["newNotifications"], "notifications")
    got = [[t["tone"], t["title"], t.get("message")] for t in ctx["toasts"]][-4:]  # the browser keeps only the last 4 toasts
    assert_same(got, sc["toasts"], "toasts")
