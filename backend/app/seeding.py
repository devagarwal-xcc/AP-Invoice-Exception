import json
from sqlalchemy.orm import Session

from .config import settings
from . import workspace_store
from .models import User, Workspace
from .security import hash_password, new_salt

DEMO_USERS = [
    ("Daniel Weber", "daniel.weber@northwind-mfg.com", "manager", "Manager@123"),
    ("Priya Sharma", "priya.sharma@northwind-mfg.com", "clerk", "Clerk@123"),
    ("Sophie Martin", "sophie.martin@northwind-mfg.com", "requester", "Buyer@123"),
]


def load_seed_data() -> dict:
    return json.loads(settings.seed_file.read_text(encoding="utf-8"))


def seed_workspace(db: Session, previous_version: int = 0):
    state = workspace_store.replace_all(db, load_seed_data(), previous_version)
    db.commit()
    return state


def seed_demo_users(db: Session) -> None:
    import uuid

    for name, email, role, pw in DEMO_USERS:
        salt = new_salt()
        db.add(User(id=str(uuid.uuid4()), name=name, email=email, role=role, status="active", salt=salt, hash=hash_password(pw, salt)))
    db.commit()


def ensure_seeded(db: Session) -> None:
    if db.get(Workspace, 1) is None:
        seed_workspace(db)
    demo = settings.seed_demo_users if settings.seed_demo_users is not None else settings.app_env != "production"
    if demo and db.query(User).count() == 0:  # never seed known passwords in production
        seed_demo_users(db)
