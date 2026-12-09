"""The Python rules engine must reproduce the TypeScript engine exactly.
Golden data is written by `npm run seed:export` (frontend/) together with the seed it was computed from."""
import copy
import json
import math
from pathlib import Path

import pytest

from app.domain import agent, engine
from app.domain.fmt import fmt_money, fmt_num, fmt_pct, fmt_unit, to_fixed

HERE = Path(__file__).parent
GOLDEN = json.loads((HERE / "golden" / "engine_golden.json").read_text(encoding="utf-8"))
SEED = json.loads((HERE.parent / "app" / "seed" / "workspace.seed.json").read_text(encoding="utf-8"))


def norm(x):
    """Drop None values (JSON.stringify drops undefined) so absent and null compare equal."""
    if isinstance(x, dict):
        return {k: norm(v) for k, v in x.items() if v is not None}
    if isinstance(x, list):
        return [norm(v) for v in x]
    return x


def assert_same(a, b, path=""):
    if isinstance(a, dict):
        assert isinstance(b, dict) and a.keys() == b.keys(), f"{path}: keys {sorted(a.keys() ^ b.keys())}"
        for k in a:
            assert_same(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, list):
        assert isinstance(b, list) and len(a) == len(b), f"{path}: length {len(a)} != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            assert_same(x, y, f"{path}[{i}]")
    elif isinstance(a, float) or isinstance(b, float):
        assert math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9), f"{path}: {a} != {b}"
    else:
        assert a == b, f"{path}: {a!r} != {b!r}"


def test_every_seeded_invoice_classifies_like_typescript():
    assert len(GOLDEN["classify"]) == 50
    for inv_id, expected in GOLDEN["classify"].items():
        inv = SEED["invoices"][inv_id]
        got = engine.classify(inv, agent.context_for(SEED, inv), SEED["settings"])
        assert_same(norm(got), norm(expected), inv_id)


@pytest.mark.parametrize("name", list(GOLDEN["scenarios"]))
def test_reclassification_scenarios_match_typescript(name):
    exp = GOLDEN["scenarios"][name]
    s = copy.deepcopy(SEED)
    s["settings"].update(exp["patch"])
    audit_before = len(s["audit"])
    res = agent.reclassify_all(s, "Test", GOLDEN["now"])
    assert_same(res, exp["result"], "result")
    got = {i["id"]: {"status": i["status"], "exceptionType": i.get("exceptionType"), "escalated": i.get("escalated"),
                      "approval": i.get("approval"), "heldBy": i.get("heldBy"), "draftTemplate": (i.get("draft") or {}).get("template")}
           for i in s["invoices"].values()}
    assert_same(norm(got), norm(exp["invoices"]), "invoices")
    new_audit = [[a["invoiceId"], a["actor"], a["role"], a["timestamp"], a["action"], a["reason"]] for a in s["audit"][audit_before:]]
    assert_same(new_audit, exp["newAudit"], "audit")


def test_known_scenario_outcomes_from_the_readme():
    r = GOLDEN["scenarios"]
    assert r["tol3"]["result"]["changedIds"] == ["INV-2219"] and r["auto1000"]["result"]["changedIds"] == ["INV-2212"]
    assert r["dupHigh"]["result"]["changedIds"] == ["INV-2223"] and r["suggest"]["result"]["changedIds"] == []


def test_formatting_matches_javascript():
    assert fmt_money(1234.5) == "$1,234.50" and fmt_money(5000, "USD", no_cents=True) == "$5,000" and fmt_money(2499, "EUR") == "€2,499.00"
    assert fmt_unit(4.2, "USD") == "$4.20" and fmt_unit(4.205, "GBP") == "£4.205"
    assert fmt_num(1234567) == "1,234,567" and fmt_num(2.5) == "3"  # JS rounds half up, Python's round() would give 2
    assert fmt_pct(3.25) == "+3.3%" and fmt_pct(-1.05, 1) == "-1.1%" and fmt_pct(0.04) == "+0.0%"
    assert to_fixed(1.005, 2) == "1.00" and to_fixed(-0.001, 2) == "-0.00"


def test_assistant_answers_match_typescript():
    from app.domain.assistant import answer_question

    assert len(GOLDEN["assistant"]) >= 15
    for q, expected in GOLDEN["assistant"].items():
        assert_same(norm(answer_question(q, SEED, GOLDEN["now"])), norm(expected), q)
