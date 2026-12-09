def ws(client, h):
    return client.get("/api/v1/workspace", headers=h).json()


def pick(data, pred):
    return next(i for i in data["invoices"].values() if pred(i))


def act(client, h, inv, action, **body):
    return client.post(f"/api/v1/invoices/{inv}/actions", json={"action": action, **body}, headers=h)


def finders(data):
    a = pick(data, lambda i: i["status"] == "Exception" and i["cls"]["actionKind"] == "send_email" and not i.get("escalated") and i.get("draft") and not i.get("humanLocked"))["id"]
    e = pick(data, lambda i: i["status"] == "Exception" and (i.get("escalated") or i["cls"]["requiresManager"]) and i.get("draft"))["id"]
    d = pick(data, lambda i: i["status"] == "On hold" and i["cls"]["actionKind"] == "confirm_duplicate")["id"]
    return a, e, d


def test_clerk_approves_a_send_and_everything_is_persisted(client, clerk):
    before = ws(client, clerk)
    a, _, _ = finders(before["data"])
    r = act(client, clerk, a, "approve")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["version"] > before["version"] and body["toasts"][0]["tone"] == "success"  # queued, then delivered
    inv = body["data"]["invoices"][a]
    assert inv["awaitingReply"] is True and inv["humanLocked"] is True
    assert any(t["invoiceId"] == a and t["status"] == "Awaiting reply" for t in body["data"]["threads"])
    assert any(x["invoiceId"] == a and x["actor"] == "Priya Sharma" and x["role"] == "Clerk" for x in body["data"]["audit"])
    assert ws(client, clerk)["data"]["invoices"][a]["awaitingReply"] is True  # stored, not just returned
    assert act(client, clerk, a, "approve").status_code == 409  # already awaiting a reply


def test_roles_are_enforced_by_the_server_not_the_ui(client, clerk, manager, buyer):
    _, e, d = finders(ws(client, clerk)["data"])
    r = act(client, clerk, e, "approve")
    assert r.status_code == 403 and "manager" in r.json()["error"].lower()
    assert act(client, clerk, e, "send").status_code == 403
    assert act(client, buyer, e, "approve").status_code == 403
    assert client.post(f"/api/v1/invoices/{e}/actions", json={"action": "approve"}).status_code == 401
    r = act(client, manager, e, "approve")
    assert r.status_code == 201 and r.json()["data"]["invoices"][e]["approval"] == "manager"
    assert r.json()["data"]["invoices"][e]["approvedBy"] == "Daniel Weber"


def test_actor_is_the_signed_in_person_not_a_demo_persona(client):
    new = client.post("/api/v1/users", json={"name": "Maria Lopez", "email": "maria@x.com", "password": "Password1", "role": "manager", "managerCode": "NW-MGR-2026"}).json()
    h = {"Authorization": f"Bearer {new['token']}"}
    _, e, _ = finders(ws(client, h)["data"])
    data = act(client, h, e, "approve").json()["data"]
    assert data["invoices"][e]["approvedBy"] == "Maria Lopez"
    assert any(x["actor"] == "Maria Lopez" and x["role"] == "Manager" for x in data["audit"])
    assert any("Maria approved" in f["text"] for f in data["feed"])


def test_validation_and_unknown_invoice(client, clerk):
    a, _, _ = finders(ws(client, clerk)["data"])
    assert act(client, clerk, "INV-0", "approve").status_code == 404
    assert act(client, clerk, a, "hold").status_code == 422  # reason required
    assert act(client, clerk, a, "hold", reason="  ").status_code == 422
    assert act(client, clerk, a, "override", reason="x").status_code == 422  # alt required
    assert act(client, clerk, a, "pay").status_code == 422  # there is no pay action
    assert client.post("/api/v1/invoices/bulk-actions", json={"action": "approve", "invoiceIds": []}, headers=clerk).status_code == 422


