"""Storage for the shared invoice workspace: one table per record type (vendors, purchase orders, goods receipts,
invoices, threads, audit entries, feed, notifications, review documents) plus a one-row `workspace` table with the
version and the small shared settings.

The business rules (domain/*) keep working on the workspace *shape* they always used (a dict of collections), so
nothing about their behaviour changed and every parity test still guards them. This module is the only place that
knows how that shape maps to tables:

  load(db)            tables  -> workspace dict (+ version)
  save(db, state, d)  workspace dict -> tables, writing ONLY the records that changed (diff by record key)
  replace_all(...)    reseed: every row replaced

Records are stored as JSON next to a few typed, indexed columns (status, vendor, PO number, received time) that
queries filter and sort on. Insertion order is part of the data's meaning (newest-first feed, oldest-first audit
trail), so each row carries a `seq` that load() uses to rebuild the original order.

Commands are serialised by the row lock on the `workspace` row (load(lock=True)); a save always follows a locked load.
"""
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .errors import ApiError
from .models import (
    AuditEntryRow, FeedItemRow, GoodsReceiptRow, InvoiceRow, NotificationRow, PurchaseOrderRow, ReviewDocumentRow, ThreadRow, VendorRow, Workspace, now_iso,
)

Dict = dict[str, Any]
META_KEYS = ("settings", "catalog", "history", "yesterday", "counters")


@dataclass(frozen=True)
class Collection:
    key: str  # the collection's name in the workspace dict
    model: type
    pk: str  # attribute holding the record's key
    kind: Literal["dict", "append", "prepend"]  # dict keyed by id | list, oldest first | list, newest first
    record_id: Callable[[Dict], str]  # key of a record inside a list collection
    columns: Callable[[Dict, str], Dict]  # typed columns derived from (record, key)


COLLECTIONS: tuple[Collection, ...] = (
    Collection("vendors", VendorRow, "id", "dict", lambda r: r["id"], lambda r, k: {}),
    Collection("pos", PurchaseOrderRow, "no", "dict", lambda r: r["no"], lambda r, k: {"vendor_id": r["vendorId"]}),
    Collection("grns", GoodsReceiptRow, "po_no", "dict", lambda r: r["poNo"], lambda r, k: {}),
    Collection("invoices", InvoiceRow, "id", "dict", lambda r: r["id"], lambda r, k: {
        "vendor_id": r["vendorId"], "status": r["status"], "po_no": r.get("poNo"), "exception_type": r.get("exceptionType"), "received_at": int(r["receivedAt"])}),
    Collection("threads", ThreadRow, "id", "append", lambda r: r["id"], lambda r, k: {"invoice_id": r["invoiceId"], "status": r["status"]}),
    Collection("audit", AuditEntryRow, "id", "append", lambda r: r["id"], lambda r, k: {"invoice_id": r["invoiceId"], "ts": int(r["timestamp"])}),
    Collection("feed", FeedItemRow, "id", "prepend", lambda r: r["id"], lambda r, k: {}),
    Collection("notifications", NotificationRow, "id", "prepend", lambda r: r["id"], lambda r, k: {}),
    Collection("documents", ReviewDocumentRow, "id", "prepend", lambda r: r["id"], lambda r, k: {"status": r["status"]}),
)


@dataclass
class State:
    """A snapshot of the workspace: its version and the assembled data. Callers copy `data` before changing it."""

    version: int
    updated_at: str
    seeded_at: str
    data: Dict = field(default_factory=dict)


def _meta(db: Session, lock: bool) -> Workspace:
    meta = db.get(Workspace, 1, with_for_update=lock)
    if meta is None:
        raise ApiError(503, "Workspace is not initialised")
    return meta


def load(db: Session, lock: bool = False) -> State:
    meta = _meta(db, lock)
    data: Dict = {}
    for c in COLLECTIONS:
        order = c.model.seq.desc() if c.kind == "prepend" else c.model.seq.asc()
        rows = db.scalars(select(c.model).order_by(order)).all()
        data[c.key] = {getattr(r, c.pk): r.data for r in rows} if c.kind == "dict" else [r.data for r in rows]
    for k in META_KEYS:
        data[k] = getattr(meta, k)
    return State(meta.version, meta.updated_at, meta.seeded_at, data)


def version(db: Session) -> int:
    meta = db.get(Workspace, 1)
    return meta.version if meta else 0


def _items(c: Collection, coll: Any) -> list[tuple[str, Dict]]:
    return list(coll.items()) if c.kind == "dict" else [(c.record_id(r), r) for r in coll]


