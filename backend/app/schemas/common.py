"""Shared response models."""

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    environment: str


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: object | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class Page[T](BaseModel):
    """One page of a list: the items, the total number of matches, and the limit and offset used."""

    items: list[T]
    total: int
    limit: int
    offset: int
