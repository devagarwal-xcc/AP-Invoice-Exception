import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import errors, extraction_worker, maintenance, models, workspace_store  # noqa: F401  (models import registers tables)
from .config import settings
from .hardening import HardeningMiddleware, validate_production
from .idempotency import IdempotencyMiddleware
from .db import Base, SessionLocal, engine
from .routers import admin, assistant, auth, commands, documents, events, insights, mail, resources, workspace
from .seeding import ensure_seeded


async def _poll_mail() -> None:
    """Fetch replies from the mail provider on an interval and attach them to their threads."""
    from .inbound import ingest
    from .mail import get_mail_provider

    while True:
        await asyncio.sleep(settings.gmail_poll_seconds)
        try:
            for msg in await asyncio.to_thread(get_mail_provider().poll):
                with SessionLocal() as db:
                    await asyncio.to_thread(ingest, db, msg)
        except Exception:
            logging.getLogger("mail").exception("mail poll failed")


@asynccontextmanager
async def lifespan(_: FastAPI):
    problems = validate_production()
    if problems:
        raise RuntimeError("Refusing to start in production: " + "; ".join(problems))
    if ":memory:" in settings.database_url:
        Base.metadata.create_all(engine)  # tests: throwaway in-memory database
    else:
        if settings.database_url.startswith("sqlite:///"):
            from pathlib import Path

            Path(settings.database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        from .migrate import upgrade_to_head

        upgrade_to_head()
    with SessionLocal() as db:
        ensure_seeded(db)
    poller = asyncio.create_task(_poll_mail()) if settings.mail_provider == "gmail" else None
    housekeeping = asyncio.create_task(maintenance.loop())
    yield
    for task in (poller, housekeeping):
        if task:
            task.cancel()
    extraction_worker.shutdown()


app = FastAPI(title="AP Invoice Exception API", version="0.1.0", lifespan=lifespan, docs_url=None if settings.app_env == "production" else "/api/docs", openapi_url=None if settings.app_env == "production" else "/api/openapi.json", redoc_url=None)
errors.install(app)
app.add_middleware(IdempotencyMiddleware)
app.add_middleware(HardeningMiddleware)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])

v1 = APIRouter(prefix="/api/v1")
for r in (auth.router, workspace.router, resources.router, resources.threads_router, documents.router, assistant.router, commands.router, mail.router, admin.router, insights.router, events.router):
    v1.include_router(r)
app.include_router(v1)


@app.get("/api/health", tags=["health"])
def health():
    with SessionLocal() as db:
        return {"ok": True, "version": workspace_store.version(db), "invoices": workspace_store.count_invoices(db)}
