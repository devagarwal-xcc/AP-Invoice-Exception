from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.config import BASE_DIR
from app.db import Base, engine
from app.migrate import upgrade_to_head


def test_migrations_create_the_schema_and_match_the_models():
    Base.metadata.drop_all(engine)
    with engine.begin() as c:
        c.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    upgrade_to_head()
    tables = set(inspect(engine).get_table_names())
    assert {"users", "sessions", "documents", "workspace", "audit_log", "alembic_version"} <= tables
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "alembic"))
    command.check(cfg)  # fails if a model changed without a migration
