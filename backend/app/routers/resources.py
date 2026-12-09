"""Read-only REST views over the workspace data (for inspection and other clients).

GET /vendors, /vendors/{id}, /purchase-orders, /purchase-orders/{no}, /goods-receipts, /goods-receipts/{no},
GET /invoices?status=&vendorId=, /invoices/{id}, /threads?invoiceId=, /audit-entries?invoiceId=,
GET /settings, PUT /settings (manager), GET /catalog
"""
import copy
import time
from typing import Annotated, Any

from fastapi import APIRouter

from ..deps import DB, STAFF, CurrentUser, require_roles
from ..domain.agent import add_feed, reclassify_all
from ..errors import ApiError
from ..models import User, now_iso
from ..schemas import SettingsPatch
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


@router.get("/vendors")
def list_vendors(db: DB, _u: CurrentUser):
    return list(_data(db)["vendors"].values())


@router.get("/vendors/{vendor_id}")
def get_vendor(vendor_id: str, db: DB, _u: CurrentUser):
    return _item(_data(db)["vendors"], vendor_id, "Vendor")


@router.get("/purchase-orders")
def list_pos(db: DB, _u: CurrentUser):
    return list(_data(db)["pos"].values())


@router.get("/purchase-orders/{po_no}")
def get_po(po_no: str, db: DB, _u: CurrentUser):
    return _item(_data(db)["pos"], po_no, "Purchase order")


@router.get("/goods-receipts")
def list_grns(db: DB, _u: CurrentUser):
    return list(_data(db)["grns"].values())


@router.get("/goods-receipts/{po_no}")
def get_grn(po_no: str, db: DB, _u: CurrentUser):
    return _item(_data(db)["grns"], po_no, "Goods receipt for PO")


def _summary(d: dict[str, Any], i: dict[str, Any]) -> dict[str, Any]:
    from datetime import datetime, timezone

    return {
        "id": i["id"],
        "vendor": d["vendors"].get(i["vendorId"], {}).get("name"),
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
def list_invoices(db: DB, _u: CurrentUser, status: str | None = None, vendorId: str | None = None):
    d = _data(db)
    rows = [
        i
        for i in d["invoices"].values()
        if (not status or i["status"].lower() == status.lower()) and (not vendorId or i["vendorId"] == vendorId)
    ]
    rows.sort(key=lambda i: i["receivedAt"], reverse=True)
    return [_summary(d, i) for i in rows]


@router.get("/invoices/{invoice_id}")
def get_invoice(invoice_id: str, db: DB, _u: CurrentUser):
    d = _data(db)
    inv = _item(d["invoices"], invoice_id, "Invoice")
    po = d["pos"].get(inv["poNo"]) if inv.get("poNo") else None
    return {
        "invoice": inv,
        "vendor": d["vendors"].get(inv["vendorId"]),
        "po": po,
        "grn": d["grns"].get(po["no"]) if po else None,
        "threads": [t for t in d["threads"] if t["invoiceId"] == invoice_id],
        "audit": sorted((a for a in d["audit"] if a["invoiceId"] == invoice_id), key=lambda a: a["timestamp"]),
    }


@threads_router.get("/threads")
def list_threads(db: DB, _u: CurrentUser, invoiceId: str | None = None):
    return [t for t in _data(db)["threads"] if not invoiceId or t["invoiceId"] == invoiceId]


@router.get("/audit-entries")
def list_audit(db: DB, _u: CurrentUser, invoiceId: str | None = None):
    return [a for a in _data(db)["audit"] if not invoiceId or a["invoiceId"] == invoiceId]


@router.get("/settings")
def read_settings(db: DB, _u: CurrentUser):
    return _data(db)["settings"]


@router.get("/catalog")
def read_catalog(db: DB, _u: CurrentUser):
    return _data(db)["catalog"]


@router.put("/settings")
def update_settings(body: SettingsPatch, db: DB, manager: Annotated[User, require_roles("manager")]):
    """Manager-only. Changes the matching rules and immediately re-evaluates every open invoice."""
    ws = get_ws(db)
    data = copy.deepcopy(ws.data)
    patch = body.model_dump(exclude_none=True)
    for name, t in (patch.pop("templates", None) or {}).items():
        data["settings"]["templates"][name].update({k: v for k, v in t.items() if v is not None})
    data["settings"].update(patch)
    now = int(time.time() * 1000)
    result = reclassify_all(data, manager.name, now)
    add_feed(data, "rules", f"Rules updated by {manager.name}: {result['evaluated']} open invoices re-evaluated "
             f"({result['resolved']} resolved, {result['newExceptions']} new exceptions)", None, manager.name, now)
    ws.version, ws.updated_at, ws.data = ws.version + 1, now_iso(), data
    db.commit()
    return {"settings": data["settings"], "result": result, "version": ws.version}
