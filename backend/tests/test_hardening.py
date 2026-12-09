from types import SimpleNamespace

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import ratelimit
from app.config import settings
from app.hardening import validate_production
from app.main import app
from app.routers import auth as auth_router
from app.seeding import ensure_seeded
from app.db import SessionLocal
from app.models import User

from .test_documents import INVOICE, post, text_pdf


def test_every_response_carries_a_request_id_and_security_headers(client):
    r = client.get("/api/health")
    assert len(r.headers["x-request-id"]) >= 8 and r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY" and r.headers["referrer-policy"] == "no-referrer" and r.headers["cache-control"] == "no-store"
    assert client.get("/api/health", headers={"X-Request-ID": "abc-12345-trace"}).headers["x-request-id"] == "abc-12345-trace"  # a caller's id is kept
    assert client.get("/api/health", headers={"X-Request-ID": "bad id\twith junk"}).headers["x-request-id"] != "bad id\twith junk"  # junk is replaced
    assert client.get("/api/v1/nope").headers["x-request-id"]  # also on errors


def test_oversized_json_bodies_are_refused_before_parsing(client):
    big = "x" * 1_100_000
    r = client.post("/api/v1/sessions", content=f'{{"email":"{big}","password":"p"}}', headers={"Content-Type": "application/json"})
    assert r.status_code == 413 and "larger than" in r.json()["error"] and r.json()["requestId"]
    chunks = (b"x" * 100_000 for _ in range(12))  # no Content-Length: sent chunked
    r = client.post("/api/v1/sessions", content=chunks, headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_an_unexpected_error_is_a_clean_json_500_with_an_id_and_no_internals(client):
    async def boom():
        raise RuntimeError("secret internal detail: db password is hunter2")

    app.add_api_route("/api/v1/_boom", boom, methods=["GET"])
    try:
        with TestClient(app, raise_server_exceptions=False) as c:
            r = c.get("/api/v1/_boom")
        assert r.status_code == 500 and r.json()["code"] == "internal" and r.json()["requestId"] == r.headers["x-request-id"]
        assert "hunter2" not in r.text and "secret" not in r.text
    finally:
        app.router.routes[:] = [x for x in app.router.routes if getattr(x, "path", "") != "/api/v1/_boom"]


def test_production_refuses_to_start_with_unsafe_settings():
    ok = SimpleNamespace(app_env="production", manager_signup_code="a-long-random-secret", cors_origins=["https://ap.example.com"], mail_webhook_secret="", mail_provider="gmail")
    assert validate_production(ok) == []
    bad = SimpleNamespace(app_env="production", manager_signup_code="NW-MGR-2026", cors_origins=["*"], mail_webhook_secret="short", mail_provider="fake")
    assert len(validate_production(bad)) == 4
    assert validate_production(SimpleNamespace(**{**bad.__dict__, "app_env": "development"})) == []  # development is unchanged


def test_demo_accounts_are_never_created_in_production(client, monkeypatch):
    with SessionLocal() as db:
        db.query(User).delete()
        db.commit()
        monkeypatch.setattr(settings, "app_env", "production")
        ensure_seeded(db)
        assert db.query(User).count() == 0
        monkeypatch.setattr(settings, "app_env", "development")
        ensure_seeded(db)
        assert db.query(User).count() == 3


def test_unknown_and_wrong_password_cost_the_same(client, monkeypatch):
    calls = []
    monkeypatch.setattr(auth_router, "verify_password", lambda *a: calls.append("verify") or False)
    monkeypatch.setattr(auth_router, "burn_password_check", lambda *a: calls.append("burn"))
    client.post("/api/v1/sessions", json={"email": "nobody@x.com", "password": "whatever1"})
    client.post("/api/v1/sessions", json={"email": "priya.sharma@northwind-mfg.com", "password": "whatever1"})
    assert calls == ["burn", "verify"]  # unknown email: one dummy hash; known account: one real check. Same cost, no timing tell


def test_signups_are_rate_limited_per_address(client, monkeypatch):
    monkeypatch.setattr(settings, "signup_max_per_hour", 3)
    codes = [client.post("/api/v1/users", json={"name": "N", "email": f"u{i}@x.com", "password": "Password1", "role": "requester"}).status_code for i in range(5)]
    assert codes == [201, 201, 201, 429, 429]
    ratelimit.reset()


def test_a_lockout_is_audited_and_blank_passwords_are_refused(client, manager):
    for _ in range(5):
        client.post("/api/v1/sessions", json={"email": "priya.sharma@northwind-mfg.com", "password": "wrong"})
    log = client.get("/api/v1/audit-log?action=lockout", headers=manager).json()
    assert len(log) == 1 and log[0]["actor"] == "priya.sharma@northwind-mfg.com" and "locked" in log[0]["detail"]
    r = client.post("/api/v1/users", json={"name": "N", "email": "n@x.com", "password": "        ", "role": "requester"})
    assert r.status_code == 422


def test_downloaded_files_are_sandboxed(client, clerk):
    doc = post(client, clerk, "inv.pdf", text_pdf(INVOICE)).json()["id"]
    r = client.get(f"/api/v1/documents/{doc}/file", headers=clerk)
    assert r.headers["content-security-policy"] == "sandbox" and r.headers["x-content-type-options"] == "nosniff"


def test_a_pdf_over_the_page_limit_is_stored_but_not_read(client, clerk):
    d = pymupdf.open()
    for _ in range(31):
        d.new_page()
    r = post(client, clerk, "long.pdf", d.tobytes())
    e = r.json()["extraction"]
    assert r.status_code == 201 and e["ok"] is False and "31 pages" in e["message"] and "limit is 30" in e["message"]


def test_sse_responses_are_not_buffered_or_cached(client, clerk):
    r = client.get("/api/v1/events?limit=1", headers=clerk)
    assert r.headers["cache-control"] == "no-cache" and r.headers["x-content-type-options"] == "nosniff"


def test_the_connection_pool_checks_connections_before_using_them():
    from app.db import engine

    assert engine.pool._pre_ping is True  # a database restart must not leave the API returning 500s until it is restarted
