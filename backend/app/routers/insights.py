"""Numbers the dashboard, queue and reports show, computed from stored data (clerk / manager).

GET /dashboard/metrics   KPIs, exceptions by type, resolved per day, what needs attention, agent acceptance
GET /exceptions          the exception queue, ranked, with the main action for the caller's real role
GET /reports/weekly      savings, resolution time and top suppliers by exceptions
GET /reports/invoices/{id}  the full story of one invoice: source documents, extraction, matching, the agent's reasoning,
                            communications, audit trail and final resolution

`asOf` (ms since epoch) evaluates them at another moment, which makes results reproducible."""
import time
from typing import Annotated

from fastapi import APIRouter, Query

from .. import workspace_store as store
from ..deps import DB, STAFF, CurrentUser
from ..errors import ApiError
from ..domain import metrics
from .workspace import get_ws

router = APIRouter(tags=["insights"], dependencies=[STAFF])
AsOf = Annotated[int | None, Query(ge=0)]


def _now(as_of: int | None) -> int:
    return as_of if as_of is not None else int(time.time() * 1000)


@router.get("/dashboard/metrics")
def dashboard(db: DB, user: CurrentUser, asOf: AsOf = None):
    return metrics.dashboard(get_ws(db).data, user.role, _now(asOf))


@router.get("/exceptions")
def exception_queue(db: DB, user: CurrentUser, asOf: AsOf = None):
    items = metrics.queue_items(get_ws(db).data, user.role, _now(asOf))
    return [{"rank": q["rank"], "priority": q["priority"], "invoice": q["inv"], "action": q["action"]} for q in items]


@router.get("/reports/weekly")
def weekly_report(db: DB, asOf: AsOf = None):
    s, now = get_ws(db).data, _now(asOf)
    return {**metrics.weekly_reports(s, now), "acceptance": metrics.acceptance(s), "kpis": metrics.compute_kpis(s, now)}


def _doc_ref(d: dict) -> dict:
    ex = d.get("extraction") or {}
    return {"id": d["id"], "type": d["type"], "status": d["status"], "fileName": d["fileName"], "sha256": d["sha256"], "uploadedBy": d["uploadedBy"], "uploadedAt": d["uploadedAt"],
            "number": d.get("number"), "confirmedBy": d.get("confirmedBy"), "confirmedAt": d.get("confirmedAt"),
            "extraction": {"ok": ex.get("ok"), "confidence": ex.get("confidence"), "methods": sorted(set((ex.get("fieldMethods") or {}).values())), "pages": ex.get("pages")}}


@router.get("/reports/invoices/{invoice_id}")
def invoice_report(invoice_id: str, db: DB):
    """Everything known about one invoice, read from the record tables."""
    inv = store.invoice(db, invoice_id)
    if inv is None:
        raise ApiError(404, f"Invoice {invoice_id} not found")
    po = store.purchase_order(db, inv["poNo"]) if inv.get("poNo") else None
    grn = store.goods_receipt(db, po["no"]) if po else None
    docs = [d for d in store.load(db).data["documents"] if d.get("recordRef") == invoice_id or (inv.get("poNo") and d.get("poNo") == inv["poNo"])]
    cls = inv.get("cls") or {}
    ms = inv.get("milestones") or {}
    return {
        "invoice": {k: inv.get(k) for k in ("id", "vendorRef", "currency", "invoiceDate", "receivedAt", "dueDate", "terms", "poNo", "requester", "lines", "taxRate", "subtotal", "tax", "total", "status", "approval")},
        "vendor": store.vendor(db, inv["vendorId"]),
        "purchaseOrder": po,
        "goodsReceipt": grn,
        "sourceDocuments": [_doc_ref(d) for d in docs],
        "extraction": {"confidence": inv.get("extractionConfidence")},
        "matching": {"lines": cls.get("matchLines", []), "tolerance": cls.get("toleranceNote"), "maxVariancePct": cls.get("maxVariancePct")},
        "diagnosis": {"status": cls.get("status"), "exceptionType": inv.get("exceptionType"), "text": cls.get("diagnosis"), "confidence": cls.get("confidence"),
                      "confidenceLevel": cls.get("confidenceLevel"), "recommendedAction": cls.get("recommendedAction"), "reasoning": cls.get("reasoningSteps", [])},
        "communications": store.threads_for(db, invoice_id),
        "auditTrail": store.audit_for(db, invoice_id),
        "resolution": {"status": inv["status"], "resolution": inv.get("resolution"), "resolvedAt": inv.get("resolvedAt"), "approvedBy": inv.get("approvedBy"), "approvedAt": inv.get("approvedAt"),
                       "creditNote": inv.get("creditNote"), "duplicateOf": inv.get("duplicateOf")},
        "timeline": sorted(({"event": k, "at": v} for k, v in ms.items()), key=lambda e: e["at"]),
    }
