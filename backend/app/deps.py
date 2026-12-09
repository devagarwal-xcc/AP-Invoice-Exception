from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from .db import get_db
from .errors import ApiError
from .models import AuthSession, User, now_iso

DB = Annotated[Session, Depends(get_db)]


def bearer_token(authorization: Annotated[str | None, Header()] = None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ApiError(401, "Sign in required")
    return authorization[7:].strip()


Token = Annotated[str, Depends(bearer_token)]


def current_user(db: DB, token: Token) -> User:
    sess = db.get(AuthSession, token)
    if sess and sess.expires_at < now_iso():  # ISO-8601 UTC strings sort chronologically
        db.delete(sess)
        db.commit()
        sess = None
    user = db.get(User, sess.user_id) if sess else None
    if not user or user.status != "active":
        raise ApiError(401, "Sign in required")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def require_roles(*roles: str):
    def check(user: CurrentUser) -> User:
        if user.role not in roles:
            raise ApiError(403, "Your role cannot do this")
        return user

    return Depends(check)


# Requesters/buyers see only the Communication section; everything else is clerk/manager.
STAFF = require_roles("clerk", "manager")
