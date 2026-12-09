"""Phase 4: the read endpoints. Every endpoint, its filters, pagination, errors and role checks, on a database seeded
at the parity clock. Queue and report figures are compared with the TypeScript output (seed_parity.json)."""

from functools import cache

import pytest

from app.engine.policy import amount_usd, status_label
from app.seed.build import build_initial_state
from tests.conftest import NOW
from tests.parity_utils import drop_none, first_difference, load_fixture

BASE = "/api/v1"


@cache
def state():
    return build_initial_state(NOW)


def ts_selectors() -> dict:
    seeds = load_fixture("seed_parity.json")["seeds"]
    return next(s for s in seeds if s["now"] == NOW)["selectors"]


# ---- identity and permissions --------------------------------------------------------------------------------


def test_every_route_but_health_requires_identity(api):
    spec = api.get(f"{BASE}/openapi.json").json()
    checked = 0
    for path, ops in spec["paths"].items():
        if path.endswith("/health"):
            continue
        url = path.replace("{", "").replace("}", "")  # any value: identity is checked before lookups and bodies
        for method in ops:
            r = api.request(method.upper(), url)
            assert r.status_code == 401, (method, path, r.status_code)
            assert r.json()["error"]["code"] == "unauthorized"
            checked += 1
    assert checked > 40


def test_unknown_role_rejected(api):
    r = api.get(f"{BASE}/me", headers={"X-User-Role": "admin"})
    assert r.status_code == 401
    assert "Unknown role" in r.json()["error"]["message"]


@pytest.mark.parametrize(
    ("role", "sections"),
    [
        ("clerk", ["dashboard", "inbox", "upload", "queue", "invoice", "communications", "reports"]),
        ("manager", ["dashboard", "inbox", "upload", "queue", "invoice", "communications", "reports", "settings"]),
        ("requester", ["communications"]),
    ],
)
def test_me(api, role, sections):
    body = api.as_(role).get(f"{BASE}/me").json()
    assert body["role"] == role and body["sections"] == sections
    assert body["name"] == {"clerk": "Priya Sharma", "manager": "Daniel Weber", "requester": "Sophie Martin"}[role]


STAFF_ONLY = [
    "/invoices",
    "/invoices/INV-2207",
    "/queue",
    "/vendors",
    "/vendors/acme",
    "/purchase-orders",
    "/purchase-orders/PO-7741",
    "/purchase-orders/PO-7741/goods-receipt",
    "/goods-receipts",
    "/documents",
    "/documents/DOC-0001",
    "/audit-entries",
    "/feed",
    "/notifications",
    "/settings",
    "/catalog",
    "/reports/dashboard",
    "/reports/overview",
]


@pytest.mark.parametrize("path", STAFF_ONLY)
def test_requester_cannot_read_ap_workspace(api, path):
    r = api.as_("requester").get(BASE + path)
    assert r.status_code == 403, path
    assert r.json()["error"] == {
        "code": "forbidden",
        "message": "Requester (view only) (Sophie Martin) cannot access this resource",
    }


@pytest.mark.parametrize("path", STAFF_ONLY)
def test_clerk_and_manager_can_read_ap_workspace(api, path):
    for role in ("clerk", "manager"):
        assert api.as_(role).get(BASE + path).status_code == 200, (role, path)


# ---- invoices ------------------------------------------------------------------------------------------------


def _all(api, params="") -> list[dict]:
    out, offset = [], 0
    while True:
        page = api.as_("clerk").get(f"{BASE}/invoices?limit=7&offset={offset}{params}").json()
        out += page["items"]
        offset += 7
        if offset >= page["total"]:
            return out


def test_invoice_list_defaults(api):
    page = api.as_("clerk").get(f"{BASE}/invoices").json()
    assert page["total"] == 50 and page["limit"] == 50 and page["offset"] == 0
    assert [i["id"] for i in page["items"][:3]] == ["INV-2229", "INV-2228", "INV-2227"]  # newest first


def test_invoice_pagination_covers_everything_once(api):
    ids = [i["id"] for i in _all(api)]
    assert len(ids) == 50 and len(set(ids)) == 50


