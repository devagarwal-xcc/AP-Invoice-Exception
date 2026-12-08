"""FastAPI application factory.

Run locally from the repo root with ``npm run backend:dev`` (http://localhost:8000, docs at /api/docs).
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.middleware import REQUEST_ID_HEADER, RequestIdMiddleware
from app.schemas.common import ErrorResponse

DESCRIPTION = "REST API for the AP Invoice Exception Agent. The agent proposes, holds and escalates; it never pays."


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.version,
        description=DESCRIPTION,
        openapi_url=f"{settings.api_v1_prefix}/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
        responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
    )
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[REQUEST_ID_HEADER],
    )
    register_error_handlers(app)
    app.include_router(api_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
