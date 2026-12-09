from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, BigInteger, ForeignKey, Integer, String, Text, UniqueConstraint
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
    """Version and small shared settings of the invoice workspace (single row). The records themselves live in
    the tables below, one row per invoice / PO / goods receipt / thread / ... (see workspace_store.py)."""

    __tablename__ = "workspace"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[str] = mapped_column(String)
    seeded_at: Mapped[str] = mapped_column(String)
    settings: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    catalog: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    history: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    yesterday: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    counters: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)


class _Record:
    """Columns every record table shares: its key, an order number (insertion order is part of the data's meaning:
    newest-first feeds, oldest-first audit) and the full record as JSON. The typed columns of each table are copies
    of fields inside the JSON that we filter and sort on."""

    seq: Mapped[int] = mapped_column(Integer, index=True)
    data: Mapped[dict[str, Any]] = mapped_column(JsonType)


class VendorRow(_Record, Base):
    __tablename__ = "vendors"
    id: Mapped[str] = mapped_column(String, primary_key=True)


class PurchaseOrderRow(_Record, Base):
    __tablename__ = "purchase_orders"
    no: Mapped[str] = mapped_column(String, primary_key=True)
    vendor_id: Mapped[str] = mapped_column(String, index=True)


class GoodsReceiptRow(_Record, Base):
    __tablename__ = "goods_receipts"
    po_no: Mapped[str] = mapped_column(String, primary_key=True)


class InvoiceRow(_Record, Base):
    __tablename__ = "invoices"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    vendor_id: Mapped[str] = mapped_column(String, index=True)
    status: Mapped[str] = mapped_column(String, index=True)
    po_no: Mapped[str | None] = mapped_column(String, index=True, nullable=True)
    exception_type: Mapped[str | None] = mapped_column(String, nullable=True)
    received_at: Mapped[int] = mapped_column(BigInteger, index=True)


class ThreadRow(_Record, Base):
    __tablename__ = "threads"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    invoice_id: Mapped[str] = mapped_column(String, index=True)
    status: Mapped[str] = mapped_column(String)


class AuditEntryRow(_Record, Base):
    """The invoice audit trail (distinct from `audit_log`, which records sign-ups, access decisions and uploads)."""

    __tablename__ = "audit_entries"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    invoice_id: Mapped[str] = mapped_column(String, index=True)
    ts: Mapped[int] = mapped_column(BigInteger)


class FeedItemRow(_Record, Base):
    __tablename__ = "feed_items"
    id: Mapped[str] = mapped_column(String, primary_key=True)


class NotificationRow(_Record, Base):
    __tablename__ = "notifications"
    id: Mapped[str] = mapped_column(String, primary_key=True)


class ReviewDocumentRow(_Record, Base):
    """Uploaded documents in the review list (PO / GRN / invoice files awaiting or past review)."""

    __tablename__ = "review_documents"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    status: Mapped[str] = mapped_column(String, index=True)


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


class IdempotencyKey(Base):
    """A write request that carried an Idempotency-Key header and what it answered, so retrying it replays the answer
    instead of repeating the action. `status_code` is NULL while the first attempt is still running."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("scope", "key", name="uq_idempotency_scope_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scope: Mapped[str] = mapped_column(String, index=True)  # hash of the caller's token: keys are never shared between people
    key: Mapped[str] = mapped_column(String)
    method: Mapped[str] = mapped_column(String)
    path: Mapped[str] = mapped_column(String)
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content_type: Mapped[str] = mapped_column(String, default="application/json")
    response: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String, default=now_iso, index=True)