def test_invoice_summaries_match_the_engine(api):
    s = state()
    for item in _all(api):
        inv = s.invoices[item["id"]]
        assert item["statusLabel"] == status_label(inv)
        assert item["amountUSD"] == pytest.approx(amount_usd(inv))
        assert item["vendorName"] == s.vendors[inv.vendor_id].name
        assert item["status"] == inv.status and item["exceptionType"] == inv.exception_type
        assert item["confidence"] == (inv.cls.confidence if inv.cls else None)


def test_invoice_filters(api):
    s = state()
    clerk = api.as_("clerk")
    exc = clerk.get(f"{BASE}/invoices?status=Exception").json()
    assert exc["total"] == sum(1 for i in s.invoices.values() if i.status == "Exception")
    both = clerk.get(f"{BASE}/invoices?status=Exception&status=On hold").json()
    assert both["total"] == sum(1 for i in s.invoices.values() if i.status in ("Exception", "On hold"))
    acme = clerk.get(f"{BASE}/invoices?vendorId=acme").json()
    assert {i["vendorId"] for i in acme["items"]} == {"acme"} and acme["total"] == 2
    dup = clerk.get(f"{BASE}/invoices?exceptionType=Duplicate").json()
    assert {i["id"] for i in dup["items"]} == {i.id for i in s.invoices.values() if i.exception_type == "Duplicate"}
    ref = clerk.get(f"{BASE}/invoices?q=bhf-10233").json()
    assert sorted(i["id"] for i in ref["items"]) == ["INV-2183", "INV-2191"]
    by_vendor_name = clerk.get(f"{BASE}/invoices?q=Helios").json()
    assert {i["vendorId"] for i in by_vendor_name["items"]} == {"helios"}
    big = clerk.get(f"{BASE}/invoices?minAmountUsd=5000").json()
    assert {i["id"] for i in big["items"]} == {i.id for i in s.invoices.values() if amount_usd(i) >= 5000}
    band = clerk.get(f"{BASE}/invoices?minAmountUsd=1000&maxAmountUsd=2000").json()
    assert all(1000 <= i["amountUSD"] <= 2000 for i in band["items"]) and band["total"] > 0


def test_invoice_date_filter(api):
    from datetime import date, datetime

    from app.services.invoices import _local_day_start

    day = datetime.fromtimestamp(NOW / 1000).date()
    r = api.as_("clerk").get(f"{BASE}/invoices?receivedFrom={day.isoformat()}&receivedTo={day.isoformat()}").json()
    start = _local_day_start(date.fromisoformat(day.isoformat()))
    expected = {i.id for i in state().invoices.values() if start <= i.received_at < start + 86_400_000}
    assert {i["id"] for i in r["items"]} == expected and expected


def test_invoice_sorting(api):
    by_amount = _all(api, "&sort=-amount")
    amounts = [i["amountUSD"] for i in by_amount]
    assert amounts == sorted(amounts, reverse=True)
    by_vendor = _all(api, "&sort=vendor")
    names = [i["vendorName"] for i in by_vendor]
    assert names == sorted(names)


def test_invoice_list_rejects_bad_input(api):
    clerk = api.as_("clerk")
    assert clerk.get(f"{BASE}/invoices?status=Paid").status_code == 422
    assert clerk.get(f"{BASE}/invoices?sort=total").status_code == 422
    assert clerk.get(f"{BASE}/invoices?limit=0").status_code == 422
    r = clerk.get(f"{BASE}/invoices?minAmountUsd=10&maxAmountUsd=5")
    assert r.status_code == 400 and r.json()["error"]["code"] == "bad_request"
    assert clerk.get(f"{BASE}/invoices?receivedFrom=2026-12-08&receivedTo=2026-12-01").status_code == 400


def test_invoice_detail(api):
    d = api.as_("clerk").get(f"{BASE}/invoices/INV-2207").json()
    assert d["invoice"]["id"] == "INV-2207" and d["invoice"]["cls"]["exceptionType"] == "Price variance"
    assert d["vendor"]["id"] == "acme"
    assert d["purchaseOrder"]["no"] == d["invoice"]["poNo"]
    assert d["goodsReceipt"]["poNo"] == d["invoice"]["poNo"]
    assert d["primaryAction"] == {"kind": "send_email", "label": "Approve", "disabled": False, "tooltip": None}
    assert d["summary"]["statusLabel"] == "Exception"
    expected_audit = [a.action for a in state().audit if a.invoice_id == "INV-2207"]
    assert [a["action"] for a in d["auditEntries"]] == expected_audit


