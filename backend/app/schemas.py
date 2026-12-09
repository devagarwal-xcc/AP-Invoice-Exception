from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

Role = Literal["clerk", "manager", "requester"]
Status = Literal["pending", "active", "rejected"]


class UserOut(BaseModel):
    id: str
    name: str
    email: str
    role: Role
    status: Status
    createdAt: str
    decidedBy: str | None = None
    decidedAt: str | None = None


class UserCreate(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    email: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
    password: Annotated[str, StringConstraints(min_length=8, max_length=200, pattern=r".*\S.*")]  # not just spaces
    role: Role
    managerCode: str | None = None


class UserDecision(BaseModel):
    status: Literal["active", "rejected"]


class SessionCreate(BaseModel):
    email: str
    password: str


class SessionOut(BaseModel):
    user: UserOut
    token: str


class SignupOut(BaseModel):
    user: UserOut
    token: str | None = None


class WorkspaceVersion(BaseModel):
    version: int
    updatedAt: str


class WorkspaceOut(WorkspaceVersion):
    seededAt: str
    data: dict[str, Any]





class SettingsPatch(BaseModel):
    """Manager-editable rules. Only the fields sent are changed."""

    priceTolPct: float | None = Field(None, ge=0, le=100)
    priceTolAmt: float | None = Field(None, ge=0)
    qtyTolPct: float | None = Field(None, ge=0, le=100)
    autoApproveUnder: float | None = Field(None, ge=0)
    managerThreshold: float | None = Field(None, ge=0)
    dupSensitivity: Literal["Low", "Medium", "High"] | None = None
    followUpHours: float | None = Field(None, gt=0)
    autonomy: Literal["suggest", "auto"] | None = None
    escalationManager: str | None = Field(None, max_length=120)  # an active manager's name; empty = the first active manager
    label: str = Field("Rules", max_length=80)  # shown in the audit log, e.g. "Price tolerance"


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=10000)


class InvoiceAction(BaseModel):
    action: Literal["approve", "send", "escalate", "hold", "release", "reject", "override", "not_duplicate"]
    reason: str | None = Field(None, max_length=500)
    note: str | None = Field(None, max_length=500)
    alt: Literal["approve", "reject", "resolve"] | None = None


class BulkAction(BaseModel):
    action: Literal["approve"]
    invoiceIds: list[str] = Field(min_length=1, max_length=200)


class DraftPatch(BaseModel):
    to: str | None = Field(None, max_length=300)
    cc: str | None = Field(None, max_length=300)
    subject: str | None = Field(None, max_length=300)
    body: str | None = Field(None, max_length=10000)


class NewVendor(BaseModel):
    name: str = Field("", max_length=200)
    currency: Literal["USD", "EUR", "GBP"] = "USD"
    email: str = Field("", max_length=300)


class FormLine(BaseModel):
    description: str = Field(max_length=500)
    qty: float
    unitPrice: float


class DocForm(BaseModel):
    """What the reviewer confirmed on the review screen (the server re-validates it)."""

    type: Literal["invoice", "po", "grn"]
    vendorId: str = Field("", max_length=64)
    newVendor: NewVendor = NewVendor()
    number: str = Field("", max_length=100)
    poNo: str = Field("", max_length=100)
    date: str = Field("", max_length=10)
    receivedBy: str = Field("", max_length=200)
    currency: Literal["USD", "EUR", "GBP"] = "USD"
    terms: str = Field("Net 30", max_length=50)
    taxRate: float = Field(0, ge=0, le=100)
    requester: str = Field("", max_length=200)
    source: str = Field("Manual upload", max_length=100)
    lines: list[FormLine] = Field(max_length=200)
    edited: list[str] = Field([], max_length=50)


class DiscardIn(BaseModel):
    reason: str = Field("", max_length=500)


class ReplyIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class ThreadPatch(BaseModel):
    unread: Literal[False]  # the only thing a person can change: mark it read


class NotificationsRead(BaseModel):
    ids: list[str] | None = Field(None, max_length=500)  # omit to mark every notification read
