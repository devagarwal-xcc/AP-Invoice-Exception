"""Goods receipts (keyed by the PO number they are posted against)."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import APStaff, SessionDep
from app.engine.models import GoodsReceipt
from app.schemas.common import Page
from app.services import workspace

router = APIRouter(prefix="/goods-receipts")


@router.get("", response_model=Page[GoodsReceipt], summary="List goods receipts (newest first)")
def list_goods_receipts(
    session: SessionDep,
    _: APStaff,
    waiting: Annotated[bool, Query(description="Only receipts whose purchase order is not in the system yet")] = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[GoodsReceipt]:
    return workspace.list_goods_receipts(session, waiting, limit, offset)
