"""The workspace state the agent reads and changes: everything the database stores.

Same JSON shape as ``PersistedData`` in frontend/src/store/persist.ts (camelCase keys, timestamps in epoch
milliseconds), so the seed, the database and the API all speak the frontend's language.
"""

from typing import Literal

from app.engine.models import Currency, GoodsReceipt, Invoice, Model, PurchaseOrder, Settings, Vendor

AuditRole = Literal["Agent", "Clerk", "Manager", "Requester", "Supplier"]
AuditOutcome = Literal["accepted", "overridden", "rejected"]
FeedKind = Literal[
    "auto",
    "draft",
    "escalate",
    "email",
    "reply",
    "approve",
    "reject",
    "hold",
    "rules",
    "duplicate",
    "process",
    "override",
    "resolve",
    "receive",
]
NotificationKind = Literal["escalation", "reply", "auto", "approval", "rules"]
ThreadStatus = Literal["Awaiting reply", "Replied", "Follow-up sent", "Closed"]
MessageKind = Literal["query", "followup", "reply", "notice"]
DocType = Literal["invoice", "po", "grn"]
DocStatus = Literal["needs_review", "waiting", "linked", "discarded"]

# [description, qty, invoice unit price, PO unit price or None, GRN qty or None]
LineSpec = list[str | float | None]


class AuditEntry(Model):
    id: str
    invoice_id: str  # an invoice id, a document id (DOC-0001) or RULES for settings changes
    actor: str
    role: AuditRole
    timestamp: float
    action: str
    reason: str
    outcome: AuditOutcome | None = None


class Message(Model):
    id: str
    direction: Literal["out", "in"]
    from_name: str
    from_email: str
    to_name: str
    to_email: str
    cc: str | None = None
    ts: float
    subject: str
    body: str
    drafted_by_agent: bool | None = None
    approved_by: str | None = None
    kind: MessageKind


class Thread(Model):
    id: str
    invoice_id: str
    counterpart_name: str
    counterpart_email: str
    counterpart_type: Literal["supplier", "requester"]
    subject: str
    status: ThreadStatus
    messages: list[Message]
    unread: bool
    last_outbound_at: float


class FeedItem(Model):
    id: str
    ts: float
    kind: FeedKind
    text: str
    invoice_id: str | None = None
    actor: str


class AppNotification(Model):
    id: str
    ts: float
    kind: NotificationKind
    title: str
    body: str
    link: str
    read: bool


class ExtractedLine(Model):
    description: str
    qty: float
    unit_price: float | None = None


class ExtractedFields(Model):
    supplier: str | None = None
    number: str | None = None
    po_no: str | None = None
    date: str | None = None
    currency: Currency | None = None
    terms: str | None = None
    tax_rate: float | None = None
    requester: str | None = None
    received_by: str | None = None
    subtotal: float | None = None
    tax: float | None = None
    total: float | None = None


class ReadCheck(Model):
    """A verification check on what was read (app/documents/verify.py)."""

    tone: Literal["ok", "warning"]
    text: str
    field: str | None = None


class Extraction(Model):
    ok: bool
    message: str
    detected_type: DocType | None = None
    confidence: float
    fields: ExtractedFields
    field_confidence: dict[str, float]
    lines: list[ExtractedLine]
    # Added by the backend reader (absent on documents read by the legacy reader):
    method: Literal["pdf-text", "pdf-text-pypdf", "ocr", "none"] | None = None  # how the text was obtained
    checks: list[ReadCheck] | None = None


class DocRecord(Model):
    id: str
    type: DocType
    file_id: str
    file_name: str
    mime: str
    size: int
    source: str
    uploaded_by: str
    uploaded_at: float
    status: DocStatus
    extraction: Extraction
    number: str | None = None
    po_no: str | None = None
    vendor_id: str | None = None
    record_ref: str | None = None
    confirmed_by: str | None = None
    confirmed_at: float | None = None
    note: str | None = None


class VendorMeta(Model):
    tax: float
    terms: str
    requester: str


class NewInvoiceTemplate(Model):
    v: str
    lines: list[LineSpec]
    tax: float | None = None
    req: str | None = None


class Catalog(Model):
    vendor_meta: dict[str, VendorMeta]
    new_invoice_templates: list[NewInvoiceTemplate]


class WeeklySavings(Model):
    discounts: float
    credits: float


class ResolvedBase(Model):
    n: int
    total_days: float


class History(Model):
    resolved_per_day_base: list[float]
    weekly_resolution_days: list[float]
    weekly_savings: list[WeeklySavings]
    vendor_exception_base: dict[str, float]
    resolved_base: ResolvedBase


class KpiSnapshot(Model):
    auto_matched_pct: float
    open_exceptions: float
    avg_days: float
    duplicates: float


class Counters(Model):
    invoice: int
    po: int
    grn: int
    cn: int
    new_tpl: int
    doc: int


class AppState(Model):
    vendors: dict[str, Vendor]
    catalog: Catalog
    invoices: dict[str, Invoice]
    pos: dict[str, PurchaseOrder]
    grns: dict[str, GoodsReceipt]  # keyed by PO number
    threads: list[Thread]
    documents: list[DocRecord]
    audit: list[AuditEntry]
    feed: list[FeedItem]
    notifications: list[AppNotification]
    settings: Settings
    history: History
    yesterday: KpiSnapshot
    counters: Counters
