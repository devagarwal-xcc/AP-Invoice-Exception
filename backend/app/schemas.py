from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

Role = Literal["clerk", "manager", "requester"]
Status = Literal["pending", "active", "rejected"]


class UserOut(BaseModel):
    id: str
    name: str
    email: str
    role: Role
    status: Status
    createdAt: str
    decidedBy: str | None = None
    decidedAt: str | None = None


class UserCreate(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    email: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
    password: Annotated[str, StringConstraints(min_length=8, max_length=200)]
    role: Role
    managerCode: str | None = None


class UserDecision(BaseModel):
    status: Literal["active", "rejected"]


class SessionCreate(BaseModel):
    email: str
    password: str


class SessionOut(BaseModel):
    user: UserOut
    token: str


class SignupOut(BaseModel):
    user: UserOut
    token: str | None = None


class WorkspaceVersion(BaseModel):
    version: int
    updatedAt: str


class WorkspaceOut(WorkspaceVersion):
    seededAt: str
    data: dict[str, Any]


class WorkspaceSave(BaseModel):
    baseVersion: int | None = None
    data: dict[str, Any] = Field(...)
