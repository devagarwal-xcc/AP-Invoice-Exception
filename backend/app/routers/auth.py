"""Accounts and sign-in, as REST resources.

POST   /users              sign up (201)
GET    /users              list accounts (manager)
GET    /users/me           the signed-in user
PATCH  /users/{id}         manager approves/rejects a clerk: {"status": "active" | "rejected"}
POST   /sessions           sign in -> token (201)
DELETE /sessions/current   sign out (204)
"""
import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Request, Response
from sqlalchemy import delete, select

from .. import audit, ratelimit
from ..config import settings
from ..deps import DB, CurrentUser, Token, require_roles
from ..errors import ApiError
from ..models import AuthSession, User, now_dt, now_iso
from ..schemas import SessionCreate, SessionOut, SignupOut, UserCreate, UserDecision, UserOut
from ..security import burn_password_check, hash_password, new_salt, new_token, verify_password

router = APIRouter(tags=["auth"])


def to_out(u: User) -> UserOut:
    return UserOut(id=u.id, name=u.name, email=u.email, role=u.role, status=u.status, createdAt=u.created_at, decidedBy=u.decided_by, decidedAt=u.decided_at)


def start_session(db, user: User) -> str:
    token = new_token()
    expires = (now_dt() + timedelta(hours=settings.session_ttl_hours)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    db.add(AuthSession(token=token, user_id=user.id, expires_at=expires))
    db.commit()
    return token


@router.post("/users", status_code=201, response_model=SignupOut)
def create_user(body: UserCreate, request: Request, db: DB):
    if not ratelimit.allow(f"signup|{request.client.host if request.client else '-'}", settings.signup_max_per_hour, 3600):
        raise ApiError(429, "Too many sign-ups from this address. Try again later.", "rate_limited", headers={"Retry-After": "3600"})
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise ApiError(409, "An account with this email already exists")
    if body.role == "manager" and body.managerCode != settings.manager_signup_code:
        raise ApiError(403, "Invalid manager sign-up code")
    salt = new_salt()
    status = "pending" if body.role == "clerk" else "active"  # clerks wait for a manager
    user = User(id=str(uuid.uuid4()), name=body.name, email=email, role=body.role, status=status, salt=salt, hash=hash_password(body.password, salt))
    db.add(user)
    audit.log(db, actor_id=user.id, actor_name=user.name, action="signup", entity_type="user", entity_id=user.id, detail=f"{body.role} account created ({status})")
    db.commit()
    return SignupOut(user=to_out(user), token=start_session(db, user) if status == "active" else None)


@router.get("/users", response_model=list[UserOut], dependencies=[require_roles("manager")])
def list_users(db: DB):
    return [to_out(u) for u in db.scalars(select(User).order_by(User.created_at))]


@router.get("/users/me", response_model=dict[str, UserOut])
def read_me(user: CurrentUser):
    return {"user": to_out(user)}


@router.patch("/users/{user_id}", response_model=UserOut)
def decide_user(user_id: str, body: UserDecision, db: DB, manager: Annotated[User, require_roles("manager")]):
    u = db.get(User, user_id)
    if not u:
        raise ApiError(404, "User not found")
    if u.role != "clerk":
        raise ApiError(400, "Only clerk accounts need approval")
    was = u.status
    u.status, u.decided_by, u.decided_at = body.status, manager.name, now_iso()
    if u.status != "active":
        db.execute(delete(AuthSession).where(AuthSession.user_id == u.id))  # ends their sessions
    action = "revoke" if (was == "active" and u.status == "rejected") else ("approve" if u.status == "active" else "reject")
    audit.log(db, actor_id=manager.id, actor_name=manager.name, action=action, entity_type="user", entity_id=u.id, detail=f"{u.email}: {was} -> {u.status}")
    db.commit()
    return to_out(u)


@router.post("/sessions", status_code=201, response_model=SessionOut)
def create_session(body: SessionCreate, request: Request, db: DB):
    key = f"{body.email.lower()}|{request.client.host if request.client else '-'}"
    wait = ratelimit.retry_after(key)
    if wait:
        raise ApiError(429, f"Too many failed sign-in attempts. Try again in {max(1, wait // 60)} minute(s).", "locked", headers={"Retry-After": str(wait)})
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not user:
        burn_password_check(body.password)
    if not user or not verify_password(body.password, user.salt, user.hash):
        if ratelimit.record_failure(key) == settings.login_max_failures:  # this attempt tripped the lockout: leave a trace
            audit.log(db, actor_id=user.id if user else None, actor_name=body.email.lower()[:200], action="lockout", entity_type="user", entity_id=user.id if user else "unknown", detail=f"{settings.login_max_failures} failed sign-ins; locked for {settings.login_lockout_minutes} minutes")
            db.commit()
        raise ApiError(401, "Incorrect email or password")
    ratelimit.reset(key)
    if user.status == "pending":
        raise ApiError(403, "Your clerk account is waiting for manager approval.", "pending")
    if user.status == "rejected":
        raise ApiError(403, "Your access request was declined by a manager.", "rejected")
    return SessionOut(user=to_out(user), token=start_session(db, user))


@router.delete("/sessions/current", status_code=204)
def delete_session(db: DB, token: Token, _user: CurrentUser):
    db.execute(delete(AuthSession).where(AuthSession.token == token))
    db.commit()
    return Response(status_code=204)


@router.get("/audit-log", dependencies=[require_roles("manager")])
def read_audit_log(db: DB, action: str | None = None, limit: int = 200):
    """Append-only record of sign-ups, access decisions and document uploads (manager only)."""
    from sqlalchemy import desc

    from ..models import AuditLog

    q = select(AuditLog).order_by(desc(AuditLog.id)).limit(min(max(limit, 1), 1000))
    if action:
        q = q.where(AuditLog.action == action)
    return [
        {"id": r.id, "ts": r.ts, "actor": r.actor_name, "action": r.action, "entityType": r.entity_type, "entityId": r.entity_id, "detail": r.detail}
        for r in db.scalars(q)
    ]
