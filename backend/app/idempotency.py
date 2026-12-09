"""Idempotency-Key support for write requests (design doc section 10: "idempotency keys ... for upload/send actions").

A client that retries a POST/PUT/PATCH (a network drop, a double submit) sends the same `Idempotency-Key`; the first
attempt's answer is stored and replayed instead of applying the action twice. Keys belong to the caller's session
and to one method+path; reusing a key for something else is refused. Only successful (2xx) answers are kept, so a
request that failed can simply be retried. Pure ASGI, so uploads and streaming are untouched."""
import asyncio
import hashlib
import re

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from .db import SessionLocal
from .models import IdempotencyKey, now_dt, now_iso

_KEY = re.compile(r"^[A-Za-z0-9._:-]{8,100}$")
WRITE = {"POST", "PUT", "PATCH"}
TTL_HOURS = 24


def _reserve(scope: str, key: str, method: str, path: str):
    """Returns ('new', None) when this is the first attempt, or ('replay', row-dict) / ('busy', None) / ('mismatch', None)."""
    with SessionLocal() as db:
        db.add(IdempotencyKey(scope=scope, key=key, method=method, path=path))
        try:
            db.commit()
            return "new", None
        except IntegrityError:
            db.rollback()
        row = db.query(IdempotencyKey).filter_by(scope=scope, key=key).one()
        if (row.method, row.path) != (method, path):
            return "mismatch", None
        if row.status_code is None:
            return "busy", None
        return "replay", {"status": row.status_code, "content_type": row.content_type, "body": row.response}


def _finish(scope: str, key: str, status: int | None, content_type: str, body: str) -> None:
    with SessionLocal() as db:
        if status is not None and 200 <= status < 300:
            db.query(IdempotencyKey).filter_by(scope=scope, key=key).update({"status_code": status, "content_type": content_type, "response": body})
        else:  # a failed attempt must stay retryable
            db.execute(delete(IdempotencyKey).where(IdempotencyKey.scope == scope, IdempotencyKey.key == key))
        db.commit()


def purge_old() -> int:
    cutoff = (now_dt().timestamp() - TTL_HOURS * 3600)
    from datetime import datetime, timezone

    iso = datetime.fromtimestamp(cutoff, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    with SessionLocal() as db:
        n = db.execute(delete(IdempotencyKey).where(IdempotencyKey.created_at < iso)).rowcount
        db.commit()
    return n or 0


class IdempotencyMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in WRITE:
            return await self.app(scope, receive, send)
        headers = {k.lower(): v for k, v in scope["headers"]}
        key = headers.get(b"idempotency-key", b"").decode("latin-1")
        auth = headers.get(b"authorization", b"").decode("latin-1")
        if not key or not auth:  # no key (or not signed in): behave as usual
            return await self.app(scope, receive, send)

        async def respond(status: int, body: str, content_type: str = "application/json", extra=()):
            data = body.encode()
            await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", content_type.encode()), (b"content-length", str(len(data)).encode()), *extra]})
            await send({"type": "http.response.body", "body": data})

        if not _KEY.match(key):
            return await respond(422, '{"error": "Idempotency-Key must be 8-100 characters: letters, digits, . _ : -"}')
        scope_id = hashlib.sha256(auth.encode()).hexdigest()
        method, path = scope["method"], scope["path"]
        state, row = await asyncio.to_thread(_reserve, scope_id, key, method, path)
        if state == "replay":
            return await respond(row["status"], row["body"], row["content_type"], extra=[(b"idempotent-replay", b"true")])
        if state == "busy":
            return await respond(409, '{"error": "The first attempt of this request is still being processed. Try again in a moment.", "code": "in_progress"}', extra=[(b"retry-after", b"1")])
        if state == "mismatch":
            return await respond(422, '{"error": "This Idempotency-Key was already used for a different request.", "code": "key_reused"}')

        status, ctype, chunks = {"s": None}, {"t": "application/json"}, []

        async def capture(message):
            if message["type"] == "http.response.start":
                status["s"] = message["status"]
                ctype["t"] = next((v.decode() for k, v in message["headers"] if k.lower() == b"content-type"), "application/json")
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:  # even if the app raised: store the answer or free the key
            body = b"".join(chunks).decode("utf-8", "replace") if sum(len(c) for c in chunks) <= 2_000_000 else ""
            await asyncio.to_thread(_finish, scope_id, key, status["s"] if body or not chunks else None, ctype["t"], body)
