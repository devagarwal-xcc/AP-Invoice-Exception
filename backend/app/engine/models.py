"""Domain models used by the rule engine.

Attribute names are snake_case; JSON keys are the camelCase names the frontend uses (``vendorId``, ``qtyGRN``),
so data moves between the two without mapping code.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

Currency = Literal["USD", "EUR", "GBP"]
InvoiceStatus = Literal["Processing", "Matched", "Exception", "On hold", "Resolved", "Rejected"]
ExceptionType = Literal["Price variance", "Qty mismatch", "Missing GRN", "Missing PO", "Duplicate"]
ConfidenceLevel = Literal["High", "Med", "Low"]
ActionKind = Literal["send_email", "approve_release", "confirm_duplicate", "escalate"]
DupSensitivity = Literal["Low", "Medium", "High"]
Autonomy = Literal["suggest", "auto"]
TemplateKey = Literal["price", "qty", "grn", "po", "duplicate"]
LineStatus = Literal["match", "price", "qty", "price_qty", "no_grn", "no_po"]
Approval = Literal["auto", "clerk", "manager"]
Role = Literal["clerk", "manager", "requester"]


class Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")

    def to_json(self) -> dict:
        """camelCase dict without unset optional fields (like JSON.stringify drops undefined)."""
        return self.model_dump(by_alias=True, exclude_none=True)


class Person(Model):
    name: str
    department: str
    email: str


class Vendor(Model):
    id: str
    name: str
    currency: Currency
    contact: str
    email: str
    country: str = ""
    address: str = ""
    ref_prefix: str = ""


class LineItem(Model):
    id: str
    description: str
    qty: float
    unit_price: float


class POLine(Model):
    description: str
    qty: float
    unit_price: float


class PurchaseOrder(Model):
    no: str
    vendor_id: str
    requester: str
    created_at: float = 0
    lines: list[POLine]


class GRNLine(Model):
    description: str
    qty_received: float


class GoodsReceipt(Model):
    no: str
    po_no: str
    received_at: float = 0
    posted_by: str = ""
    lines: list[GRNLine]


class EmailTemplate(Model):
    name: str
    subject: str
    body: str


class Settings(Model):
    price_tol_pct: float
    price_tol_amt: float
    qty_tol_pct: float
    auto_approve_under: float
    manager_threshold: float
    dup_sensitivity: DupSensitivity
    follow_up_hours: float
    autonomy: Autonomy
    templates: dict[TemplateKey, EmailTemplate]


class DraftEmail(Model):
    template: TemplateKey
    recipient_type: Literal["supplier", "requester"]
    to_name: str
    to: str
    cc: str
    subject: str
    body: str
    edited: bool = False
    edited_by: str | None = None


class MatchLine(Model):
    line_id: str
    description: str
    qty_po: float | None = Field(alias="qtyPO")
    qty_grn: float | None = Field(alias="qtyGRN")
    qty_inv: float
    price_po: float | None = Field(alias="pricePO")
    price_inv: float
    price_variance_pct: float | None
    price_variance_amt: float | None
    price_variance_usd: float = Field(alias="priceVarianceUSD")
    qty_variance: float | None
    price_ok: bool
    qty_ok: bool
    within_tolerance: bool
    status: LineStatus


class Classification(Model):
    status: Literal["Matched", "Exception", "Duplicate"]
    exception_type: ExceptionType | None
    diagnosis: str
    confidence: int
    confidence_level: ConfidenceLevel
    recommended_action: str
    action_kind: ActionKind
    reasoning_steps: list[str]
    requires_manager: bool
    is_low_risk: bool
    draft_email: DraftEmail | None
    match_lines: list[MatchLine]
    tolerance_note: str
    duplicate_of: str | None = None
    duplicate_basis: str | None = None
    amount_usd: float = Field(alias="amountUSD")
    max_variance_pct: float


class CreditNote(Model):
    no: str
    amount: float
    recorded_at: float


class Invoice(Model):
    id: str
    vendor_id: str
    vendor_ref: str
    currency: Currency
    invoice_date: float
    received_at: float
    due_date: float = 0
    terms: str = ""
    po_no: str | None = None
    requester: str
    lines: list[LineItem]
    tax_rate: float = 0
    subtotal: float = 0
    tax: float = 0
    total: float
    extraction_confidence: float

    status: InvoiceStatus
    approval: Approval | None = None
    approved_at: float | None = None
    approved_by: str | None = None
    exception_type: ExceptionType | None = None
    had_exception: bool = False
    escalated: bool = False
    escalated_by: str | None = None
    escalation_note: str | None = None
    awaiting_reply: bool = False
    manual_review: bool = False
    hold_reason: str | None = None
    held_by: str | None = None
    duplicate_of: str | None = None
    not_duplicate: bool | None = None
    human_locked: bool = False
    resolution: str | None = None
    resolved_at: float | None = None
    credit_note: CreditNote | None = None
    draft: DraftEmail | None = None
    cls: Classification | None = None
    milestones: dict[str, float] = {}
