"""Suppliers."""

from sqlalchemy import CheckConstraint, Float, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class VendorRow(Base):
    __tablename__ = "vendors"
    __table_args__ = (CheckConstraint("currency IN ('USD', 'EUR', 'GBP')", name="currency"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # slug, e.g. "acme"
    name: Mapped[str] = mapped_column(String(200))
    currency: Mapped[str] = mapped_column(String(3))
    contact: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320))
    country: Mapped[str] = mapped_column(String(100), default="")
    address: Mapped[str] = mapped_column(String(500), default="")
    ref_prefix: Mapped[str] = mapped_column(String(16), default="")  # supplier's invoice number prefix, e.g. "AF-"
    # Defaults used when an invoice from this supplier is created (catalog.vendorMeta in the frontend)
    default_tax_rate: Mapped[float | None] = mapped_column(Float)
    default_terms: Mapped[str | None] = mapped_column(String(50))
    default_requester: Mapped[str | None] = mapped_column(String(200))
