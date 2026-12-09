"""The exception queue: open invoices in priority order, with the caller's main action."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.deps import APStaff, NowDep, SessionDep
from app.schemas.invoices import Queue
from app.services import invoices as service

router = APIRouter()

ExceptionType = Literal["Price variance", "Qty mismatch", "Missing GRN", "Missing PO", "Duplicate"]


@router.get("/queue", response_model=Queue, summary="Open invoices, highest priority first")
def read_queue(
    session: SessionDep,
    now: NowDep,
    user: APStaff,
    exception_type: Annotated[ExceptionType | None, Query(alias="exceptionType")] = None,
) -> Queue:
    return service.queue(session, user.role, now, exception_type)
