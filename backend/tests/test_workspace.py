from .test_commands import act, finders


def test_workspace_read_and_version(client, clerk):
    w = client.get("/api/v1/workspace", headers=clerk).json()
    assert len(w["data"]["invoices"]) == 50 and w["seededAt"] and w["updatedAt"]
    assert client.get("/api/v1/workspace/version", headers=clerk).json()["version"] == w["version"]
    assert client.get("/api/v1/workspace").status_code == 401


def test_reset_restores_the_seed(client, clerk):
    w = client.get("/api/v1/workspace", headers=clerk).json()
    a, _, _ = finders(w["data"])
    act(client, clerk, a, "hold", reason="r")
    assert client.get("/api/v1/workspace", headers=clerk).json()["data"]["invoices"][a]["status"] == "On hold"
    r = client.post("/api/v1/workspace/resets", headers=clerk)
    assert r.status_code == 201 and r.json()["data"]["invoices"][a]["status"] == "Exception"
    assert r.json()["version"] > w["version"]


def test_a_requester_sees_only_their_own_requests(client, clerk, buyer):
    full = client.get("/api/v1/workspace", headers=clerk).json()["data"]
    mine = client.get("/api/v1/workspace", headers=buyer).json()["data"]
    assert set(mine) == set(full)  # same shape, so the UI does not break
    assert mine["threads"] and all(t["counterpartEmail"] == "sophie.martin@northwind-mfg.com" for t in mine["threads"])
    assert set(mine["invoices"]) == {t["invoiceId"] for t in mine["threads"]} and len(mine["invoices"]) < len(full["invoices"])
    assert {i["vendorId"] for i in mine["invoices"].values()} >= set(mine["vendors"]) and len(mine["vendors"]) < len(full["vendors"])
    assert mine["notifications"] == [] and mine["feed"] == [] and mine["documents"] == [] and mine["pos"] == {} and mine["grns"] == {}
    assert all(a["role"] == "Requester" for a in mine["audit"])
