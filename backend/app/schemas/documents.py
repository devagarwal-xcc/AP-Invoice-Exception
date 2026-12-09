"""Document upload, review and confirm: request bodies and responses (camelCase JSON)."""

from pydantic import Field

from app.engine.documents import Check, DocForm
from app.engine.models import Model
from app.engine.state import DocRecord
from app.schemas.commands import Body, Notice
from app.schemas.invoices import InvoiceDetail


class DocumentReview(Model):
    """A document with its pre-filled review form and the live checks on that form."""

    document: DocRecord
    form: DocForm
    checks: list[Check]


class DocumentConfirmResult(Model):
    notice: Notice
    document: DocRecord
    summary: str
    rechecked: list[str] = Field(description="Invoices the agent re-checked because a PO or goods receipt arrived")
    invoice: InvoiceDetail | None = Field(None, description="The invoice created from the document, if it is one")


class DiscardRequest(Body):
    reason: str = Field("", max_length=2000)


class DocumentDiscardResult(Model):
    notice: Notice
    document: DocRecord


class ReaderInfo(Model):
    """How the server reads documents (shown on the Upload page)."""

    readers: list[str]
    ocr: bool
    ocr_engine: str | None
    max_upload_mb: int
    accepted: list[str]


class SampleFile(Model):
    file: str
    type: str
    format: str
    number: str


class SampleSet(Model):
    id: str
    title: str
    description: str
    steps: list[str]
    expect: str
    files: list[SampleFile]