def test_invoice_detail_action_depends_on_role(api):
    clerk = api.as_("clerk").get(f"{BASE}/invoices/INV-2215").json()["primaryAction"]
    manager = api.as_("manager").get(f"{BASE}/invoices/INV-2215").json()["primaryAction"]
    assert clerk["label"] == "Requires manager approval" and clerk["disabled"] is True
    assert manager == {
        "kind": "manager_approve",
        "label": "Approve",
        "disabled": False,
        "tooltip": "Approve for payment release as AP Manager",
    }


def test_invoice_detail_duplicate_and_threads(api):
    dup = api.as_("clerk").get(f"{BASE}/invoices/INV-2210").json()
    assert dup["duplicateOfInvoice"]["id"] == "INV-2198"
    credit = api.as_("clerk").get(f"{BASE}/invoices/INV-2186").json()
    assert credit["invoice"]["creditNote"]["no"] == "CN-0897"
    assert [t["status"] for t in credit["threads"]] == ["Replied"]
    no_po = api.as_("clerk").get(f"{BASE}/invoices/INV-2204").json()
    assert no_po["purchaseOrder"] is None and no_po["goodsReceipt"] is None


def test_invoice_not_found(api):
    r = api.as_("clerk").get(f"{BASE}/invoices/INV-9999")
    assert r.status_code == 404
    assert r.json() == {"error": {"code": "not_found", "message": "Invoice INV-9999 not found"}}


# ---- queue (compared with the TypeScript selectors) ----------------------------------------------------------


@pytest.mark.parametrize("role", ["clerk", "manager"])
def test_queue_matches_typescript(api, role):
    body = api.as_(role).get(f"{BASE}/queue").json()
    expected = ts_selectors()["queue"][role]
    actual = [
        {"id": q["invoice"]["id"], "priority": q["priority"], "rank": q["rank"], "action": q["action"]}
        for q in body["items"]
    ]
    assert first_difference(drop_none(expected), drop_none(actual)) is None
    assert body["counts"]["all"] == len(expected)


def test_queue_filter_by_type(api):
    body = api.as_("clerk").get(f"{BASE}/queue?exceptionType=Price variance").json()
    assert body["items"] and {q["invoice"]["exceptionType"] for q in body["items"]} == {"Price variance"}
    assert [q["rank"] for q in body["items"]] == list(range(1, len(body["items"]) + 1))
    assert body["counts"]["Price variance"] == len(body["items"])
    assert body["items"][0]["reasoningSteps"]


# ---- dashboard and reports (compared with the TypeScript selectors) -----------------------------------------


@pytest.mark.parametrize("role", ["clerk", "manager"])
def test_dashboard_matches_typescript(api, role):
    body = api.as_(role).get(f"{BASE}/reports/dashboard").json()
    ts = ts_selectors()
    assert first_difference(ts["kpis"], body["kpis"]) is None
    assert first_difference(ts["needsAttention"][role], body["needsAttention"]) is None
    assert body["exceptionsByType"] == ts["exceptionsByType"]
    assert body["resolvedPerDay"] == ts["resolvedPerDay"]
    assert body["unreadThreads"] == ts["unreadThreads"]
    assert len(body["recentActivity"]) == 16
    assert body["yesterday"] == drop_none(state().yesterday.to_json())


def test_reports_match_typescript(api):
    body = api.as_("manager").get(f"{BASE}/reports/overview").json()
    ts = ts_selectors()
    weekly = ts["weeklyReports"]
    for key in ("savings", "resolution", "topVendors", "totalSavings"):
        assert first_difference(weekly[key], body[key]) is None, key
    assert first_difference(ts["acceptance"], body["acceptance"]) is None


# ---- suppliers, purchase orders, goods receipts ---------------------------------------------------------------


