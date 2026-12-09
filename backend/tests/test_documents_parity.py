"""Confirming/discarding uploaded documents on the server must do exactly what the browser store did
(golden data from `npm run seed:export`: real store actions, fixed clock)."""
import copy
import json
from pathlib import Path

import pytest

from app.domain import documents as D
from app.domain.actions import ActionError, make_ctx
from .test_actions_parity import strip_ids
from .test_engine_parity import SEED, assert_same, norm

DG = json.loads((Path(__file__).parent / "golden" / "documents_golden.json").read_text(encoding="utf-8"))


def diff_map(after, before):
    return {k: v for k, v in after.items() if v != before.get(k)}


@pytest.mark.parametrize("sc", DG["scenarios"], ids=lambda sc: sc["name"])
def test_document_flow_matches_the_browser_store(sc):
    now = DG["now"]
    s = copy.deepcopy(SEED)
    for p in sc["deletePos"]:
        s["pos"].pop(p, None)
    for p in sc["deleteGrns"]:
        s["grns"].pop(p, None)
    s["documents"] = copy.deepcopy(sc["docs"])
    base = copy.deepcopy(s)
    ctx = make_ctx(s, "Priya Sharma", "clerk")

    if sc["blocked"]:
        with pytest.raises(ActionError) as e:
            for step in sc["steps"]:
                D.confirm_document(ctx, step["id"], step["form"], now)
        assert e.value.status == 422 and s == base  # refused with the reasons, nothing created
        return

    results = []
    for step in sc["steps"]:
        if step["action"] == "confirm":
            results.append(D.confirm_document(ctx, step["id"], step["form"], now))
        else:
            D.discard_document(ctx, step["id"], step["reason"], now)
            results.append(None)
    assert_same(norm(results), norm(sc["results"]), "results")
    bd = {d["id"]: d for d in base["documents"]}
    assert_same(norm([d for d in s["documents"] if d != bd.get(d["id"])]), norm(sc["changedDocs"]), "docs")
    assert_same(norm(diff_map(s["invoices"], base["invoices"])), norm(sc["changedInvoices"]), "invoices")
    assert_same(norm(diff_map(s["pos"], base["pos"])), norm(sc["changedPos"]), "pos")
    assert_same(norm(diff_map(s["grns"], base["grns"])), norm(sc["changedGrns"]), "grns")
    assert_same(norm(diff_map(s["vendors"], base["vendors"])), norm(sc["changedVendors"]), "vendors")
    assert_same(norm(diff_map(s["catalog"]["vendorMeta"], base["catalog"]["vendorMeta"])), norm(sc["changedVendorMeta"]), "vendorMeta")
    assert_same(s["counters"], sc["counters"], "counters")
    ids = lambda xs: {x["id"] for x in xs}
    assert_same(strip_ids([a for a in s["audit"] if a["id"] not in ids(base["audit"])]), sc["newAudit"], "audit")
    assert_same(strip_ids([f for f in s["feed"] if f["id"] not in ids(base["feed"])]), sc["newFeed"], "feed")
    assert_same(strip_ids([n for n in s["notifications"] if n["id"] not in ids(base["notifications"])]), sc["newNotifications"], "notifications")
    assert_same([[t["tone"], t["title"], t.get("message")] for t in ctx["toasts"]], sc["toasts"], "toasts")
