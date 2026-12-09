from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import settings

_args: dict = {}
_kwargs: dict = {}
if settings.database_url.startswith("sqlite"):
    _args["check_same_thread"] = False
    if ":memory:" in settings.database_url:
        _kwargs["poolclass"] = StaticPool

# pool_pre_ping: test a pooled connection before using it, so a database restart (or a dropped idle connection) heals by itself
engine = create_engine(settings.database_url, connect_args=_args, pool_pre_ping=True, **_kwargs)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Iterator[Session]:
    with SessionLocal() as db:
        yield db
