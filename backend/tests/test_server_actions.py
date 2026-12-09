def put_settings(client, headers, **patch):
    return client.put("/api/v1/settings", json=patch, headers=headers)


def test_manager_changes_rules_and_open_invoices_are_reevaluated(client, manager, clerk):
    before = client.get("/api/v1/workspace", headers=clerk).json()
    r = put_settings(client, manager, priceTolPct=3)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["settings"]["priceTolPct"] == 3 and "INV-2219" in body["result"]["changedIds"] and body["result"]["resolved"] >= 1
    after = client.get("/api/v1/workspace", headers=clerk).json()
    assert after["version"] == before["version"] + 1
    inv = after["data"]["invoices"]["INV-2219"]
    assert inv["status"] != "Exception"
    assert any(a["invoiceId"] == "INV-2219" and a["action"].startswith("Re-classified") and "Rules changed by Daniel Weber" in a["reason"] for a in after["data"]["audit"])
    assert after["data"]["feed"][0]["kind"] == "rules"


def test_settings_patch_is_partial_and_validated(client, manager):
    keep = client.get("/api/v1/settings", headers=manager).json()
    r = put_settings(client, manager, autonomy="suggest", templates={"price": {"subject": "Hello {{invoice_no}}"}})
    s = r.json()["settings"]
    assert s["autonomy"] == "suggest" and s["priceTolPct"] == keep["priceTolPct"] and s["templates"]["price"]["subject"] == "Hello {{invoice_no}}"
    assert s["templates"]["price"]["body"] == keep["templates"]["price"]["body"]
    for bad in ({"priceTolPct": -1}, {"priceTolPct": 101}, {"dupSensitivity": "Max"}, {"autonomy": "yolo"}, {"followUpHours": 0}, {"templates": {"nope": {}}}):
        assert put_settings(client, manager, **bad).status_code == 422, bad


def test_only_a_manager_can_edit_settings_by_any_route(client, clerk, buyer, manager):
    assert put_settings(client, clerk, priceTolPct=9).status_code == 403
    assert put_settings(client, buyer, priceTolPct=9).status_code == 403
    assert client.put("/api/v1/settings", json={"priceTolPct": 9}).status_code == 401
    ws = client.get("/api/v1/workspace", headers=clerk).json()
    # a clerk saving the workspace unchanged is fine; changing Settings through it is not
    assert client.put("/api/v1/workspace", json={"data": ws["data"]}, headers=clerk).status_code == 200
    ws["data"]["settings"]["priceTolPct"] = 50
    assert client.put("/api/v1/workspace", json={"data": ws["data"]}, headers=clerk).status_code == 403
    assert client.put("/api/v1/workspace", json={"data": ws["data"]}, headers=buyer).status_code == 403
    assert client.put("/api/v1/workspace", json={"data": ws["data"]}, headers=manager).status_code == 200
    assert client.get("/api/v1/settings", headers=clerk).json()["priceTolPct"] == 50


def test_assistant_answers_from_stored_data(client, clerk, manager):
    r = client.get("/api/v1/assistant/query", params={"q": "status of INV-2209"}, headers=clerk)
    assert r.status_code == 200 and r.json()["invoiceId"] == "INV-2209" and r.json()["facts"][0]["label"] == "Status"
    assert client.get("/api/v1/assistant/query", params={"q": "PO-7766"}, headers=manager).json()["invoiceId"] == "INV-2207"
    assert "could not find" in client.get("/api/v1/assistant/query", params={"q": "INV-9999"}, headers=clerk).json()["text"]
    assert "open" in client.get("/api/v1/assistant/query", params={"q": "which invoices are open?"}, headers=clerk).json()["text"]


def test_assistant_is_staff_only_and_read_only(client, buyer):
    assert client.get("/api/v1/assistant/query", params={"q": "INV-2209"}, headers=buyer).status_code == 403
    assert client.get("/api/v1/assistant/query", params={"q": "INV-2209"}).status_code == 401
    assert client.get("/api/v1/assistant/query", params={"q": ""}, headers=buyer).status_code in (403, 422)
    assert client.post("/api/v1/assistant/query", params={"q": "x"}).status_code in (401, 405)


def test_assistant_changes_nothing(client, clerk):
    v = client.get("/api/v1/workspace/version", headers=clerk).json()["version"]
    client.get("/api/v1/assistant/query", params={"q": "status of INV-2207"}, headers=clerk)
    assert client.get("/api/v1/workspace/version", headers=clerk).json()["version"] == v
