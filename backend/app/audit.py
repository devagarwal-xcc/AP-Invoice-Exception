from sqlalchemy.orm import Session

from .models import AuditLog


def log(db: Session, *, actor_id: str | None, actor_name: str, action: str, entity_type: str, entity_id: str, detail: str = "") -> None:
    db.add(AuditLog(actor_id=actor_id, actor_name=actor_name, action=action, entity_type=entity_type, entity_id=entity_id, detail=detail))
