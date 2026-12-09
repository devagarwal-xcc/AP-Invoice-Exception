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
    assert r.status_code == 200 and set(r.json()) == {"version"}  # slim: typing must not ship the whole workspace back
    d = ws(client, clerk)["data"]["invoices"][a]["draft"]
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


def test_the_workspace_cannot_be_written_directly(client, clerk, manager):
    """Every change is a command with a real role and an audit trail; there is no whole-state overwrite."""
    data = ws(client, clerk)["data"]
    for h in (clerk, manager):
        assert client.put("/api/v1/workspace", json={"data": data}, headers=h).status_code == 405
        assert client.patch("/api/v1/workspace", json={"data": data}, headers=h).status_code == 405


def test_demo_invoice_flow_and_read_state(client, clerk, buyer, monkeypatch):
    before = ws(client, clerk)["data"]
    r = client.post("/api/v1/demo/invoices", headers=clerk)
    assert r.status_code == 201
    inv = r.json()["invoiceId"]
    assert r.json()["data"]["invoices"][inv]["status"] == "Processing" and len(r.json()["data"]["invoices"]) == len(before["invoices"]) + 1
    p = client.post(f"/api/v1/invoices/{inv}/processings", headers=clerk)
    assert p.status_code == 201 and p.json()["tone"] in ("success", "warning") and p.json()["data"]["invoices"][inv]["status"] != "Processing"
    assert client.post(f"/api/v1/invoices/{inv}/processings", headers=clerk).status_code == 409  # already processed
    assert client.post("/api/v1/invoices/INV-0/processings", headers=clerk).status_code == 404
    assert client.post("/api/v1/demo/invoices", headers=buyer).status_code == 403
    from app.config import settings
    monkeypatch.setattr(settings, "app_env", "production")
    assert client.post("/api/v1/demo/invoices", headers=clerk).status_code == 404  # demo features are off in production

    d = ws(client, clerk)["data"]
    unread = next(t for t in d["threads"] if t.get("unread"))
    assert client.patch(f"/api/v1/threads/{unread['id']}", json={"unread": False}, headers=clerk).json().keys() == {"version"}
    assert not next(t for t in ws(client, clerk)["data"]["threads"] if t["id"] == unread["id"])["unread"]
    assert client.patch(f"/api/v1/threads/{unread['id']}", json={"unread": True}, headers=clerk).status_code == 422
    assert any(not n["read"] for n in d["notifications"])
    n0 = d["notifications"][0]["id"]
    client.post("/api/v1/notifications/reads", json={"ids": [n0]}, headers=clerk)
    after = ws(client, clerk)["data"]["notifications"]
    assert next(n for n in after if n["id"] == n0)["read"] and any(not n["read"] for n in after)
    client.post("/api/v1/notifications/reads", json={}, headers=clerk)
    assert all(n["read"] for n in ws(client, clerk)["data"]["notifications"])


def test_escalations_go_to_a_real_manager_who_can_be_chosen(client, clerk, manager):
    def escalate(inv):
        d = act(client, clerk, inv, "escalate", note="please look").json()
        return d, next(a for a in d["data"]["audit"] if a["invoiceId"] == inv and a["action"] == "Escalated to manager")["reason"]

    a, _, _ = finders(ws(client, clerk)["data"])
    d, reason = escalate(a)
    assert "Assigned to Daniel Weber" not in reason and "Note: please look" in reason  # a note is shown instead
    assert d["toasts"][0]["title"].endswith("escalated to Daniel Weber")  # the longest-standing active manager by default
    other = client.post("/api/v1/users", json={"name": "Maria Lopez", "email": "maria@x.com", "password": "Password1", "role": "manager", "managerCode": "NW-MGR-2026"}).json()
    assert client.put("/api/v1/settings", json={"escalationManager": "Nobody Here"}, headers=manager).status_code == 422
    assert client.put("/api/v1/settings", json={"escalationManager": "Maria Lopez", "label": "Escalation contact"}, headers=manager).status_code == 200
    b = next(i for i in ws(client, clerk)["data"]["invoices"].values() if i["status"] == "Exception" and not i.get("escalated") and i["id"] != a and i.get("draft"))["id"]
    d = client.post(f"/api/v1/invoices/{b}/actions", json={"action": "escalate"}, headers=clerk).json()
    reason = next(x for x in d["data"]["audit"] if x["invoiceId"] == b and x["action"] == "Escalated to manager")["reason"]
    assert reason == "Assigned to Maria Lopez (AP Manager)" and d["toasts"][0]["title"] == f"{b} escalated to Maria Lopez"
    assert any("to Maria Lopez" in f["text"] for f in d["data"]["feed"] if f["kind"] == "escalate")
