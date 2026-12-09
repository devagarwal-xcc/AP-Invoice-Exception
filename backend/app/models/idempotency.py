"""Idempotency keys: a retried command (same ``Idempotency-Key``) gets the first answer instead of running twice."""

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, EpochMillis, JsonDoc


class IdempotencyKeyRow(Base):
    """One answered command. Not part of the workspace state: kept when the state is saved."""

    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    role: Mapped[str] = mapped_column(String(20), primary_key=True)  # becomes the user id with login
    request_hash: Mapped[str] = mapped_column(String(64))
    status_code: Mapped[int] = mapped_column(Integer)
    body: Mapped[dict] = mapped_column(JsonDoc)
    created_at: Mapped[float] = mapped_column(EpochMillis)
