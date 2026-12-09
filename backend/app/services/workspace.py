"""Reading suppliers, purchase orders, goods receipts, threads, requests, documents, audit, feed, notifications,
settings and reports."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db.convert import (
    audit_from_row,
    document_from_row,
    feed_from_row,
    grn_from_row,
    notification_from_row,
    po_from_row,
    thread_from_row,
    vendor_from_row,
)
from app.db.state_io import invoice_from_row, load_state
from app.engine.agent import compute_kpis
from app.engine.models import GoodsReceipt, PurchaseOrder, Vendor
from app.engine.selectors import (
    acceptance,
    exceptions_by_type,
    needs_attention,
    resolved_per_day,
    unread_threads,
    weekly_reports,
)
from app.engine.state import AppNotification, AuditEntry, DocRecord, FeedItem, Thread
from app.models import (
    AuditEntryRow,
    DocumentRow,
    FeedItemRow,
    GoodsReceiptRow,
    InvoiceRow,
    NotificationRow,
    PurchaseOrderRow,
    ThreadRow,
    VendorRow,
)
from app.schemas.common import Page
from app.schemas.invoices import RequesterRequest, RequestLine
from app.schemas.reports import Dashboard, Reports

# ---- suppliers, purchase orders, goods receipts --------------------------------------------------------------


def list_vendors(session: Session) -> list[Vendor]:
    return [vendor_from_row(v) for v in session.scalars(select(VendorRow).order_by(VendorRow.name))]


def get_vendor(session: Session, vendor_id: str) -> Vendor | None:
    row = session.get(VendorRow, vendor_id)
    return vendor_from_row(row) if row else None


def list_purchase_orders(session: Session, vendor_id: str | None, limit: int, offset: int) -> Page[PurchaseOrder]:
    stmt = select(PurchaseOrderRow)
    if vendor_id:
        stmt = stmt.where(PurchaseOrderRow.vendor_id == vendor_id)
    total = session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = session.scalars(
        stmt.options(selectinload(PurchaseOrderRow.lines))
        .order_by(PurchaseOrderRow.created_at.desc(), PurchaseOrderRow.no.desc())
        .limit(limit)
        .offset(offset)
    )
    return Page[PurchaseOrder](items=[po_from_row(p) for p in rows], total=total or 0, limit=limit, offset=offset)


def get_purchase_order(session: Session, po_no: str) -> PurchaseOrder | None:
    row = session.get(PurchaseOrderRow, po_no, options=[selectinload(PurchaseOrderRow.lines)])
    return po_from_row(row) if row else None


def list_goods_receipts(session: Session, waiting_only: bool, limit: int, offset: int) -> Page[GoodsReceipt]:
    stmt = select(GoodsReceiptRow)
    if waiting_only:  # received before its purchase order exists
        stmt = stmt.where(~select(PurchaseOrderRow.no).where(PurchaseOrderRow.no == GoodsReceiptRow.po_no).exists())
    total = session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = session.scalars(
        stmt.options(selectinload(GoodsReceiptRow.lines))
        .order_by(GoodsReceiptRow.received_at.desc(), GoodsReceiptRow.po_no)
        .limit(limit)
        .offset(offset)
    )
    return Page[GoodsReceipt](items=[grn_from_row(g) for g in rows], total=total or 0, limit=limit, offset=offset)


def get_goods_receipt(session: Session, po_no: str) -> GoodsReceipt | None:
    row = session.get(GoodsReceiptRow, po_no, options=[selectinload(GoodsReceiptRow.lines)])
    return grn_from_row(row) if row else None


# ---- communications ------------------------------------------------------------------------------------------


def list_threads(
    session: Session, invoice_id: str | None = None, status: str | None = None, counterpart: str | None = None
) -> list[Thread]:
    stmt = select(ThreadRow).options(selectinload(ThreadRow.messages))
    if invoice_id:
        stmt = stmt.where(ThreadRow.invoice_id == invoice_id)
    if status:
        stmt = stmt.where(ThreadRow.status == status)
    if counterpart:
        stmt = stmt.where(ThreadRow.counterpart_type == "requester", ThreadRow.counterpart_name == counterpart)
    threads = [thread_from_row(t) for t in session.scalars(stmt.order_by(ThreadRow.position))]
    # newest activity first, like the Communications page
    threads.sort(key=lambda t: -(t.messages[-1].ts if t.messages else t.last_outbound_at))
    return threads


def get_thread(session: Session, thread_id: str) -> Thread | None:
    row = session.get(ThreadRow, thread_id, options=[selectinload(ThreadRow.messages)])
    return thread_from_row(row) if row else None


def requester_requests(session: Session, requester_name: str) -> list[RequesterRequest]:
    """What Accounts Payable asked this requester: items and quantities only, never prices."""
    out = []
    for t in list_threads(session, counterpart=requester_name):
        row = session.get(InvoiceRow, t.invoice_id, options=[selectinload(InvoiceRow.lines)])
        inv = invoice_from_row(row)
        vendor = session.get(VendorRow, inv.vendor_id)
        needs_answer = inv.awaiting_reply and t.status != "Closed"
        out.append(
            RequesterRequest(
                thread=t,
                invoice_id=inv.id,
                vendor_name=vendor.name,
                vendor_ref=inv.vendor_ref,
                invoice_date=inv.invoice_date,
                po_no=inv.po_no,
                kind="po" if inv.exception_type == "Missing PO" else "grn",
                status="Action needed" if inv.awaiting_reply else "Answered",
                needs_answer=needs_answer,
                items=[RequestLine(description=ln.description, qty=ln.qty) for ln in inv.lines],
            )
        )
    return out


# ---- documents, audit, feed, notifications -------------------------------------------------------------------


def list_documents(session: Session, status: str | None, doc_type: str | None) -> list[DocRecord]:
    stmt = select(DocumentRow)
    if status:
        stmt = stmt.where(DocumentRow.status == status)
    if doc_type:
        stmt = stmt.where(DocumentRow.type == doc_type)
    return [document_from_row(d) for d in session.scalars(stmt.order_by(DocumentRow.uploaded_at.desc()))]


def get_document(session: Session, doc_id: str) -> DocRecord | None:
    row = session.get(DocumentRow, doc_id)
    return document_from_row(row) if row else None


def list_audit(
    session: Session, subject_id: str | None, actor_role: str | None, limit: int, offset: int
) -> Page[AuditEntry]:
    stmt = select(AuditEntryRow)
    if subject_id:
        stmt = stmt.where(AuditEntryRow.subject_id == subject_id)
    if actor_role:
        stmt = stmt.where(AuditEntryRow.role == actor_role)
    total = session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = session.scalars(
        stmt.order_by(AuditEntryRow.timestamp.desc(), AuditEntryRow.position.desc()).limit(limit).offset(offset)
    )
    return Page[AuditEntry](items=[audit_from_row(a) for a in rows], total=total or 0, limit=limit, offset=offset)


def list_feed(session: Session, limit: int) -> list[FeedItem]:
    rows = session.scalars(select(FeedItemRow).order_by(FeedItemRow.position).limit(limit))
    return [feed_from_row(f) for f in rows]


def list_notifications(session: Session, unread_only: bool) -> list[AppNotification]:
    stmt = select(NotificationRow)
    if unread_only:
        stmt = stmt.where(NotificationRow.read.is_(False))
    return [notification_from_row(n) for n in session.scalars(stmt.order_by(NotificationRow.position))]


# ---- dashboard and reports -----------------------------------------------------------------------------------
# These figures need most of the workspace, so they load it whole. Fine at demo and small-team scale; move the
# heavy parts to SQL aggregates when volumes grow.


def dashboard(session: Session, role: str, now: float) -> Dashboard:
    s = load_state(session)
    return Dashboard(
        kpis=compute_kpis(s, now),
        yesterday=s.yesterday,
        needs_attention=needs_attention(s, role, now),
        exceptions_by_type=exceptions_by_type(s),
        resolved_per_day=resolved_per_day(s, now),
        unread_threads=unread_threads(s),
        recent_activity=s.feed[:16],
    )


def reports(session: Session, now: float) -> Reports:
    s = load_state(session)
    return Reports(**weekly_reports(s, now), acceptance=acceptance(s), exceptions_by_type=exceptions_by_type(s))


def load_workspace(session: Session):
    """The whole workspace state (for the document review form and its checks)."""
    from app.db.state_io import load_state

    return load_state(session)
