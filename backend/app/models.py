from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base

# JSONB on PostgreSQL (indexable, versioned payloads), plain JSON elsewhere (SQLite in tests).
JsonType = JSON().with_variant(JSONB(), "postgresql")


def now_dt() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now_dt().isoformat(timespec="milliseconds").replace("+00:00", "Z")


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    email: Mapped[str] = mapped_column(String, unique=True, index=True)
    role: Mapped[str] = mapped_column(String)  # clerk | manager | requester
    status: Mapped[str] = mapped_column(String)  # pending | active | rejected
    salt: Mapped[str] = mapped_column(String)
    hash: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, default=now_iso)
    decided_by: Mapped[str | None] = mapped_column(String, nullable=True)
    decided_at: Mapped[str | None] = mapped_column(String, nullable=True)


class AuthSession(Base):
    """Random bearer tokens stored server-side so they can be revoked (sign-out, clerk revoked)."""

    __tablename__ = "sessions"

    token: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[str] = mapped_column(String, default=now_iso)
    expires_at: Mapped[str] = mapped_column(String)


class AuditLog(Base):
    """Append-only: access decisions, sign-ups, document uploads. Never updated or deleted by the app."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[str] = mapped_column(String, default=now_iso, index=True)
    actor_id: Mapped[str | None] = mapped_column(String, nullable=True)
    actor_name: Mapped[str] = mapped_column(String)
    action: Mapped[str] = mapped_column(String, index=True)
    entity_type: Mapped[str] = mapped_column(String)
    entity_id: Mapped[str] = mapped_column(String)
    detail: Mapped[str] = mapped_column(String, default="")


class Document(Base):
    __tablename__ = "documents"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String)
    mime: Mapped[str] = mapped_column(String)
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String, index=True)
    storage_key: Mapped[str] = mapped_column(String, default="")
    uploaded_by: Mapped[str] = mapped_column(String)
    uploaded_at: Mapped[str] = mapped_column(String, default=now_iso)
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    extraction: Mapped[dict[str, Any] | None] = mapped_column(JsonType, nullable=True)

    @property
    def id(self) -> str:
        return f"DOC-{self.seq:04d}"


class Workspace(Base):
    """The shared invoice workspace (single row). Holds what the web app persists: invoices, POs, GRNs, ..."""

    __tablename__ = "workspace"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[str] = mapped_column(String)
    seeded_at: Mapped[str] = mapped_column(String)
    data: Mapped[dict[str, Any]] = mapped_column(JsonType)


class InboundMail(Base):
    """Every inbound email the system has seen, so a message delivered twice (webhook retries, repeated polls) is processed once."""

    __tablename__ = "inbound_mail"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider_message_id: Mapped[str] = mapped_column(String, unique=True, index=True)
    received_at: Mapped[str] = mapped_column(String, default=now_iso)
    thread_id: Mapped[str | None] = mapped_column(String, nullable=True)
    outcome: Mapped[str] = mapped_column(String)  # attached | unmatched | ignored


class LlmCall(Base):
    """One row per model call: what it was for, which model, tokens, latency, outcome (cost tracking and audit)."""

    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[str] = mapped_column(String, default=now_iso, index=True)
    task: Mapped[str] = mapped_column(String, index=True)  # extract_fields | summarize_reply
    entity: Mapped[str] = mapped_column(String, default="")  # DOC-0001, thread id...
    model: Mapped[str] = mapped_column(String, default="")
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String)  # ok | error | rejected
    detail: Mapped[str] = mapped_column(String, default="")
