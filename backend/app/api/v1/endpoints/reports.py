"""Dashboard and report figures."""

from fastapi import APIRouter

from app.api.deps import APStaff, NowDep, SessionDep
from app.schemas.reports import Dashboard, Reports
from app.services import workspace

router = APIRouter(prefix="/reports")


@router.get("/dashboard", response_model=Dashboard, summary="Dashboard: KPIs, needs attention, charts, activity")
def read_dashboard(session: SessionDep, now: NowDep, user: APStaff) -> Dashboard:
    return workspace.dashboard(session, user.role, now)


@router.get("/overview", response_model=Reports, summary="Reports: savings, resolution time, acceptance, top suppliers")
def read_reports(session: SessionDep, now: NowDep, _: APStaff) -> Reports:
    return workspace.reports(session, now)
