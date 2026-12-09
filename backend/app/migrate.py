"""Apply database migrations. `python -m app.migrate` or called at startup."""
from alembic import command
from alembic.config import Config

from .config import BASE_DIR


def upgrade_to_head() -> None:
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "alembic"))
    command.upgrade(cfg, "head")


if __name__ == "__main__":
    upgrade_to_head()
    print("database is up to date")
