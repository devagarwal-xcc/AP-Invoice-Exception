"""Cross-cutting protections (design doc section 10): request ids, security headers, body size limits,
no-store caching of API responses, and a JSON 500 that never leaks internals. Pure ASGI so streaming (SSE) is untouched."""
import json
import logging
import re
import uuid

from .config import settings

log = logging.getLogger("api")
_RID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
MAX_JSON_BYTES = 1_000_000  # every JSON endpoint; uploads have their own, larger limit


class BodyTooLarge(BaseException):  # not an Exception: FastAPI turns those raised while reading a body into a 400
    pass


def _limit_for(scope) -> int:
    return settings.max_upload_bytes if scope["method"] == "POST" and scope["path"].endswith("/documents") else MAX_JSON_BYTES


class HardeningMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.lower(): v for k, v in scope["headers"]}
        given = headers.get(b"x-request-id", b"").decode("latin-1")
        rid = given if _RID.match(given) else uuid.uuid4().hex[:16]
        scope.setdefault("state", {})["request_id"] = rid
        limit = _limit_for(scope)
        started = False

        async def respond(status: int, body: dict, extra: list[tuple[bytes, bytes]] | None = None):
            nonlocal started
            payload = json.dumps(body).encode()
            await send_wrapper({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode()), *(extra or [])]})
            await send_wrapper({"type": "http.response.body", "body": payload})

        async def send_wrapper(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                h = [(k, v) for k, v in message.get("headers", []) if k.lower() not in (b"x-request-id",)]
                names = {k.lower() for k, _ in h}
                add = [(b"x-request-id", rid.encode()), (b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"), (b"referrer-policy", b"no-referrer")]
                if scope["path"].startswith("/api") and b"cache-control" not in names:
                    add.append((b"cache-control", b"no-store"))  # API data is per-user and private
                message = {**message, "headers": [*h, *[a for a in add if a[0] not in names]]}
            await send(message)

        cl = headers.get(b"content-length")
        if cl and cl.isdigit() and int(cl) > limit:
            return await respond(413, {"error": f"Request body is larger than {limit // 1_000_000 or 1} MB", "requestId": rid})

        seen = 0

        async def counting_receive():
            nonlocal seen
            msg = await receive()
            if msg["type"] == "http.request":
                seen += len(msg.get("body", b""))
                if seen > limit:  # chunked bodies have no Content-Length to check up front
                    raise BodyTooLarge()
            return msg

        try:
            await self.app(scope, counting_receive, send_wrapper)
        except BodyTooLarge:
            if not started:
                await respond(413, {"error": f"Request body is larger than {limit // 1_000_000 or 1} MB", "requestId": rid})
        except Exception:
            log.exception("unhandled error request_id=%s %s %s", rid, scope["method"], scope["path"])
            if not started:
                await respond(500, {"error": "Something went wrong on the server. Quote this id if you contact support.", "code": "internal", "requestId": rid})


def validate_production(s=settings) -> list[str]:
    """Problems that must stop a production start. Empty list = fine."""
    if s.app_env != "production":
        return []
    bad = []
    if s.manager_signup_code in ("NW-MGR-2026", "") or len(s.manager_signup_code) < 12:
        bad.append("MANAGER_SIGNUP_CODE must be changed from the default to a secret of at least 12 characters")
    if "*" in s.cors_origins:
        bad.append("CORS_ORIGINS must list the real front-end origins, not *")
    if s.mail_webhook_secret and len(s.mail_webhook_secret) < 16:
        bad.append("MAIL_WEBHOOK_SECRET must be at least 16 characters")
    if s.mail_provider == "fake":
        bad.append("MAIL_PROVIDER=fake would silently drop every email; set gmail")
    return bad
