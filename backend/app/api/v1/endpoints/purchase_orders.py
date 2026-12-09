"""Purchase orders, and the goods received against each."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import APStaff, SessionDep
from app.engine.models import GoodsReceipt, PurchaseOrder
from app.schemas.common import Page
from app.services import workspace

router = APIRouter(prefix="/purchase-orders")


@router.get("", response_model=Page[PurchaseOrder], summary="List purchase orders (newest first)")
def list_purchase_orders(
    session: SessionDep,
    _: APStaff,
    vendor_id: Annotated[str | None, Query(alias="vendorId")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[PurchaseOrder]:
    return workspace.list_purchase_orders(session, vendor_id, limit, offset)


@router.get("/{po_no}", response_model=PurchaseOrder, summary="Get one purchase order")
def read_purchase_order(po_no: str, session: SessionDep, _: APStaff) -> PurchaseOrder:
    po = workspace.get_purchase_order(session, po_no)
    if po is None:
        raise HTTPException(404, f"Purchase order {po_no} not found")
    return po


@router.get("/{po_no}/goods-receipt", response_model=GoodsReceipt, summary="Goods received against a purchase order")
def read_goods_receipt_for_po(po_no: str, session: SessionDep, _: APStaff) -> GoodsReceipt:
    grn = workspace.get_goods_receipt(session, po_no)
    if grn is None:
        raise HTTPException(404, f"No goods receipt posted for {po_no}")
    return grn
