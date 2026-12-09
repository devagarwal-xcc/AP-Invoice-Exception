"""The shared workspace the web app syncs with (one resource, versioned).

GET  /workspace            full workspace + version
GET  /workspace/version    just the version (cheap polling)
PUT  /workspace            replace the workspace; 409 if baseVersion is stale; version increments
POST /workspace/resets     re-seed the demo data (201)
"""
from fastapi import APIRouter

from ..deps import DB, STAFF, CurrentUser
from ..errors import ApiError
from ..models import Workspace, now_iso
from ..schemas import WorkspaceOut, WorkspaceSave, WorkspaceVersion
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
def read_workspace(db: DB, _u: CurrentUser):
    return out(get_ws(db))


@router.get("/version", response_model=WorkspaceVersion)
def read_version(db: DB, _u: CurrentUser):
    ws = get_ws(db)
    return WorkspaceVersion(version=ws.version, updatedAt=ws.updated_at)


@router.put("", response_model=WorkspaceVersion)
def replace_workspace(body: WorkspaceSave, db: DB, user: CurrentUser):
    missing = [k for k in REQUIRED if k not in body.data]
    if missing or not isinstance(body.data["audit"], list):
        raise ApiError(422, f"data is missing: {', '.join(missing) or 'audit must be a list'}")
    ws = get_ws(db, lock=True)
    if body.baseVersion is not None and body.baseVersion != ws.version:
        raise ApiError(409, "The workspace changed since you loaded it", "stale")
    if user.role != "manager" and body.data["settings"] != ws.data.get("settings"):
        raise ApiError(403, "Only a manager can change Settings")  # enforced here, not just hidden in the UI
    ws.version, ws.updated_at, ws.data = ws.version + 1, now_iso(), body.data
    db.commit()
    return WorkspaceVersion(version=ws.version, updatedAt=ws.updated_at)


@router.post("/resets", status_code=201, response_model=WorkspaceOut)
def reset_workspace(db: DB, _u: CurrentUser, _staff=STAFF):
    return out(seed_workspace(db, previous_version=get_ws(db).version))
