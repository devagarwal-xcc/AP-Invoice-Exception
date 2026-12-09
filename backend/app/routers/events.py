"""Live updates (Server-Sent Events).

GET /events   a stream of {"version": N} whenever the shared workspace changes. The client then re-reads
              GET /workspace. Carries no business data, so every signed-in role may listen.
"""
import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from ..db import SessionLocal
from ..deps import CurrentUser
from ..models import Workspace

router = APIRouter(tags=["events"])
KEEPALIVE_SECONDS = 15


def _version() -> int:
    with SessionLocal() as db:
        ws = db.get(Workspace, 1)
        return ws.version if ws else 0


async def version_events(read: Callable[[], int], disconnected: Callable[[], Awaitable[bool]], interval: float = 1.0, keepalive: float = KEEPALIVE_SECONDS,
                         limit: int | None = None) -> AsyncIterator[str]:
    """Emit the current version immediately, then again each time it changes; comment lines keep idle connections open."""
    last, sent, idle = None, 0, 0.0
    while not await disconnected():
        v = await asyncio.to_thread(read)
        if v != last:
            last, idle = v, 0.0
            yield f"event: version\ndata: {json.dumps({'version': v})}\n\n"
            sent += 1
            if limit is not None and sent >= limit:
                return
        elif idle >= keepalive:
            idle = 0.0
            yield ": keepalive\n\n"
        await asyncio.sleep(interval)
        idle += interval


@router.get("/events")
async def events(request: Request, _user: CurrentUser, limit: Annotated[int | None, Query(ge=1, le=1000)] = None):
    return StreamingResponse(version_events(_version, request.is_disconnected, limit=limit), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
