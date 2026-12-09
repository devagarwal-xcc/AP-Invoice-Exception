"""Phase 1 checks: the service starts, follows the REST conventions and offers no payment route."""

import re

from app import __version__


def test_health_ok(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body == {
        "status": "ok",
        "service": "AP Invoice Exception API",
        "version": __version__,
        "environment": "development",
    }


def test_routes_are_versioned(client):
    paths = client.get("/api/v1/openapi.json").json()["paths"]
    assert paths, "OpenAPI lists no routes"
    assert all(p.startswith("/api/v1/") for p in paths)


def test_unknown_route_uses_error_format(client):
    r = client.get("/api/v1/does-not-exist")
    assert r.status_code == 404
    assert r.json() == {"error": {"code": "not_found", "message": "Not Found"}}


def test_wrong_method_uses_error_format(client):
    r = client.post("/api/v1/health")
    assert r.status_code == 405
    assert r.json()["error"]["code"] == "method_not_allowed"


def test_request_id_generated_and_echoed(client):
    generated = client.get("/api/v1/health").headers.get("x-request-id")
    assert generated and len(generated) == 32
    echoed = client.get("/api/v1/health", headers={"X-Request-ID": "trace-123"}).headers.get("x-request-id")
    assert echoed == "trace-123"


def test_cors_allows_the_frontend(client):
    r = client.options(
        "/api/v1/health",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert r.status_code == 200
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_cors_rejects_unknown_origin(client):
    r = client.get("/api/v1/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_docs_available(client):
    assert client.get("/api/docs").status_code == 200


PAY = re.compile(r"(^|[^a-z])pay(ment)?s?([^a-z]|$)")


def test_no_payment_route(client):
    """The agent never pays: no route or operation may offer payment."""
    spec = client.get("/api/v1/openapi.json").json()
    for path, ops in spec["paths"].items():
        assert not PAY.search(path.lower()), path
        for op in ops.values():
            text = f"{op.get('operationId', '')} {op.get('summary', '')}".lower().replace("_", " ")
            # "Approved for payment release" is the strongest outcome allowed (finance pays outside this tool).
            assert not PAY.search(text.replace("payment release", "")), text
