"""Collects every v1 endpoint module. Add new resources here (one module per resource, plural nouns)."""

from fastapi import APIRouter

from app.api.v1.endpoints import health

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
