def test_workspace_roundtrip_and_version(client, clerk):
    ws = client.get("/api/v1/workspace", headers=clerk).json()
    v = ws["version"]
    assert len(ws["data"]["invoices"]) == 50
    assert client.get("/api/v1/workspace/version", headers=clerk).json()["version"] == v

    ws["data"]["feed"] = [{"id": "x", "ts": 1, "kind": "auto", "text": "touched", "actor": "Agent"}]
    r = client.put("/api/v1/workspace", json={"baseVersion": v, "data": ws["data"]}, headers=clerk)
    assert r.status_code == 200 and r.json()["version"] == v + 1
    assert client.get("/api/v1/workspace", headers=clerk).json()["data"]["feed"][0]["text"] == "touched"


def test_workspace_rejects_bad_body(client, clerk):
    r = client.put("/api/v1/workspace", json={"data": {"invoices": {}}}, headers=clerk)
    assert r.status_code == 422 and "missing" in r.json()["error"]
    assert client.put("/api/v1/workspace", json={}, headers=clerk).status_code == 422


def test_reset_creates_fresh_seed(client, clerk):
    ws = client.get("/api/v1/workspace", headers=clerk).json()
    ws["data"]["invoices"] = {}
    client.put("/api/v1/workspace", json={"data": ws["data"]}, headers=clerk)
    r = client.post("/api/v1/workspace/resets", headers=clerk)
    assert r.status_code == 201 and len(r.json()["data"]["invoices"]) == 50
    assert r.json()["version"] > ws["version"]
