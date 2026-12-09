"""Invoice assistant: read-only lookups over stored data (clerk / manager). It cannot change anything.

GET /assistant/query?q=   status, diagnosis, next step and latest buyer/supplier updates for an invoice or PO number
"""
import time
from typing import Annotated

from fastapi import APIRouter, Query

from ..deps import DB, STAFF
from ..domain.assistant import answer_question
from .workspace import get_ws

router = APIRouter(tags=["assistant"], dependencies=[STAFF])


@router.get("/assistant/query")
def query(db: DB, q: Annotated[str, Query(min_length=1, max_length=500)]):
    return answer_question(q, get_ws(db).data, int(time.time() * 1000))
