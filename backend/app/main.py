from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import errors, models  # noqa: F401  (models import registers tables)
from .config import settings
from .db import Base, SessionLocal, engine
from .routers import assistant, auth, commands, documents, resources, workspace
from .seeding import ensure_seeded


@asynccontextmanager
async def lifespan(_: FastAPI):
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
    yield


app = FastAPI(title="AP Invoice Exception API", version="0.1.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
errors.install(app)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])

v1 = APIRouter(prefix="/api/v1")
for r in (auth.router, workspace.router, resources.router, resources.threads_router, documents.router, assistant.router, commands.router):
    v1.include_router(r)
app.include_router(v1)


@app.get("/api/health", tags=["health"])
def health():
    with SessionLocal() as db:
        ws = db.get(models.Workspace, 1)
        return {"ok": True, "version": ws.version if ws else 0, "invoices": len(ws.data["invoices"]) if ws else 0}
