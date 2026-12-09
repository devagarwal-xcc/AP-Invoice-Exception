"""Supplier invoices and their lines, with the agent's latest decision."""

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Amount, Base, EpochMillis, JsonDoc

STATUSES = ("Processing", "Matched", "Exception", "On hold", "Resolved", "Rejected")
EXCEPTION_TYPES = ("Price variance", "Qty mismatch", "Missing GRN", "Missing PO", "Duplicate")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class InvoiceRow(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint(_in("status", STATUSES), name="status"),
        CheckConstraint(f"exception_type IS NULL OR {_in('exception_type', EXCEPTION_TYPES)}", name="exception_type"),
        CheckConstraint("approval IS NULL OR approval IN ('auto', 'clerk', 'manager')", name="approval"),
        CheckConstraint("currency IN ('USD', 'EUR', 'GBP')", name="currency"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # INV-2207
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), index=True)
    vendor_ref: Mapped[str] = mapped_column(String(100), index=True)  # the supplier's own invoice number
    currency: Mapped[str] = mapped_column(String(3))
    invoice_date: Mapped[float] = mapped_column(EpochMillis)
    received_at: Mapped[float] = mapped_column(EpochMillis, index=True)
    due_date: Mapped[float] = mapped_column(EpochMillis)
    terms: Mapped[str] = mapped_column(String(50))
    # No foreign key: an invoice may cite a PO that is not in the system yet (it re-matches when the PO arrives).
    po_no: Mapped[str | None] = mapped_column(String(32), index=True)
    requester: Mapped[str] = mapped_column(String(200))
    tax_rate: Mapped[float] = mapped_column(Float)
    subtotal: Mapped[float] = mapped_column(Amount)
    tax: Mapped[float] = mapped_column(Amount)
    total: Mapped[float] = mapped_column(Amount)
    extraction_confidence: Mapped[float] = mapped_column(Float)  # OCR / reader confidence, 0-100

    # Workflow
    status: Mapped[str] = mapped_column(String(20), index=True)
    approval: Mapped[str | None] = mapped_column(String(10))
    approved_at: Mapped[float | None] = mapped_column(EpochMillis)
    approved_by: Mapped[str | None] = mapped_column(String(200))
    exception_type: Mapped[str | None] = mapped_column(String(30), index=True)
    had_exception: Mapped[bool] = mapped_column(Boolean, default=False)
    escalated: Mapped[bool] = mapped_column(Boolean, default=False)
    escalated_by: Mapped[str | None] = mapped_column(String(200))
    escalation_note: Mapped[str | None] = mapped_column(Text)
    awaiting_reply: Mapped[bool] = mapped_column(Boolean, default=False)
    manual_review: Mapped[bool] = mapped_column(Boolean, default=False)
    hold_reason: Mapped[str | None] = mapped_column(Text)
    held_by: Mapped[str | None] = mapped_column(String(200))
    duplicate_of: Mapped[str | None] = mapped_column(String(32))
    not_duplicate: Mapped[bool | None] = mapped_column(Boolean)
    human_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    resolution: Mapped[str | None] = mapped_column(Text)
    resolved_at: Mapped[float | None] = mapped_column(EpochMillis)
    credit_note_no: Mapped[str | None] = mapped_column(String(50))
    credit_note_amount: Mapped[float | None] = mapped_column(Amount)
    credit_note_recorded_at: Mapped[float | None] = mapped_column(EpochMillis)

    # Agent output and draft email (JSON documents, same shape as the API)
    draft: Mapped[dict | None] = mapped_column(JsonDoc)
    classification: Mapped[dict | None] = mapped_column(JsonDoc)
    milestones: Mapped[dict] = mapped_column(JsonDoc, default=dict)

    lines: Mapped[list["InvoiceLineRow"]] = relationship(
        back_populates="invoice",
        cascade="all, delete-orphan",
        order_by="InvoiceLineRow.line_no",
    )


class InvoiceLineRow(Base):
    __tablename__ = "invoice_lines"
    __table_args__ = (UniqueConstraint("invoice_id", "line_no"),)

    id: Mapped[str] = mapped_column(String(48), primary_key=True)  # INV-2207-L1
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"))
    line_no: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(500))
    qty: Mapped[float] = mapped_column(Amount)
    unit_price: Mapped[float] = mapped_column(Amount)

    invoice: Mapped[InvoiceRow] = relationship(back_populates="lines")
