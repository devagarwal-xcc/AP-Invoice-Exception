"""Read-only REST views over the workspace data (for inspection and other clients).

GET /vendors, /vendors/{id}, /purchase-orders, /purchase-orders/{no}, /goods-receipts, /goods-receipts/{no},
GET /invoices?status=&vendorId=, /invoices/{id}, /threads?invoiceId=, /audit-entries?invoiceId=,
GET /settings, GET /catalog
"""
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response

from ..deps import DB, STAFF, CurrentUser
from ..errors import ApiError
from .. import workspace_store as store
from .workspace import get_ws

router = APIRouter(tags=["resources"], dependencies=[STAFF])
# Threads are the Communication section, the only one requesters may read.
threads_router = APIRouter(tags=["resources"])


def _data(db) -> dict[str, Any]:
    return get_ws(db).data


def _item(coll: dict[str, Any], key: str, label: str) -> Any:
    if key not in coll:
        raise ApiError(404, f"{label} {key} not found")
    return coll[key]


def _found(rec: Any, label: str, key: str) -> Any:
    if rec is None:
        raise ApiError(404, f"{label} {key} not found")
    return rec


# These read straight from the record tables (indexed columns), not from the whole workspace.

@router.get("/vendors")
def list_vendors(db: DB, _u: CurrentUser):
    return store.vendors(db)


@router.get("/vendors/{vendor_id}")
def get_vendor(vendor_id: str, db: DB, _u: CurrentUser):
    return _found(store.vendor(db, vendor_id), "Vendor", vendor_id)


@router.get("/purchase-orders")
def list_pos(db: DB, _u: CurrentUser):
    return store.purchase_orders(db)


@router.get("/purchase-orders/{po_no}")
def get_po(po_no: str, db: DB, _u: CurrentUser):
    return _found(store.purchase_order(db, po_no), "Purchase order", po_no)


@router.get("/goods-receipts")
def list_grns(db: DB, _u: CurrentUser):
    return store.goods_receipts(db)


@router.get("/goods-receipts/{po_no}")
def get_grn(po_no: str, db: DB, _u: CurrentUser):
    return _found(store.goods_receipt(db, po_no), "Goods receipt for PO", po_no)


def _summary(vendor_names: dict[str, str], i: dict[str, Any]) -> dict[str, Any]:
    from datetime import datetime, timezone

    return {
        "id": i["id"],
        "vendor": vendor_names.get(i["vendorId"]),
        "vendorRef": i.get("vendorRef"),
        "amount": i.get("total"),
        "currency": i.get("currency"),
        "receivedAt": datetime.fromtimestamp(i["receivedAt"] / 1000, timezone.utc).isoformat().replace("+00:00", "Z"),
        "poNo": i.get("poNo"),
        "status": i.get("status"),
        "exceptionType": i.get("exceptionType"),
        "approval": i.get("approval"),
        "escalated": i.get("escalated"),
        "resolution": i.get("resolution"),
    }


@router.get("/invoices")
def list_invoices(db: DB, _u: CurrentUser, response: Response, status: str | None = None, vendorId: str | None = None,
                  limit: Annotated[int, Query(ge=1, le=1000)] = 100, offset: Annotated[int, Query(ge=0)] = 0):
    """Newest first. Paged: `limit` (default 100, max 1000) and `offset`; the total is in the X-Total-Count header."""
    names = {v["id"]: v["name"] for v in store.vendors(db)}
    rows, total = store.invoices(db, status, vendorId, limit, offset)
    response.headers["X-Total-Count"] = str(total)
    return [_summary(names, i) for i in rows]


@router.get("/invoices/{invoice_id}")
def get_invoice(invoice_id: str, db: DB, _u: CurrentUser):
    inv = _found(store.invoice(db, invoice_id), "Invoice", invoice_id)
    po = store.purchase_order(db, inv["poNo"]) if inv.get("poNo") else None
    return {
        "invoice": inv,
        "vendor": store.vendor(db, inv["vendorId"]),
        "po": po,
        "grn": store.goods_receipt(db, po["no"]) if po else None,
        "threads": store.threads_for(db, invoice_id),
        "audit": store.audit_for(db, invoice_id),
    }


@threads_router.get("/threads")
def list_threads(db: DB, user: CurrentUser, invoiceId: str | None = None):
    """Staff see every thread; a requester sees only the requests addressed to them."""
    return [
        t for t in _data(db)["threads"]
        if (not invoiceId or t["invoiceId"] == invoiceId) and (user.role != "requester" or t["counterpartEmail"].lower() == user.email.lower())
    ]


@router.get("/audit-entries")
def list_audit(db: DB, _u: CurrentUser, invoiceId: str | None = None):
    return [a for a in _data(db)["audit"] if not invoiceId or a["invoiceId"] == invoiceId]


@router.get("/settings")
def read_settings(db: DB, _u: CurrentUser):
    return _data(db)["settings"]


@router.get("/catalog")
def read_catalog(db: DB, _u: CurrentUser):
    return _data(db)["catalog"]

