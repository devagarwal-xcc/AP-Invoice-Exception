"""Database rows → domain models (the engine's camelCase Pydantic models)."""

from app.engine.models import GoodsReceipt, PurchaseOrder, Settings, Vendor
from app.engine.state import AppNotification, AuditEntry, DocRecord, FeedItem, Thread
from app.models import (
    AgentSettingsRow,
    AuditEntryRow,
    DocumentRow,
    EmailTemplateRow,
    FeedItemRow,
    GoodsReceiptRow,
    NotificationRow,
    PurchaseOrderRow,
    ThreadRow,
    VendorRow,
)

TEMPLATE_KEYS = ("price", "qty", "grn", "po", "duplicate")


def columns(row, exclude: set[str] = frozenset()) -> dict:
    """A row's column values by attribute name (snake_case), for models that populate by name."""
    return {c.key: getattr(row, c.key) for c in row.__mapper__.column_attrs if c.key not in exclude}


def vendor_from_row(v: VendorRow) -> Vendor:
    return Vendor(
        id=v.id,
        name=v.name,
        currency=v.currency,
        contact=v.contact,
        email=v.email,
        country=v.country,
        address=v.address,
        ref_prefix=v.ref_prefix,
    )


def po_from_row(p: PurchaseOrderRow) -> PurchaseOrder:
    return PurchaseOrder(
        no=p.no,
        vendor_id=p.vendor_id,
        requester=p.requester,
        created_at=p.created_at,
        lines=[{"description": ln.description, "qty": ln.qty, "unitPrice": ln.unit_price} for ln in p.lines],
    )


def grn_from_row(g: GoodsReceiptRow) -> GoodsReceipt:
    return GoodsReceipt(
        no=g.no,
        po_no=g.po_no,
        received_at=g.received_at,
        posted_by=g.posted_by,
        lines=[{"description": ln.description, "qtyReceived": ln.qty_received} for ln in g.lines],
    )


def thread_from_row(t: ThreadRow) -> Thread:
    return Thread(
        id=t.id,
        invoice_id=t.invoice_id,
        counterpart_name=t.counterpart_name,
        counterpart_email=t.counterpart_email,
        counterpart_type=t.counterpart_type,
        subject=t.subject,
        status=t.status,
        unread=t.unread,
        last_outbound_at=t.last_outbound_at,
        messages=[columns(m, exclude={"thread_id", "position"}) for m in t.messages],
    )


def document_from_row(d: DocumentRow) -> DocRecord:
    return DocRecord.model_validate(columns(d, exclude={"position"}))


def audit_from_row(a: AuditEntryRow) -> AuditEntry:
    return AuditEntry(
        id=a.id,
        invoice_id=a.subject_id,
        actor=a.actor,
        role=a.role,
        timestamp=a.timestamp,
        action=a.action,
        reason=a.reason,
        outcome=a.outcome,
    )


def feed_from_row(f: FeedItemRow) -> FeedItem:
    return FeedItem.model_validate(columns(f, exclude={"position"}))


def notification_from_row(n: NotificationRow) -> AppNotification:
    return AppNotification.model_validate(columns(n, exclude={"position"}))


def settings_from_rows(st: AgentSettingsRow, templates: list[EmailTemplateRow]) -> Settings:
    by_key = {t.key: t for t in templates}
    return Settings(
        price_tol_pct=st.price_tol_pct,
        price_tol_amt=st.price_tol_amt,
        qty_tol_pct=st.qty_tol_pct,
        auto_approve_under=st.auto_approve_under,
        manager_threshold=st.manager_threshold,
        dup_sensitivity=st.dup_sensitivity,
        follow_up_hours=st.follow_up_hours,
        autonomy=st.autonomy,
        templates={
            k: {"name": by_key[k].name, "subject": by_key[k].subject, "body": by_key[k].body}
            for k in TEMPLATE_KEYS
            if k in by_key
        },
    )