def test_hold_release_reject_override(client, clerk, manager):
    a, _, _ = finders(ws(client, clerk)["data"])
    assert act(client, clerk, a, "hold", reason="call supplier").json()["data"]["invoices"][a]["status"] == "On hold"
    assert act(client, clerk, a, "release").json()["data"]["invoices"][a]["status"] == "Exception"
    assert act(client, clerk, a, "reject", reason="no").json()["data"]["invoices"][a]["manualReview"] is True
    inv = act(client, manager, a, "override", alt="resolve", reason="done").json()["data"]["invoices"][a]
    assert inv["status"] == "Resolved" and inv["resolution"] == "Marked as resolved manually"


def test_duplicate_confirm_and_not_duplicate(client, clerk):
    _, _, d = finders(ws(client, clerk)["data"])
    data = act(client, clerk, d, "approve").json()["data"]
    assert data["invoices"][d]["status"] == "Rejected" and any(t["invoiceId"] == d and t["status"] == "Closed" for t in data["threads"])


def test_bulk_approve_reports_what_it_did(client, manager):
    a, e, d = finders(ws(client, manager)["data"])
    r = client.post("/api/v1/invoices/bulk-actions", json={"action": "approve", "invoiceIds": [a, e, d, "INV-0"]}, headers=manager)
    assert r.status_code == 201 and r.json()["result"]["applied"] == 3 and r.json()["toasts"][0]["title"] == "Approved 3 items"


def test_draft_edit_and_reset(client, clerk):
    a, _, _ = finders(ws(client, clerk)["data"])
    orig = ws(client, clerk)["data"]["invoices"][a]["draft"]["subject"]
    r = client.patch(f"/api/v1/invoices/{a}/draft", json={"subject": "Hello", "body": "World"}, headers=clerk)
    d = r.json()["data"]["invoices"][a]["draft"]
    assert d["subject"] == "Hello" and d["edited"] is True and d["editedBy"] == "Priya Sharma"
    d = client.post(f"/api/v1/invoices/{a}/draft-resets", headers=clerk).json()["data"]["invoices"][a]["draft"]
    assert d["subject"] == orig and d["edited"] is False and "editedBy" not in d
    assert client.patch("/api/v1/invoices/INV-0/draft", json={"subject": "x"}, headers=clerk).status_code == 404


def test_rule_and_template_changes_are_manager_only_and_audited(client, manager, clerk):
    r = client.put("/api/v1/settings", json={"priceTolPct": 3, "label": "Price tolerance"}, headers=manager)
    assert r.status_code == 200 and r.json()["result"]["resolved"] >= 1
    assert any(a["invoiceId"] == "RULES" and a["action"] == "Rule changed: Price tolerance" for a in r.json()["data"]["audit"])
    tpl = {"name": "Price variance query", "subject": "New {{invoice_no}}", "body": "Body {{vendor}}"}
    r = client.put("/api/v1/settings/templates/price", json=tpl, headers=manager)
    assert r.status_code == 200 and r.json()["data"]["settings"]["templates"]["price"]["subject"] == "New {{invoice_no}}"
    assert client.put("/api/v1/settings/templates/price", json=tpl, headers=clerk).status_code == 403
    assert client.put("/api/v1/settings/templates/nope", json=tpl, headers=manager).status_code == 422
    assert client.put("/api/v1/settings/templates/price", json={**tpl, "subject": ""}, headers=manager).status_code == 422


def test_stale_workspace_save_is_refused_so_it_cannot_undo_a_decision(client, clerk):
    loaded = ws(client, clerk)
    a, _, _ = finders(loaded["data"])
    act(client, clerk, a, "hold", reason="r")
    r = client.put("/api/v1/workspace", json={"baseVersion": loaded["version"], "data": loaded["data"]}, headers=clerk)
    assert r.status_code == 409 and r.json()["code"] == "stale"
    assert ws(client, clerk)["data"]["invoices"][a]["status"] == "On hold"  # the decision survived
    fresh = ws(client, clerk)
    assert client.put("/api/v1/workspace", json={"baseVersion": fresh["version"], "data": fresh["data"]}, headers=clerk).status_code == 200