def test_vendors(api):
    clerk = api.as_("clerk")
    vendors = clerk.get(f"{BASE}/vendors").json()
    assert len(vendors) == 12 and [v["name"] for v in vendors] == sorted(v["name"] for v in vendors)
    assert clerk.get(f"{BASE}/vendors/acme").json()["refPrefix"] == "AF-"
    assert clerk.get(f"{BASE}/vendors/nope").status_code == 404


def test_purchase_orders(api):
    clerk = api.as_("clerk")
    page = clerk.get(f"{BASE}/purchase-orders?limit=200").json()
    assert page["total"] == len(state().pos) == 46
    helios = clerk.get(f"{BASE}/purchase-orders?vendorId=helios").json()
    assert helios["total"] == sum(1 for p in state().pos.values() if p.vendor_id == "helios")
    po_no = state().invoices["INV-2207"].po_no
    po = clerk.get(f"{BASE}/purchase-orders/{po_no}").json()
    assert po["lines"][0] == {"description": "M8 hex bolts", "qty": 500, "unitPrice": 4.0}
    grn = clerk.get(f"{BASE}/purchase-orders/{po_no}/goods-receipt").json()
    assert grn["poNo"] == po_no and grn["lines"]
    missing_grn = state().invoices["INV-2209"].po_no  # F3: no goods receipt yet
    r = clerk.get(f"{BASE}/purchase-orders/{missing_grn}/goods-receipt")
    assert r.status_code == 404 and "No goods receipt" in r.json()["error"]["message"]


def test_goods_receipts_and_waiting(api):
    clerk = api.as_("clerk")
    assert clerk.get(f"{BASE}/goods-receipts?limit=200").json()["total"] == len(state().grns)
    waiting = clerk.get(f"{BASE}/goods-receipts?waiting=true").json()
    assert [g["poNo"] for g in waiting["items"]] == ["PO-8106"]  # GRN-8506 arrived before its PO
    assert clerk.get(f"{BASE}/purchase-orders/PO-8106").status_code == 404


# ---- communications ---------------------------------------------------------------------------------------------


def test_threads_for_staff(api):
    clerk = api.as_("clerk")
    threads = clerk.get(f"{BASE}/threads").json()
    assert len(threads) == len(state().threads) == 7
    last = [t["messages"][-1]["ts"] for t in threads]
    assert last == sorted(last, reverse=True)
    one = clerk.get(f"{BASE}/threads?invoiceId=INV-2189").json()
    assert len(one) == 1 and one[0]["status"] == "Follow-up sent"
    assert clerk.get(f"{BASE}/threads?status=Closed").json()[0]["invoiceId"] == "INV-2191"
    assert clerk.get(f"{BASE}/threads/{one[0]['id']}").json()["id"] == one[0]["id"]
    assert clerk.get(f"{BASE}/threads/th-nope").status_code == 404


def test_requester_sees_only_her_threads(api):
    sophie = api.as_("requester")
    mine = sophie.get(f"{BASE}/threads").json()
    assert {t["invoiceId"] for t in mine} == {"INV-2202", "INV-2216"}
    assert all(t["counterpartName"] == "Sophie Martin" for t in mine)
    marcus = api.as_("clerk").get(f"{BASE}/threads?invoiceId=INV-2217").json()[0]
    assert sophie.get(f"{BASE}/threads/{marcus['id']}").status_code == 404


def test_my_requests_has_no_prices(api):
    r = api.as_("requester").get(f"{BASE}/my-requests")
    assert r.status_code == 200
    requests = {x["invoiceId"]: x for x in r.json()}
    assert set(requests) == {"INV-2202", "INV-2216"}
    assert requests["INV-2216"]["status"] == "Action needed" and requests["INV-2216"]["needsAnswer"] is True
    assert requests["INV-2202"]["status"] == "Answered" and requests["INV-2202"]["needsAnswer"] is False
    assert requests["INV-2202"]["items"][0] == {"description": "Cut-resistant gloves A4", "qty": 300}
    s = state()
    assert requests["INV-2216"]["vendorRef"] == s.invoices["INV-2216"].vendor_ref
    assert requests["INV-2216"]["invoiceDate"] == s.invoices["INV-2216"].invoice_date
    for x in requests.values():
        for key in ("unitPrice", "total", "subtotal", "amountUSD"):
            assert key not in str(x["items"]) and key not in x
    assert api.as_("clerk").get(f"{BASE}/my-requests").status_code == 403


