"""Shared endpoint dependencies: database session, clock and the current user.

Identity is TEMPORARY: until login (SSO) exists, the caller states its role in the ``X-User-Role`` header
(clerk | manager | requester), the same three demo users the frontend's "Viewing as" switch offers. Every
permission check already happens on the server, so swapping the header for a real token later changes only
``current_user``.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Security
from fastapi.security import APIKeyHeader
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.engine.agent import USERS, now_ms

SessionDep = Annotated[Session, Depends(get_session)]


def get_now() -> float:
    """Current time in epoch milliseconds (overridden in tests for stable ages and priorities)."""
    return now_ms()


NowDep = Annotated[float, Depends(get_now)]

ROLES = ("clerk", "manager", "requester")
_role_header = APIKeyHeader(
    name="X-User-Role",
    auto_error=False,
    description="Temporary demo identity until login exists: clerk (Priya Sharma), manager (Daniel Weber) or "
    "requester (Sophie Martin).",
)


@dataclass(frozen=True)
class User:
    role: str
    name: str
    first: str
    title: str
    email: str


def current_user(role: Annotated[str | None, Security(_role_header)]) -> User:
    if not role:
        raise HTTPException(401, "Missing X-User-Role header (clerk, manager or requester)")
    role = role.strip().lower()
    if role not in ROLES:
        raise HTTPException(401, f"Unknown role '{role}': use clerk, manager or requester")
    u = USERS[role]
    return User(role=role, name=u["name"], first=u["first"], title=u["title"], email=u["email"])


CurrentUser = Annotated[User, Depends(current_user)]


def require_roles(*roles: str) -> Callable[[User], User]:
    """Dependency that lets only the given roles through (403 otherwise). Mirrors frontend permissions.ts."""

    def check(user: CurrentUser) -> User:
        if user.role not in roles:
            raise HTTPException(403, f"{user.title} ({user.name}) cannot access this resource")
        return user

    return check


# Who may read what (frontend SECTION_ACCESS): AP staff see the workspace; the requester sees only her requests.
APStaff = Annotated[User, Depends(require_roles("clerk", "manager"))]
Requester = Annotated[User, Depends(require_roles("requester"))]
Manager = Annotated[User, Depends(require_roles("manager"))]
