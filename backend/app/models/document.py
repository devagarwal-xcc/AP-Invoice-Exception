"""Uploaded documents: the file, what the reader found in it, and the record it became."""

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, EpochMillis, JsonDoc


class DocumentRow(Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint("type IN ('invoice', 'po', 'grn')", name="type"),
        CheckConstraint("status IN ('needs_review', 'waiting', 'linked', 'discarded')", name="status"),
    )

    id: Mapped[str] = mapped_column(String(16), primary_key=True)  # DOC-0001
    position: Mapped[int] = mapped_column(Integer, index=True)
    type: Mapped[str] = mapped_column(String(10))
    file_id: Mapped[str] = mapped_column(String(200))
    file_name: Mapped[str] = mapped_column(String(300))
    mime: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(100))
    uploaded_by: Mapped[str] = mapped_column(String(200))
    uploaded_at: Mapped[float] = mapped_column(EpochMillis, index=True)
    status: Mapped[str] = mapped_column(String(20), index=True)
    extraction: Mapped[dict] = mapped_column(JsonDoc)
    # Set once a person confirms the document
    number: Mapped[str | None] = mapped_column(String(100))
    po_no: Mapped[str | None] = mapped_column(String(32), index=True)
    vendor_id: Mapped[str | None] = mapped_column(ForeignKey("vendors.id"))
    record_ref: Mapped[str | None] = mapped_column(String(200))  # the invoice id, PO number or GRN number it became
    confirmed_by: Mapped[str | None] = mapped_column(String(200))
    confirmed_at: Mapped[float | None] = mapped_column(EpochMillis)
    note: Mapped[str | None] = mapped_column(Text)
