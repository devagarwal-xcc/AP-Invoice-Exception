from app.db import SessionLocal
from app.idempotency import purge_old
from app.models import IdempotencyKey

from .test_commands import act, finders, ws
from .test_documents import INVOICE, post, text_pdf


def keyed(client, headers, path, key, **kw):
    return client.post(path, headers={**headers, "Idempotency-Key": key}, **kw)


def test_a_retried_command_is_applied_once_and_replayed(client, clerk):
    before = len(ws(client, clerk)["data"]["invoices"])
    first = keyed(client, clerk, "/api/v1/demo/invoices", "retry-key-0001")
    again = keyed(client, clerk, "/api/v1/demo/invoices", "retry-key-0001")
    assert first.status_code == again.status_code == 201 and again.json() == first.json()
    assert again.headers["idempotent-replay"] == "true" and "idempotent-replay" not in first.headers
    assert len(ws(client, clerk)["data"]["invoices"]) == before + 1  # one invoice, not two
    keyed(client, clerk, "/api/v1/demo/invoices", "retry-key-0002")  # a new key is a new request
    assert len(ws(client, clerk)["data"]["invoices"]) == before + 2


def test_without_a_key_nothing_changes(client, clerk):
    before = len(ws(client, clerk)["data"]["invoices"])
    client.post("/api/v1/demo/invoices", headers=clerk)
    client.post("/api/v1/demo/invoices", headers=clerk)
    assert len(ws(client, clerk)["data"]["invoices"]) == before + 2


def test_a_key_is_private_to_the_caller_and_to_one_request(client, clerk, manager):
    a = keyed(client, clerk, "/api/v1/demo/invoices", "shared-key-0001").json()["invoiceId"]
    b = keyed(client, manager, "/api/v1/demo/invoices", "shared-key-0001").json()["invoiceId"]
    assert a != b  # another person's identical key is a different request
    r = keyed(client, clerk, f"/api/v1/invoices/{a}/processings", "shared-key-0001")
    assert r.status_code == 422 and r.json()["code"] == "key_reused"
    assert keyed(client, clerk, "/api/v1/demo/invoices", "bad key!").status_code == 422


def test_failures_are_not_stored_so_they_can_be_retried(client, clerk):
    for _ in range(2):
        r = keyed(client, clerk, "/api/v1/invoices/INV-0/actions", "fail-key-00001", json={"action": "approve"})
        assert r.status_code == 404 and "idempotent-replay" not in r.headers
    with SessionLocal() as db:
        assert db.query(IdempotencyKey).count() == 0
    assert client.post("/api/v1/demo/invoices", headers={"Idempotency-Key": "anon-key-0001"}).status_code == 401


def test_an_upload_retried_with_the_same_key_stores_one_document(client, clerk):
    pdf = text_pdf(INVOICE)
    h = {**clerk, "Content-Type": "application/octet-stream", "Idempotency-Key": "upload-key-001"}
    one = client.post("/api/v1/documents", params={"name": "a.pdf"}, content=pdf, headers=h)
    two = client.post("/api/v1/documents", params={"name": "a.pdf"}, content=pdf, headers=h)
    assert one.status_code == two.status_code == 201 and one.json()["id"] == two.json()["id"] and two.headers["idempotent-replay"] == "true"
    assert len([d for d in ws(client, clerk)["data"]["documents"]]) == 1


def test_a_request_still_running_is_refused_not_duplicated(client, clerk):
    import hashlib

    scope = hashlib.sha256(clerk["Authorization"].encode()).hexdigest()
    with SessionLocal() as db:
        db.add(IdempotencyKey(scope=scope, key="running-key-001", method="POST", path="/api/v1/demo/invoices"))  # first attempt in flight
        db.commit()
    r = keyed(client, clerk, "/api/v1/demo/invoices", "running-key-001")
    assert r.status_code == 409 and r.json()["code"] == "in_progress" and r.headers["retry-after"] == "1"


def test_old_keys_are_purged(client, clerk):
    keyed(client, clerk, "/api/v1/demo/invoices", "old-key-000001")
    with SessionLocal() as db:
        db.query(IdempotencyKey).update({"created_at": "2000-01-01T00:00:00.000Z"})
        db.commit()
    assert purge_old() == 1
