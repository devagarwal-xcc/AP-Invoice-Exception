def test_collections(client, clerk):
    buyer = clerk
    assert len(client.get("/api/v1/vendors", headers=buyer).json()) == 12
    assert client.get("/api/v1/vendors/acme", headers=buyer).json()["id"] == "acme"
    assert client.get("/api/v1/vendors/nope", headers=buyer).status_code == 404
    assert client.get("/api/v1/purchase-orders/PO-7741", headers=buyer).json()["no"] == "PO-7741"
    assert client.get("/api/v1/goods-receipts", headers=buyer).status_code == 200
    assert client.get("/api/v1/settings", headers=buyer).status_code == 200
    assert client.get("/api/v1/catalog", headers=buyer).status_code == 200


def test_invoices_filter_and_detail(client, clerk):
    allinv = client.get("/api/v1/invoices", headers=clerk).json()
    assert len(allinv) == 50
    ex = client.get("/api/v1/invoices?status=exception", headers=clerk).json()
    assert ex and all(i["status"] == "Exception" for i in ex)
    one = client.get(f"/api/v1/invoices/{allinv[0]['id']}", headers=clerk).json()
    assert one["invoice"]["id"] == allinv[0]["id"] and "audit" in one and "threads" in one
    assert client.get("/api/v1/invoices/INV-0", headers=clerk).status_code == 404
    audit = client.get(f"/api/v1/audit-entries?invoiceId={allinv[0]['id']}", headers=clerk).json()
    assert all(a["invoiceId"] == allinv[0]["id"] for a in audit)


def test_unknown_route_has_error_body(client, clerk):
    r = client.get("/api/v1/nope", headers=clerk)
    assert r.status_code == 404 and "error" in r.json()
