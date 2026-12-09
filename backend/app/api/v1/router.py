"""Collects every v1 endpoint module. Add new resources here (one module per resource, plural nouns)."""

from fastapi import APIRouter

from app.api.v1.endpoints import (
    activity,
    audit_entries,
    demo,
    documents,
    goods_receipts,
    health,
    invoices,
    me,
    purchase_orders,
    queue,
    reports,
    requests,
    settings,
    threads,
    vendors,
    workspace,
)

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(me.router, tags=["me"])
api_router.include_router(invoices.router, tags=["invoices"])
api_router.include_router(queue.router, tags=["queue"])
api_router.include_router(vendors.router, tags=["vendors"])
api_router.include_router(purchase_orders.router, tags=["purchase orders"])
api_router.include_router(goods_receipts.router, tags=["goods receipts"])
api_router.include_router(threads.router, tags=["communications"])
api_router.include_router(requests.router, tags=["communications"])
api_router.include_router(documents.router, tags=["documents"])
api_router.include_router(audit_entries.router, tags=["audit"])
api_router.include_router(activity.router, tags=["activity"])
api_router.include_router(settings.router, tags=["settings"])
api_router.include_router(reports.router, tags=["reports"])
api_router.include_router(workspace.router, tags=["workspace"])
api_router.include_router(demo.router, tags=["demo"])
