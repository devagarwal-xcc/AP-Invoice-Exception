"""The shared workspace the web app syncs with (one resource, versioned).

GET  /workspace            the workspace + version (a requester gets only their own requests and what they refer to)
GET  /workspace/version    just the version (cheap polling)
POST /workspace/resets     re-seed the demo data (201)
"""
from fastapi import APIRouter

from ..deps import DB, STAFF, CurrentUser
from ..domain.demo import visible_to_requester
from ..errors import ApiError
from ..models import Workspace, now_iso
from ..schemas import WorkspaceOut, WorkspaceVersion
from ..seeding import seed_workspace

router = APIRouter(prefix="/workspace", tags=["workspace"], dependencies=[])

REQUIRED = ("vendors", "invoices", "pos", "grns", "threads", "audit", "settings")


def get_ws(db, lock: bool = False) -> Workspace:
    ws = db.get(Workspace, 1, with_for_update=lock)
    if ws is None:
        raise ApiError(503, "Workspace is not initialised")
    return ws


def out(ws: Workspace) -> WorkspaceOut:
    return WorkspaceOut(version=ws.version, updatedAt=ws.updated_at, seededAt=ws.seeded_at, data=ws.data)


@router.get("", response_model=WorkspaceOut)
def read_workspace(db: DB, user: CurrentUser):
    ws = get_ws(db)
    o = out(ws)
    if user.role == "requester":
        o.data = visible_to_requester(ws.data, user.email)
    return o


@router.get("/version", response_model=WorkspaceVersion)
def read_version(db: DB, _u: CurrentUser):
    ws = get_ws(db)
    return WorkspaceVersion(version=ws.version, updatedAt=ws.updated_at)


@router.post("/resets", status_code=201, response_model=WorkspaceOut)
def reset_workspace(db: DB, _u: CurrentUser, _staff=STAFF):
    return out(seed_workspace(db, previous_version=get_ws(db).version))
