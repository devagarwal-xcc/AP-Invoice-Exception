"""The workspace revision: a number that goes up on every write, so browser tabs can tell when to reload."""

from sqlalchemy import Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, EpochMillis


class WorkspaceRevisionRow(Base):
    """One row (id 1). Not part of the workspace state: kept across saves and resets, so it only ever grows."""

    __tablename__ = "workspace_revision"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    revision: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[float] = mapped_column(EpochMillis)
