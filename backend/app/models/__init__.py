"""Database models (SQLAlchemy), one module per table group. Importing this package registers every table
on ``Base.metadata`` (Alembic and the tests rely on that)."""

from app.models.activity import AuditEntryRow, FeedItemRow, NotificationRow
from app.models.communication import MessageRow, ThreadRow
from app.models.document import DocumentRow
from app.models.idempotency import IdempotencyKeyRow
from app.models.invoice import InvoiceLineRow, InvoiceRow
from app.models.purchasing import GoodsReceiptLineRow, GoodsReceiptRow, PurchaseOrderLineRow, PurchaseOrderRow
from app.models.settings import (
    AgentSettingsRow,
    CounterRow,
    DemoInvoiceTemplateRow,
    EmailTemplateRow,
    ReportBaselineRow,
)
from app.models.vendor import VendorRow
from app.models.workspace import WorkspaceRevisionRow

__all__ = [
    "AgentSettingsRow",
    "AuditEntryRow",
    "CounterRow",
    "DemoInvoiceTemplateRow",
    "DocumentRow",
    "EmailTemplateRow",
    "FeedItemRow",
    "IdempotencyKeyRow",
    "GoodsReceiptLineRow",
    "GoodsReceiptRow",
    "InvoiceLineRow",
    "InvoiceRow",
    "MessageRow",
    "NotificationRow",
    "PurchaseOrderLineRow",
    "PurchaseOrderRow",
    "ReportBaselineRow",
    "ThreadRow",
    "VendorRow",
    "WorkspaceRevisionRow",
]
