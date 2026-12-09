"""Request bodies and responses of the command endpoints (workflow actions). camelCase JSON.

Bodies reject unknown fields, so a typo ("reson") is a 422 instead of being ignored. Whether an action is allowed
(state, role, reason length) is decided by app/engine/actions.py, the one place for those rules.
"""

from typing import Literal

from pydantic import ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.engine.models import DupSensitivity, Model, Settings
from app.engine.state import Thread
from app.schemas.invoices import InvoiceDetail, RequesterRequest

TEXT = 2000
LONG_TEXT = 20000


class Body(Model):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


# ---- requests ------------------------------------------------------------------------------------------------


class ApprovalRequest(Body):
    note: str = Field("", max_length=TEXT, description="Optional note, used when approving means escalating")


class BulkApprovalRequest(Body):
    invoice_ids: list[str] = Field(min_length=1, max_length=100)


class EscalationRequest(Body):
    note: str = Field("", max_length=TEXT)


class ReasonRequest(Body):
    reason: str = Field(max_length=TEXT)


class OverrideRequest(Body):
    action: Literal["approve", "reject", "resolve"] = Field(
        description="approve as is, reject the invoice, or mark it resolved"
    )
    reason: str = Field(max_length=TEXT, description="At least 10 characters")


class DraftUpdate(Body):
    subject: str | None = Field(None, min_length=1, max_length=500)
    body: str | None = Field(None, min_length=1, max_length=LONG_TEXT)
    to: str | None = Field(None, min_length=3, max_length=320)
    to_name: str | None = Field(None, min_length=1, max_length=200)
    cc: str | None = Field(None, max_length=1000)


class RequesterReplyRequest(Body):
    note: str = Field(min_length=1, max_length=TEXT)


class SettingsUpdate(Body):
    price_tol_pct: float | None = Field(None, ge=0, le=100)
    price_tol_amt: float | None = Field(None, ge=0, le=1_000_000)
    qty_tol_pct: float | None = Field(None, ge=0, le=100)
    auto_approve_under: float | None = Field(None, ge=0, le=100_000_000)
    manager_threshold: float | None = Field(None, ge=0, le=100_000_000)
    dup_sensitivity: DupSensitivity | None = None
    follow_up_hours: float | None = Field(None, ge=1, le=24 * 60)
    autonomy: Literal["suggest", "auto"] | None = None
    label: str | None = Field(None, max_length=200, description="How the change reads in the audit trail")


class TemplateUpdate(Body):
    name: str = Field(min_length=1, max_length=200)
    subject: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=LONG_TEXT)


# ---- responses -----------------------------------------------------------------------------------------------


class Notice(Model):
    """What to tell the user (the frontend shows it as a toast)."""

    tone: Literal["success", "info", "warning", "error"]
    title: str
    message: str | None = None


class InvoiceActionResult(Model):
    outcome: str = Field(description="What happened: email, release, duplicate, escalate, manager, hold, ...")
    notice: Notice
    invoice: InvoiceDetail


class BulkItem(Model):
    invoice_id: str
    outcome: str | None
    error: str | None


class BulkApprovalResult(Model):
    approved: int
    counts: dict[str, int]
    results: list[BulkItem]
    notice: Notice


class ThreadActionResult(Model):
    outcome: str
    notice: Notice
    thread: Thread
    invoice: InvoiceDetail


class RequesterReplyResult(Model):
    notice: Notice
    request: RequesterRequest


class Reclassification(Model):
    evaluated: int
    resolved: int
    new_exceptions: int
    updated: int
    changed_ids: list[str]


class SettingsChangeResult(Model):
    notice: Notice
    changed: list[str]
    reclassify: Reclassification
    settings: Settings


class TemplateChangeResult(Model):
    notice: Notice
    refreshed: int
    settings: Settings


class NewInvoiceResult(Model):
    notice: Notice
    invoice: InvoiceDetail


class Updated(Model):
    updated: int


class ResetResult(Model):
    notice: Notice
    counts: dict[str, int]
