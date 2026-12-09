"""Agent rules, email templates, number sequences and demo reference data."""

from sqlalchemy import CheckConstraint, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, JsonDoc


class AgentSettingsRow(Base):
    """The rules the agent follows (one row). Changed by a manager in Settings; every change is audited."""

    __tablename__ = "agent_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="single_row"),
        CheckConstraint("dup_sensitivity IN ('Low', 'Medium', 'High')", name="dup_sensitivity"),
        CheckConstraint("autonomy IN ('suggest', 'auto')", name="autonomy"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    price_tol_pct: Mapped[float] = mapped_column(Float)
    price_tol_amt: Mapped[float] = mapped_column(Float)
    qty_tol_pct: Mapped[float] = mapped_column(Float)
    auto_approve_under: Mapped[float] = mapped_column(Float)
    manager_threshold: Mapped[float] = mapped_column(Float)
    dup_sensitivity: Mapped[str] = mapped_column(String(10))
    follow_up_hours: Mapped[float] = mapped_column(Float)
    autonomy: Mapped[str] = mapped_column(String(10))


class EmailTemplateRow(Base):
    __tablename__ = "email_templates"
    __table_args__ = (CheckConstraint("key IN ('price', 'qty', 'grn', 'po', 'duplicate')", name="key"),)

    key: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    subject: Mapped[str] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text)


class CounterRow(Base):
    """Next number for each sequence: invoice (INV-2231), po, grn, cn (credit notes), doc, newTpl."""

    __tablename__ = "counters"

    name: Mapped[str] = mapped_column(String(20), primary_key=True)
    value: Mapped[int] = mapped_column(Integer)


class DemoInvoiceTemplateRow(Base):
    """Invoices that "Process new invoice" creates in the demo, in turn."""

    __tablename__ = "demo_invoice_templates"

    position: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    vendor_id: Mapped[str] = mapped_column(String(64))
    tax_rate: Mapped[float | None] = mapped_column(Float)
    requester: Mapped[str | None] = mapped_column(String(200))
    lines: Mapped[list] = mapped_column(JsonDoc)  # [description, qty, invoice price, PO price?, GRN qty?]


class ReportBaselineRow(Base):
    """Chart baselines from before the seeded invoices (history) and yesterday's KPI snapshot."""

    __tablename__ = "report_baselines"

    key: Mapped[str] = mapped_column(String(20), primary_key=True)  # history | yesterday
    value: Mapped[dict] = mapped_column(JsonDoc)
