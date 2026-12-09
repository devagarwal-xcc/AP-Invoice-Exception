"""Audit trail, activity feed and notifications."""

from sqlalchemy import Boolean, CheckConstraint, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, EpochMillis


class AuditEntryRow(Base):
    """Every action by the agent or a person: who, as what role, when, what, why, and the outcome.
    Append-only: rows are never updated or deleted (except a full demo reset)."""

    __tablename__ = "audit_entries"
    __table_args__ = (
        CheckConstraint("role IN ('Agent', 'Clerk', 'Manager', 'Requester', 'Supplier')", name="role"),
        CheckConstraint("outcome IS NULL OR outcome IN ('accepted', 'overridden', 'rejected')", name="outcome"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, index=True)
    # What the entry is about: an invoice id, a document id (DOC-0001) or RULES for settings changes
    subject_id: Mapped[str] = mapped_column(String(32), index=True)
    actor: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(10))
    timestamp: Mapped[float] = mapped_column(EpochMillis, index=True)
    action: Mapped[str] = mapped_column(String(500))
    reason: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str | None] = mapped_column(String(10))


class FeedItemRow(Base):
    __tablename__ = "feed_items"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, index=True)  # newest first
    ts: Mapped[float] = mapped_column(EpochMillis, index=True)
    kind: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(String(1000))
    invoice_id: Mapped[str | None] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(200))


class NotificationRow(Base):
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, index=True)  # newest first
    ts: Mapped[float] = mapped_column(EpochMillis, index=True)
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    link: Mapped[str] = mapped_column(String(300))
    read: Mapped[bool] = mapped_column(Boolean, default=False)