def save(db: Session, state: State, after: Dict) -> None:
    """Write the difference between `state.data` (as loaded) and `after`. Bumps the version. The caller commits."""
    meta = _meta(db, lock=False)
    for c in COLLECTIONS:
        before = dict(_items(c, state.data[c.key]))
        items = _items(c, after[c.key])
        seen = {k for k, _ in items}
        changed = [(k, r) for k, r in items if k not in before or before[k] != r]
        removed = [k for k in before if k not in seen]
        new = [(k, r) for k, r in changed if k not in before]
        if new:
            top = db.scalar(select(func.coalesce(func.max(c.model.seq), 0))) or 0
            order = list(reversed(new)) if c.kind == "prepend" else new  # newest-first lists: the head is the newest row
            seq_of = {k: top + i + 1 for i, (k, _) in enumerate(order)}
        for k, r in changed:
            if k in before:
                row = db.get(c.model, k)
                row.data = r
                for col, v in c.columns(r, k).items():
                    setattr(row, col, v)
            else:
                db.add(c.model(**{c.pk: k, "seq": seq_of[k], "data": r, **c.columns(r, k)}))
        if removed:
            db.execute(delete(c.model).where(getattr(c.model, c.pk).in_(removed)))
    for k in META_KEYS:
        if state.data.get(k) != after.get(k):
            setattr(meta, k, after[k])
    meta.version, meta.updated_at = state.version + 1, now_iso()
    state.version, state.updated_at, state.data = meta.version, meta.updated_at, after


def replace_all(db: Session, data: Dict, previous_version: int = 0) -> State:
    """Reseed: every record row is replaced by the given data. (Used for the demo seed and 'Reset demo'.)"""
    now = now_iso()
    meta = db.get(Workspace, 1)
    if meta is None:
        meta = Workspace(id=1, version=0, updated_at=now, seeded_at=now)
        db.add(meta)
    for c in COLLECTIONS:
        db.execute(delete(c.model))
        items = _items(c, data.get(c.key, {} if c.kind == "dict" else []))
        order = list(reversed(items)) if c.kind == "prepend" else items
        for i, (k, r) in enumerate(order, start=1):
            db.add(c.model(**{c.pk: k, "seq": i, "data": r, **c.columns(r, k)}))
    for k in META_KEYS:
        setattr(meta, k, data.get(k) or {})
    meta.version, meta.updated_at, meta.seeded_at = previous_version + 1, now, now
    db.flush()
    return State(meta.version, now, now, data)


# ---- Per-record reads (SQL, using the indexed columns) -------------------------------------------------------

def invoice(db: Session, invoice_id: str) -> Dict | None:
    row = db.get(InvoiceRow, invoice_id)
    return row.data if row else None


def invoices(db: Session, status: str | None = None, vendor_id: str | None = None, limit: int | None = None, offset: int = 0) -> tuple[list[Dict], int]:
    """One page of invoices, newest first, and the total number matching (before paging)."""
    q = select(InvoiceRow)
    if status:
        q = q.where(func.lower(InvoiceRow.status) == status.lower())
    if vendor_id:
        q = q.where(InvoiceRow.vendor_id == vendor_id)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    q = q.order_by(InvoiceRow.received_at.desc(), InvoiceRow.seq.desc()).offset(offset)
    if limit is not None:
        q = q.limit(limit)
    return [r.data for r in db.scalars(q)], total


def count_invoices(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(InvoiceRow)) or 0


def vendors(db: Session) -> list[Dict]:
    return [r.data for r in db.scalars(select(VendorRow).order_by(VendorRow.seq))]


def vendor(db: Session, vendor_id: str) -> Dict | None:
    row = db.get(VendorRow, vendor_id)
    return row.data if row else None


def purchase_order(db: Session, no: str) -> Dict | None:
    row = db.get(PurchaseOrderRow, no)
    return row.data if row else None


def purchase_orders(db: Session) -> list[Dict]:
    return [r.data for r in db.scalars(select(PurchaseOrderRow).order_by(PurchaseOrderRow.seq))]


def goods_receipts(db: Session) -> list[Dict]:
    return [r.data for r in db.scalars(select(GoodsReceiptRow).order_by(GoodsReceiptRow.seq))]


def goods_receipt(db: Session, po_no: str) -> Dict | None:
    row = db.get(GoodsReceiptRow, po_no)
    return row.data if row else None


def threads_for(db: Session, invoice_id: str) -> list[Dict]:
    return [r.data for r in db.scalars(select(ThreadRow).where(ThreadRow.invoice_id == invoice_id).order_by(ThreadRow.seq))]


def audit_for(db: Session, invoice_id: str) -> list[Dict]:
    return [r.data for r in db.scalars(select(AuditEntryRow).where(AuditEntryRow.invoice_id == invoice_id).order_by(AuditEntryRow.ts, AuditEntryRow.seq))]


