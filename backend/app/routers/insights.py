"""Numbers the dashboard, queue and reports show, computed from stored data (clerk / manager).

GET /dashboard/metrics   KPIs, exceptions by type, resolved per day, what needs attention, agent acceptance
GET /exceptions          the exception queue, ranked, with the main action for the caller's real role
GET /reports/weekly      savings, resolution time and top suppliers by exceptions

`asOf` (ms since epoch) evaluates them at another moment, which makes results reproducible."""
import time
from typing import Annotated

from fastapi import APIRouter, Query

from ..deps import DB, STAFF, CurrentUser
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
