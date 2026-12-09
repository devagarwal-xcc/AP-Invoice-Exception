"""The whole workspace in one answer, and its revision.

The web app runs on this API (phase 7): it loads the workspace here,
sends every change as a command (invoices, threads, settings, documents), and polls the revision to see changes
made in other tabs. The snapshot has the same shape as the frontend's persisted data (store/persist.ts), with
``null`` and missing keys exactly as the frontend writes them (app/engine/ts_json.py).

AP staff only: it contains prices. The requester uses /my-requests.
"""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.deps import APStaff, CurrentUser, SessionDep
from app.engine.models import Model
from app.engine.ts_json import ts_json
from app.services.commands import current_revision
from app.services.workspace import load_workspace

router = APIRouter(prefix="/workspace")


class Revision(Model):
    revision: int
    updated_at: float | None = None


@router.get("", summary="The whole workspace (same shape as the web app's persisted data) and its revision")
def read_workspace(session: SessionDep, _: APStaff) -> JSONResponse:
    revision, updated_at = current_revision(session)
    state = load_workspace(session)
    return JSONResponse({"revision": revision, "updatedAt": updated_at, "data": ts_json(state)})


@router.get("/revision", response_model=Revision, summary="Goes up on every change: poll it to know when to reload")
def read_revision(session: SessionDep, _: CurrentUser) -> Revision:
    revision, updated_at = current_revision(session)
    return Revision(revision=revision, updated_at=updated_at)
