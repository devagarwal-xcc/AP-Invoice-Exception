"""Who is calling, and which sections that role may open (frontend permissions.ts SECTION_ACCESS)."""

from fastapi import APIRouter

from app.api.deps import CurrentUser
from app.engine.models import Model

router = APIRouter()

SECTION_ACCESS: dict[str, tuple[str, ...]] = {
    "dashboard": ("clerk", "manager"),
    "inbox": ("clerk", "manager"),
    "upload": ("clerk", "manager"),
    "queue": ("clerk", "manager"),
    "invoice": ("clerk", "manager"),
    "communications": ("clerk", "manager", "requester"),
    "reports": ("clerk", "manager"),
    "settings": ("manager",),
}


class Me(Model):
    role: str
    name: str
    title: str
    email: str
    sections: list[str]


@router.get("/me", response_model=Me, summary="Current user and the sections they may open")
def read_me(user: CurrentUser) -> Me:
    sections = [s for s, roles in SECTION_ACCESS.items() if user.role in roles]
    return Me(role=user.role, name=user.name, title=user.title, email=user.email, sections=sections)
