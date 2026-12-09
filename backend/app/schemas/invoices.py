"""Invoice, queue and requester-request responses (camelCase JSON, like the frontend's types)."""

from typing import Literal

from pydantic import Field

from app.engine.models import Currency, GoodsReceipt, Invoice, Model, PurchaseOrder, Vendor
from app.engine.state import AuditEntry, Thread


class Action(Model):
    """The main button for this invoice and the caller's role."""

    kind: str
    label: str
    disabled: bool
    tooltip: str | None = None


class InvoiceSummary(Model):
    id: str
    vendor_id: str
    vendor_name: str
    vendor_ref: str
    currency: Currency
    total: float
    amount_usd: float = Field(alias="amountUSD")
    invoice_date: float
    received_at: float
    due_date: float
    po_no: str | None
    requester: str
    status: str
    status_label: str
    agent_action: str
    exception_type: str | None
    approval: str | None
    escalated: bool
    awaiting_reply: bool
    confidence: int | None
    confidence_level: str | None
    age_hours: float
    sla_level: str


class InvoiceDetail(Model):
    invoice: Invoice
    summary: InvoiceSummary
    vendor: Vendor
    purchase_order: PurchaseOrder | None
    goods_receipt: GoodsReceipt | None
    duplicate_of_invoice: Invoice | None = Field(description="The earlier invoice this one may duplicate")
    threads: list[Thread]
    audit_entries: list[AuditEntry]
    primary_action: Action
    priority: float


class QueueItem(Model):
    rank: int
    priority: float
    action: Action
    invoice: InvoiceSummary
    reasoning_steps: list[str]
    diagnosis: str
    recommended_action: str


class Queue(Model):
    items: list[QueueItem]
    counts: dict[str, int] = Field(description="Open items per exception type (all, Price variance, ...)")


class RequestLine(Model):
    description: str
    qty: float


class RequesterRequest(Model):
    """A request Accounts Payable sent to the requester. Prices are never included."""

    thread: Thread
    invoice_id: str
    vendor_name: str
    vendor_ref: str  # the supplier's invoice number
    invoice_date: float
    po_no: str | None
    kind: Literal["grn", "po"]
    status: Literal["Action needed", "Answered"]
    needs_answer: bool
    items: list[RequestLine]
