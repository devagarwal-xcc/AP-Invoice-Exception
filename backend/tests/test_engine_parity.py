"""The Python rule engine must make exactly the same decisions, and write exactly the same texts, as the
TypeScript engine it replaces.

The fixture is produced by ``npm run parity:export`` (frontend/tests/export-parity.ts) from the real seed:
50 invoices x 12 settings variants, hand-made edge cases, role policy and queue maths, and number formatting.
"""

import math
from functools import lru_cache

import pytest

from app.engine import (
    AgentContext,
    age_hours,
    classify,
    credit_usd,
    default_settings,
    discount_captured_usd,
    is_closed,
    is_open,
    primary_action,
    priority,
    sla_level,
    status_label,
)
from app.engine.format import fmt_money, fmt_num, fmt_pct, fmt_unit
from app.engine.models import GoodsReceipt, Invoice, PurchaseOrder, Settings, Vendor
from app.engine.numbers import round2
from tests.parity_utils import drop_none, first_difference, load_fixture


def fixture() -> dict:
    return load_fixture("engine_parity.json")


@lru_cache
def seed():
    f = fixture()
    vendors = {k: Vendor.model_validate(v) for k, v in f["vendors"].items()}
    pos = {k: PurchaseOrder.model_validate(v) for k, v in f["pos"].items()}
    grns = {k: GoodsReceipt.model_validate(v) for k, v in f["grns"].items()}
    invoices = [Invoice.model_validate(i) for i in f["invoices"]]
    return vendors, pos, grns, invoices


def context_for(inv: Invoice, all_invoices: list[Invoice]) -> AgentContext:
    vendors, pos, grns, _ = seed()
    po = pos.get(inv.po_no) if inv.po_no else None
    grn = grns.get(po.no) if po else None
    return AgentContext(po=po, grn=grn, vendor=vendors[inv.vendor_id], all_invoices=all_invoices)


# ---- settings -------------------------------------------------------------------------------------------


def test_default_settings_and_templates_identical():
    expected = fixture()["variants"][0]
    assert expected["name"] == "default"
    assert first_difference(drop_none(expected["settings"]), default_settings().to_json()) is None


# ---- classification on the seed, every settings variant -------------------------------------------------


@pytest.mark.parametrize("variant", [v["variant"] for v in fixture()["classifications"]])
def test_seed_classifications(variant):
    block = next(b for b in fixture()["classifications"] if b["variant"] == variant)
    settings = Settings.model_validate(next(v for v in fixture()["variants"] if v["name"] == variant)["settings"])
    _, _, _, invoices = seed()
    by_id = {i.id: i for i in invoices}
    failures = []
    for row in block["results"]:
        inv = by_id[row["invoiceId"]]
        actual = classify(inv, context_for(inv, invoices), settings).to_json()
        diff = first_difference(drop_none(row["cls"]), actual)
        if diff:
            failures.append(f"{inv.id}: {diff}")
    assert not failures, f"{len(failures)} of {len(block['results'])} differ:\n" + "\n".join(failures[:10])


# ---- hand-made edge cases -------------------------------------------------------------------------------


@pytest.mark.parametrize("name", [c["name"] for c in fixture()["cases"]])
def test_edge_cases(name):
    case = next(c for c in fixture()["cases"] if c["name"] == name)
    vendors, _, _, invoices = seed()
    inv = Invoice.model_validate(case["invoice"])
    extra = [Invoice.model_validate(i) for i in case["extraInvoices"]]
    ctx = AgentContext(
        po=PurchaseOrder.model_validate(case["po"]) if case["po"] else None,
        grn=GoodsReceipt.model_validate(case["grn"]) if case["grn"] else None,
        vendor=vendors[inv.vendor_id],
        all_invoices=[*invoices, *extra, inv],
    )
    actual = classify(inv, ctx, Settings.model_validate(case["settings"])).to_json()
    assert first_difference(drop_none(case["cls"]), actual) is None, first_difference(drop_none(case["cls"]), actual)


# ---- role policy and queue maths ------------------------------------------------------------------------


def test_policy_on_seed():
    now = fixture()["now"]
    _, _, _, invoices = seed()
    by_id = {i.id: i for i in invoices}
    failures = []
    for row in fixture()["policy"]:
        inv = by_id[row["invoiceId"]]
        actual = {
            "invoiceId": inv.id,
            "statusLabel": status_label(inv),
            "isOpen": is_open(inv),
            "isClosed": is_closed(inv),
            "primaryAction": {r: primary_action(inv, r) for r in ("clerk", "manager", "requester")},
            "ageHours": age_hours(inv, now),
            "priority": priority(inv, now),
            "slaLevel": sla_level(inv, now),
            "discountCapturedUSD": discount_captured_usd(inv),
            "creditUSD": credit_usd(inv),
        }
        diff = first_difference(drop_none(row), actual)
        if diff:
            failures.append(f"{inv.id}: {diff}")
    assert not failures, "\n".join(failures[:10])


# ---- number formatting ----------------------------------------------------------------------------------


@pytest.mark.parametrize("row", fixture()["formatting"], ids=lambda r: r["n"])
def test_formatting(row):
    n = float(row["n"])
    assert math.isfinite(n)
    actual = {
        "n": row["n"],
        "money": {c: fmt_money(n, c) for c in ("USD", "EUR", "GBP")},
        "moneyNoCents": fmt_money(n, "USD", no_cents=True),
        "unit": {c: fmt_unit(n, c) for c in ("USD", "EUR", "GBP")},
        "num0": fmt_num(n),
        "num2": fmt_num(n, 2),
        "pct1": fmt_pct(n),
        "pct2": fmt_pct(n, 2),
        "pctUnsigned": fmt_pct(n, 1, signed=False),
        "round2": round2(n),
    }
    assert first_difference(row, actual) is None, first_difference(row, actual)
