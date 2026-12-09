"""Reading invoices: the filtered, sorted, paginated list, one invoice with everything around it, and the queue."""

import time
from datetime import date

from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.db.convert import audit_from_row, grn_from_row, po_from_row, thread_from_row, vendor_from_row
from app.db.state_io import invoice_from_row
from app.engine.models import Invoice, Vendor
from app.engine.policy import (
    age_hours,
    agent_action_text,
    amount_usd,
    is_open,
    primary_action,
    priority,
    sla_level,
    status_label,
)
from app.engine.selectors import EXCEPTION_TYPES
from app.models import AuditEntryRow, GoodsReceiptRow, InvoiceRow, PurchaseOrderRow, ThreadRow, VendorRow
from app.schemas.common import Page
from app.schemas.invoices import Action, InvoiceDetail, InvoiceSummary, Queue, QueueItem

FX_SQL = case((InvoiceRow.currency == "EUR", 1.08), (InvoiceRow.currency == "GBP", 1.27), else_=1.0)
AMOUNT_USD_SQL = InvoiceRow.total * FX_SQL

SORT_COLUMNS = {
    "id": InvoiceRow.id,
    "vendor": VendorRow.name,
    "amount": AMOUNT_USD_SQL,
    "currency": InvoiceRow.currency,
    "received": InvoiceRow.received_at,
    "po": func.coalesce(InvoiceRow.po_no, ""),
    "status": InvoiceRow.status,
}


def summarize(inv: Invoice, vendor_name: str, now: float) -> InvoiceSummary:
    return InvoiceSummary(
        id=inv.id,
        vendor_id=inv.vendor_id,
        vendor_name=vendor_name,
        vendor_ref=inv.vendor_ref,
        currency=inv.currency,
        total=inv.total,
        amount_usd=amount_usd(inv),
        invoice_date=inv.invoice_date,
        received_at=inv.received_at,
        due_date=inv.due_date,
        po_no=inv.po_no,
        requester=inv.requester,
        status=inv.status,
        status_label=status_label(inv),
        agent_action=agent_action_text(inv),
        exception_type=inv.exception_type,
        approval=inv.approval,
        escalated=inv.escalated,
        awaiting_reply=inv.awaiting_reply,
        confidence=inv.cls.confidence if inv.cls else None,
        confidence_level=inv.cls.confidence_level if inv.cls else None,
        age_hours=age_hours(inv, now),
        sla_level=sla_level(inv, now),
    )


def _local_day_start(d: date) -> float:
    return time.mktime(d.timetuple()) * 1000


def _base_query() -> Select:
    return (
        select(InvoiceRow, VendorRow.name)
        .join(VendorRow, VendorRow.id == InvoiceRow.vendor_id)
        .options(selectinload(InvoiceRow.lines))
    )


def list_invoices(
    session: Session,
    now: float,
    *,
    q: str | None = None,
    statuses: list[str] | None = None,
    vendor_id: str | None = None,
    exception_type: str | None = None,
    received_from: date | None = None,
    received_to: date | None = None,
    min_amount_usd: float | None = None,
    max_amount_usd: float | None = None,
    sort: str = "-received",
    limit: int = 50,
    offset: int = 0,
) -> Page[InvoiceSummary]:
    stmt = _base_query()
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(InvoiceRow.id).like(like),
                func.lower(VendorRow.name).like(like),
                func.lower(func.coalesce(InvoiceRow.po_no, "")).like(like),
                func.lower(InvoiceRow.vendor_ref).like(like),
            )
        )
    if statuses:
        stmt = stmt.where(InvoiceRow.status.in_(statuses))
    if vendor_id:
        stmt = stmt.where(InvoiceRow.vendor_id == vendor_id)
    if exception_type:
        stmt = stmt.where(InvoiceRow.exception_type == exception_type)
    if received_from:
        stmt = stmt.where(InvoiceRow.received_at >= _local_day_start(received_from))
    if received_to:  # inclusive: the whole day
        stmt = stmt.where(InvoiceRow.received_at < _local_day_start(received_to) + 86_400_000)
    if min_amount_usd is not None:
        stmt = stmt.where(min_amount_usd <= AMOUNT_USD_SQL)
    if max_amount_usd is not None:
        stmt = stmt.where(max_amount_usd >= AMOUNT_USD_SQL)

    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    key = sort.lstrip("-")
    column = SORT_COLUMNS[key]
    order = column.desc() if sort.startswith("-") else column.asc()
    rows = session.execute(
        stmt.order_by(order, InvoiceRow.received_at, InvoiceRow.id).limit(limit).offset(offset)
    ).all()
    items = [summarize(invoice_from_row(r), name, now) for r, name in rows]
    return Page[InvoiceSummary](items=items, total=total or 0, limit=limit, offset=offset)


