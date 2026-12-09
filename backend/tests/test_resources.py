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


def test_invoice_list_is_paged_with_a_total(client, clerk):
    page1 = client.get("/api/v1/invoices?limit=20", headers=clerk)
    assert len(page1.json()) == 20 and page1.headers["x-total-count"] == "50"
    page3 = client.get("/api/v1/invoices?limit=20&offset=40", headers=clerk)
    assert len(page3.json()) == 10 and page3.headers["x-total-count"] == "50"
    ids = [i["id"] for p in ("limit=20", "limit=20&offset=20", "limit=20&offset=40") for i in client.get(f"/api/v1/invoices?{p}", headers=clerk).json()]
    assert len(ids) == len(set(ids)) == 50  # pages do not overlap or skip
    received = [i["receivedAt"] for i in client.get("/api/v1/invoices?limit=50", headers=clerk).json()]
    assert received == sorted(received, reverse=True)  # newest first
    ex = client.get("/api/v1/invoices?status=exception&limit=5", headers=clerk)
    assert len(ex.json()) == 5 and int(ex.headers["x-total-count"]) > 5 and all(i["status"] == "Exception" for i in ex.json())
    assert client.get("/api/v1/invoices?limit=0", headers=clerk).status_code == 422 and client.get("/api/v1/invoices?limit=5000", headers=clerk).status_code == 422
    assert len(client.get("/api/v1/invoices", headers=clerk).json()) == 50  # the default page (100) covers the demo data
