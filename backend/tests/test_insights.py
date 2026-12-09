import asyncio

from app.routers.events import version_events

from .test_commands import act, finders, ws


def test_dashboard_metrics_for_the_callers_role(client, clerk, manager, buyer):
    c = client.get("/api/v1/dashboard/metrics", headers=clerk).json()
    m = client.get("/api/v1/dashboard/metrics", headers=manager).json()
    assert set(c) == {"kpis", "exceptionsByType", "resolvedPerDay", "needsAttention", "acceptance", "unreadThreads"}
    assert c["kpis"]["openExceptions"] == 13 and len(c["resolvedPerDay"]) == 14 and c["resolvedPerDay"][-1]["label"] == "Today"
    assert [t["name"] for t in c["exceptionsByType"]] == ["Price variance", "Qty mismatch", "Missing GRN", "Missing PO", "Duplicate"]
    assert m["needsAttention"]["count"] >= c["needsAttention"]["count"]  # a manager also sees what is waiting for a manager
    assert client.get("/api/v1/dashboard/metrics", headers=buyer).status_code == 403
    assert client.get("/api/v1/dashboard/metrics").status_code == 401


def test_numbers_follow_the_stored_data(client, clerk):
    before = client.get("/api/v1/dashboard/metrics", headers=clerk).json()["kpis"]["openExceptions"]
    a, _, _ = finders(ws(client, clerk)["data"])
    act(client, clerk, a, "override", alt="resolve", reason="done")
    after = client.get("/api/v1/dashboard/metrics", headers=clerk).json()
    assert after["kpis"]["openExceptions"] == before - 1 and after["acceptance"]["overridden"] >= 1


def test_exception_queue_is_ranked_and_role_aware(client, clerk, manager):
    q = client.get("/api/v1/exceptions", headers=clerk).json()
    assert [x["rank"] for x in q] == list(range(1, len(q) + 1)) and all(q[i]["priority"] >= q[i + 1]["priority"] for i in range(len(q) - 1))
    assert all(x["invoice"]["status"] in ("Exception", "On hold", "Matched") and "label" in x["action"] for x in q)
    clerk_action = next(x for x in q if x["invoice"].get("escalated") or x["invoice"]["cls"]["requiresManager"])["action"]
    mgr = {x["invoice"]["id"]: x["action"] for x in client.get("/api/v1/exceptions", headers=manager).json()}
    assert clerk_action["disabled"] is True and mgr[next(x["invoice"]["id"] for x in q if x["action"] == clerk_action)]["kind"] == "manager_approve"


def test_weekly_report_and_as_of(client, clerk):
    r = client.get("/api/v1/reports/weekly", headers=clerk).json()
    assert set(r) >= {"savings", "resolution", "topVendors", "totalSavings", "acceptance", "kpis"} and len(r["topVendors"]) <= 5
    later = client.get("/api/v1/dashboard/metrics", params={"asOf": 4102444800000}, headers=clerk).json()  # the year 2100
    assert later["kpis"]["invoicesToday"] == 0 and later["kpis"]["openExceptions"] == 13  # nothing is "today" any more; open work is unchanged


def test_event_stream_emits_the_version_when_it_changes():
    versions, out = iter([1, 1, 2, 2, 2, 3]), []

    async def run():
        async def never():
            return False

        last = {"v": 3}

        def read():
            last["v"] = next(versions, last["v"])
            return last["v"]

        async for chunk in version_events(read, never, interval=0.001, keepalive=0.0005, limit=3):
            out.append(chunk)

    asyncio.run(run())
    versions_seen = [c for c in out if c.startswith("event: version")]
    assert versions_seen == ['event: version\ndata: {"version": 1}\n\n', 'event: version\ndata: {"version": 2}\n\n', 'event: version\ndata: {"version": 3}\n\n']
    assert any(c.startswith(": keepalive") for c in out)  # idle periods keep the connection open


def test_event_stream_over_http_needs_sign_in_and_starts_with_the_version(client, clerk, buyer):
    assert client.get("/api/v1/events").status_code == 401
    v = client.get("/api/v1/workspace/version", headers=clerk).json()["version"]
    for h in (clerk, buyer):
        r = client.get("/api/v1/events?limit=1", headers=h)
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        assert r.text == f'event: version\ndata: {{"version": {v}}}\n\n'


def test_the_invoice_report_tells_the_whole_story(client, clerk, buyer):
    from .test_commands import act

    a, _, _ = finders(ws(client, clerk)["data"])
    act(client, clerk, a, "approve")  # sends the request email
    r = client.get(f"/api/v1/reports/invoices/{a}", headers=clerk)
    assert r.status_code == 200
    rep = r.json()
    assert rep["invoice"]["id"] == a and rep["vendor"]["id"] == rep["invoice"].get("vendorId", rep["vendor"]["id"])
    assert rep["diagnosis"]["exceptionType"] and rep["diagnosis"]["reasoning"] and rep["diagnosis"]["recommendedAction"]
    assert rep["matching"]["lines"] and {"status", "priceOk", "qtyOk"} <= set(rep["matching"]["lines"][0])
    assert rep["communications"] and rep["communications"][0]["messages"][-1]["delivery"]["status"] == "sent"
    assert any(e["action"].startswith("Email sent") for e in rep["auditTrail"]) and rep["auditTrail"] == sorted(rep["auditTrail"], key=lambda x: x["timestamp"])
    assert rep["timeline"] and [e["at"] for e in rep["timeline"]] == sorted(e["at"] for e in rep["timeline"])
    assert rep["resolution"]["status"] == "Exception" and (rep["purchaseOrder"] is None) == (rep["invoice"]["poNo"] is None)  # a "Missing PO" invoice has none
    assert client.get("/api/v1/reports/invoices/INV-0", headers=clerk).status_code == 404
    assert client.get(f"/api/v1/reports/invoices/{a}", headers=buyer).status_code == 403


def test_the_report_lists_the_source_documents_of_a_confirmed_invoice(client, clerk):
    from .test_documents import INVOICE, post, text_pdf, form

    data = ws(client, clerk)["data"]
    po = next(p for p in data["pos"].values() if p["no"] in data["grns"])
    doc = post(client, clerk, "inv.pdf", text_pdf(INVOICE)).json()["id"]
    lines = [{"description": l["description"], "qty": g["qtyReceived"], "unitPrice": l["unitPrice"]} for l in po["lines"] for g in data["grns"][po["no"]]["lines"] if g["description"] == l["description"]]
    inv_id = client.post(f"/api/v1/documents/{doc}/confirmations", json=form(vendorId=po["vendorId"], number="RPT-1", poNo=po["no"], requester=po["requester"], lines=lines), headers=clerk).json()["invoiceId"]
    rep = client.get(f"/api/v1/reports/invoices/{inv_id}", headers=clerk).json()
    ref = next(d for d in rep["sourceDocuments"] if d["id"] == doc)
    assert ref["status"] == "linked" and ref["confirmedBy"] == "Priya Sharma" and ref["extraction"]["methods"] == ["text_layer"] and ref["sha256"]
    assert rep["resolution"]["status"] == "Matched" and any(e["event"] == "received" for e in rep["timeline"])