def get_invoice(session: Session, invoice_id: str) -> Invoice | None:
    row = session.get(InvoiceRow, invoice_id, options=[selectinload(InvoiceRow.lines)])
    return invoice_from_row(row) if row else None


def invoice_detail(session: Session, invoice_id: str, role: str, now: float) -> InvoiceDetail | None:
    inv = get_invoice(session, invoice_id)
    if inv is None:
        return None
    vendor: Vendor = vendor_from_row(session.get(VendorRow, inv.vendor_id))
    po_row = (
        session.get(PurchaseOrderRow, inv.po_no, options=[selectinload(PurchaseOrderRow.lines)]) if inv.po_no else None
    )
    # The goods receipt is keyed by the PO number and may exist before the PO does.
    grn_row = (
        session.get(GoodsReceiptRow, inv.po_no, options=[selectinload(GoodsReceiptRow.lines)])
        if inv.po_no and po_row
        else None
    )
    threads = session.scalars(
        select(ThreadRow)
        .where(ThreadRow.invoice_id == invoice_id)
        .options(selectinload(ThreadRow.messages))
        .order_by(ThreadRow.position)
    )
    audit = session.scalars(
        select(AuditEntryRow).where(AuditEntryRow.subject_id == invoice_id).order_by(AuditEntryRow.position)
    )
    original = get_invoice(session, inv.duplicate_of) if inv.duplicate_of else None
    return InvoiceDetail(
        invoice=inv,
        summary=summarize(inv, vendor.name, now),
        vendor=vendor,
        purchase_order=po_from_row(po_row) if po_row else None,
        goods_receipt=grn_from_row(grn_row) if grn_row else None,
        duplicate_of_invoice=original,
        threads=[thread_from_row(t) for t in threads],
        audit_entries=[audit_from_row(a) for a in audit],
        primary_action=Action.model_validate(primary_action(inv, role)),
        priority=priority(inv, now),
    )


def queue(session: Session, role: str, now: float, exception_type: str | None = None) -> Queue:
    """Open invoices, highest priority first (amount in USD x age), with the caller's main action."""
    open_rows = session.execute(
        _base_query()
        .where(
            or_(
                InvoiceRow.status.in_(("Exception", "On hold")),
                (InvoiceRow.status == "Matched") & InvoiceRow.approval.is_(None),
            )
        )
        .order_by(InvoiceRow.received_at, InvoiceRow.id)
    ).all()
    entries = [(invoice_from_row(r), name) for r, name in open_rows]
    entries = [(inv, name) for inv, name in entries if is_open(inv)]
    counts = {
        "all": len(entries),
        **{t: sum(1 for inv, _ in entries if inv.exception_type == t) for t in EXCEPTION_TYPES},
    }
    if exception_type:
        entries = [(inv, name) for inv, name in entries if inv.exception_type == exception_type]
    entries.sort(key=lambda e: -priority(e[0], now))
    items = [
        QueueItem(
            rank=rank,
            priority=priority(inv, now),
            action=Action.model_validate(primary_action(inv, role)),
            invoice=summarize(inv, name, now),
            reasoning_steps=inv.cls.reasoning_steps if inv.cls else [],
            diagnosis=inv.cls.diagnosis if inv.cls else "",
            recommended_action=inv.cls.recommended_action if inv.cls else "",
        )
        for rank, (inv, name) in enumerate(entries, 1)
    ]
    return Queue(items=items, counts=counts)
