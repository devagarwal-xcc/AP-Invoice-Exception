"""Create or upgrade the database schema, then load the demo seed.

    python -m app.db.seed            # upgrade to the latest migration; seed only if the database is empty
    python -m app.db.seed --reset    # upgrade, then replace all data with a fresh seed (demo reset)

From the repo root: ``npm run backend:db:seed`` (add ``-- --reset`` to replace existing data).
"""

import argparse
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.core.config import BACKEND_DIR, get_settings
from app.db.session import make_engine
from app.db.state_io import save_state
from app.engine.agent import now_ms
from app.models import InvoiceRow
from app.seed.build import build_initial_state

ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


def alembic_config(url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(Path(BACKEND_DIR, "migrations")))
    cfg.set_main_option("sqlalchemy.url", url)
    cfg.attributes["configure_logger"] = False
    return cfg


def upgrade(url: str) -> None:
    """Bring the schema to the latest migration (creates every table on an empty database)."""
    command.upgrade(alembic_config(url), "head")


def is_empty(engine: Engine) -> bool:
    with Session(engine) as session:
        return session.scalar(select(InvoiceRow.id).limit(1)) is None


def seed(engine: Engine, now: float | None = None) -> dict[str, int]:
    """Replace all data with the demo seed built at ``now`` (default: the current time)."""
    state = build_initial_state(now if now is not None else now_ms())
    with Session(engine) as session:
        save_state(session, state)
        from app.services.commands import bump_revision  # services import the db layer, not the other way round

        bump_revision(session, now if now is not None else None)
        session.commit()
    return {
        "vendors": len(state.vendors),
        "purchase_orders": len(state.pos),
        "goods_receipts": len(state.grns),
        "invoices": len(state.invoices),
        "threads": len(state.threads),
        "documents": len(state.documents),
        "audit_entries": len(state.audit),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upgrade the database schema and load the demo seed.")
    parser.add_argument("--reset", action="store_true", help="replace existing data with a fresh seed")
    parser.add_argument("--url", help="database URL (default: AP_DATABASE_URL or backend/data/ap.db)")
    args = parser.parse_args(argv)

    url = args.url or get_settings().database_url
    upgrade(url)
    engine = make_engine(url)
    try:
        if not args.reset and not is_empty(engine):
            print(f"schema up to date; database already has data, left as is ({url}). Use --reset to re-seed.")
            return 0
        counts = seed(engine)
    finally:
        engine.dispose()
    print(f"schema up to date; seeded {url}: " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in counts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