# ---- documents, audit, feed, notifications, settings, catalog ------------------------------------------------------


def test_documents(api):
    clerk = api.as_("clerk")
    docs = clerk.get(f"{BASE}/documents").json()
    assert [d["id"] for d in docs] == ["DOC-0002", "DOC-0001"]
    assert [d["id"] for d in clerk.get(f"{BASE}/documents?status=waiting").json()] == ["DOC-0001"]
    assert [d["id"] for d in clerk.get(f"{BASE}/documents?type=invoice").json()] == ["DOC-0002"]
    one = clerk.get(f"{BASE}/documents/DOC-0001").json()
    assert one["extraction"]["fields"]["number"] == "GRN-8506" and one["note"] == "Waiting for PO-8106"
    assert clerk.get(f"{BASE}/documents/DOC-9999").status_code == 404


def test_audit_entries(api):
    clerk = api.as_("clerk")
    page = clerk.get(f"{BASE}/audit-entries?limit=500").json()
    assert page["total"] == len(state().audit)
    stamps = [a["timestamp"] for a in page["items"]]
    assert stamps == sorted(stamps, reverse=True)
    one = clerk.get(f"{BASE}/audit-entries?subjectId=INV-2188").json()
    assert {a["actor"] for a in one["items"]} >= {"Daniel Weber"}
    assert any(a["outcome"] == "overridden" for a in one["items"])
    docs = clerk.get(f"{BASE}/audit-entries?subjectId=DOC-0001").json()
    assert docs["total"] == 2
    managers = clerk.get(f"{BASE}/audit-entries?role=Manager&limit=500").json()
    assert managers["items"] and {a["role"] for a in managers["items"]} == {"Manager"}
    p1 = clerk.get(f"{BASE}/audit-entries?limit=10").json()["items"]
    p2 = clerk.get(f"{BASE}/audit-entries?limit=10&offset=10").json()["items"]
    assert not {a["id"] for a in p1} & {a["id"] for a in p2}


def test_feed_and_notifications(api):
    clerk = api.as_("clerk")
    feed = clerk.get(f"{BASE}/feed").json()
    assert len(feed) == 16 and [f["ts"] for f in feed] == sorted((f["ts"] for f in feed), reverse=True)
    assert len(clerk.get(f"{BASE}/feed?limit=3").json()) == 3
    notes = clerk.get(f"{BASE}/notifications").json()
    assert len(notes) == len(state().notifications)
    unread = clerk.get(f"{BASE}/notifications?unread=true").json()
    assert all(not n["read"] for n in unread) and len(unread) == sum(1 for n in state().notifications if not n.read)


def test_settings_and_catalog(api):
    clerk = api.as_("clerk")
    s = clerk.get(f"{BASE}/settings").json()
    assert s["priceTolPct"] == 2 and s["managerThreshold"] == 5000 and s["autonomy"] == "auto"
    assert list(s["templates"]) == ["price", "qty", "grn", "po", "duplicate"]
    c = clerk.get(f"{BASE}/catalog").json()
    assert c["vendorMeta"]["acme"] == {"tax": 0.19, "terms": "2/10 Net 30", "requester": "Sophie Martin"}
    assert [t["v"] for t in c["newInvoiceTemplates"]] == ["brightline", "meridian", "summit", "blueharbor", "atlas"]


def test_agent_action_text():
    from app.engine.policy import agent_action_text

    s = state()
    assert agent_action_text(s.invoices["INV-2228"]) == "Reading invoice…"
    assert agent_action_text(s.invoices["INV-2186"]) == "Credit note CN-0897 recorded"
    assert agent_action_text(s.invoices["INV-2191"]) == "Duplicate of INV-2183 rejected"
    assert agent_action_text(s.invoices["INV-2210"]) == "Held: duplicate of INV-2198?"
    assert agent_action_text(s.invoices["INV-2200"]) == "Held by Priya"
    assert agent_action_text(s.invoices["INV-2194"]) == "Query sent · awaiting reply"
