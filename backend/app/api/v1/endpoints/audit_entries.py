"""The audit trail: every action by the agent or a person."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.deps import APStaff, SessionDep
from app.engine.state import AuditEntry
from app.schemas.common import Page
from app.services import workspace

router = APIRouter(prefix="/audit-entries")


@router.get("", response_model=Page[AuditEntry], summary="List audit entries (newest first)")
def list_audit_entries(
    session: SessionDep,
    _: APStaff,
    subject_id: Annotated[
        str | None, Query(alias="subjectId", description="Invoice id, document id (DOC-0001) or RULES")
    ] = None,
    role: Literal["Agent", "Clerk", "Manager", "Requester", "Supplier"] | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[AuditEntry]:
    return workspace.list_audit(session, subject_id, role, limit, offset)
