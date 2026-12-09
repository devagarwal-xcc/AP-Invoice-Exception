def test_health_is_public(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["invoices"] == 50


def test_protected_routes_need_token(client):
    for path in ("/api/v1/workspace", "/api/v1/invoices", "/api/v1/users/me"):
        r = client.get(path)
        assert r.status_code == 401 and r.json()["error"] == "Sign in required"


def test_login_me_logout(client):
    r = client.post("/api/v1/sessions", json={"email": "Priya.Sharma@northwind-mfg.com", "password": "Clerk@123"})
    assert r.status_code == 201
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    assert client.get("/api/v1/users/me", headers=h).json()["user"]["role"] == "clerk"
    assert client.delete("/api/v1/sessions/current", headers=h).status_code == 204
    assert client.get("/api/v1/users/me", headers=h).status_code == 401


def test_bad_password(client):
    r = client.post("/api/v1/sessions", json={"email": "priya.sharma@northwind-mfg.com", "password": "nope"})
    assert r.status_code == 401 and r.json()["error"] == "Incorrect email or password"


def test_signup_rules(client, manager):
    body = {"name": "New Buyer", "email": "buyer1@x.com", "password": "Password1", "role": "requester"}
    r = client.post("/api/v1/users", json=body)
    assert r.status_code == 201 and r.json()["token"]
    assert client.post("/api/v1/users", json=body).status_code == 409
    assert client.post("/api/v1/users", json={**body, "email": "m@x.com", "role": "manager"}).status_code == 403
    assert client.post("/api/v1/users", json={**body, "email": "m@x.com", "role": "manager", "managerCode": "NW-MGR-2026"}).status_code == 201
    r = client.post("/api/v1/users", json={**body, "email": "bad", "password": "short"})
    assert r.status_code == 422 and "error" in r.json()


def test_clerk_approval_flow(client, manager, buyer):
    body = {"name": "Clerk Two", "email": "clerk2@x.com", "password": "Password1", "role": "clerk"}
    r = client.post("/api/v1/users", json=body)
    assert r.status_code == 201 and r.json()["token"] is None and r.json()["user"]["status"] == "pending"
    uid = r.json()["user"]["id"]
    r = client.post("/api/v1/sessions", json={"email": "clerk2@x.com", "password": "Password1"})
    assert r.status_code == 403 and r.json()["code"] == "pending"

    assert client.get("/api/v1/users", headers=buyer).status_code == 403
    assert any(u["id"] == uid for u in client.get("/api/v1/users", headers=manager).json())
    assert client.patch(f"/api/v1/users/{uid}", json={"status": "active"}, headers=buyer).status_code == 403
    r = client.patch(f"/api/v1/users/{uid}", json={"status": "active"}, headers=manager)
    assert r.status_code == 200 and r.json()["decidedBy"] == "Daniel Weber"
    assert client.post("/api/v1/sessions", json={"email": "clerk2@x.com", "password": "Password1"}).status_code == 201
    assert client.patch(f"/api/v1/users/{uid}", json={"status": "rejected"}, headers=manager).status_code == 200
    assert client.post("/api/v1/sessions", json={"email": "clerk2@x.com", "password": "Password1"}).json()["code"] == "rejected"


def test_lockout_after_repeated_failures(client):
    bad = {"email": "priya.sharma@northwind-mfg.com", "password": "wrong"}
    for _ in range(5):
        assert client.post("/api/v1/sessions", json=bad).status_code == 401
    r = client.post("/api/v1/sessions", json=bad)
    assert r.status_code == 429 and r.json()["code"] == "locked" and int(r.headers["Retry-After"]) > 0
    # even the right password is refused while locked; another account is unaffected
    assert client.post("/api/v1/sessions", json={**bad, "password": "Clerk@123"}).status_code == 429
    assert client.post("/api/v1/sessions", json={"email": "sophie.martin@northwind-mfg.com", "password": "Buyer@123"}).status_code == 201


def test_success_resets_failure_count(client):
    ok = {"email": "priya.sharma@northwind-mfg.com", "password": "Clerk@123"}
    for _ in range(4):
        client.post("/api/v1/sessions", json={**ok, "password": "x"})
    assert client.post("/api/v1/sessions", json=ok).status_code == 201
    for _ in range(4):
        assert client.post("/api/v1/sessions", json={**ok, "password": "x"}).status_code == 401


def test_expired_session_is_rejected(client, clerk):
    from app.db import SessionLocal
    from app.models import AuthSession

    with SessionLocal() as db:
        for s in db.query(AuthSession).all():
            s.expires_at = "2000-01-01T00:00:00.000Z"
        db.commit()
    assert client.get("/api/v1/users/me", headers=clerk).status_code == 401


def test_revoking_a_clerk_ends_sessions_and_is_audited(client, manager, clerk):
    uid = client.get("/api/v1/users/me", headers=clerk).json()["user"]["id"]
    r = client.patch(f"/api/v1/users/{uid}", json={"status": "rejected"}, headers=manager)
    assert r.status_code == 200
    assert client.get("/api/v1/users/me", headers=clerk).status_code == 401  # session ended
    assert client.post("/api/v1/sessions", json={"email": "priya.sharma@northwind-mfg.com", "password": "Clerk@123"}).json()["code"] == "rejected"
    client.patch(f"/api/v1/users/{uid}", json={"status": "active"}, headers=manager)  # re-approve
    assert client.post("/api/v1/sessions", json={"email": "priya.sharma@northwind-mfg.com", "password": "Clerk@123"}).status_code == 201
    log = client.get("/api/v1/audit-log", headers=manager).json()
    assert [e["action"] for e in log if e["entityId"] == uid][:2] == ["approve", "revoke"]
    assert all(e["actor"] == "Daniel Weber" for e in log if e["action"] in ("approve", "revoke"))


def test_audit_log_is_manager_only_and_records_signups(client, clerk, buyer, manager):
    assert client.get("/api/v1/audit-log", headers=clerk).status_code == 403
    assert client.get("/api/v1/audit-log", headers=buyer).status_code == 403
    client.post("/api/v1/users", json={"name": "Z", "email": "z@x.com", "password": "Password1", "role": "requester"})
    log = client.get("/api/v1/audit-log?action=signup", headers=manager).json()
    assert any(e["detail"].startswith("requester") for e in log)


def test_requester_sees_only_communication(client, buyer, clerk):
    for path in ("/api/v1/invoices", "/api/v1/vendors", "/api/v1/purchase-orders", "/api/v1/goods-receipts", "/api/v1/audit-entries", "/api/v1/settings", "/api/v1/catalog"):
        assert client.get(path, headers=buyer).status_code == 403, path
        assert client.get(path, headers=clerk).status_code == 200, path
    assert client.get("/api/v1/threads", headers=buyer).status_code == 200
    assert client.post("/api/v1/workspace/resets", headers=buyer).status_code == 403
    assert client.get("/api/v1/documents/DOC-0001/file", headers=buyer).status_code == 403
