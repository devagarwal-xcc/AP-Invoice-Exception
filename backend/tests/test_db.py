"""Database: the tables hold the whole workspace (seed round trip), constraints hold, migrations match the models,
and the seed command works."""

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.session import make_engine
from app.db.state_io import load_state, save_changes, save_state
from app.engine.agent import reclassify_all
from app.models import AuditEntryRow, InvoiceRow, VendorRow
from app.seed.build import build_initial_state
from tests.parity_utils import drop_none, first_difference

NOW = 1_796_720_400_000  # 2026-12-08 09:00 UTC, the parity fixtures' clock


@pytest.fixture
def engine(tmp_path):
    eng = make_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def _round_trip(engine, state):
    with Session(engine) as session:
        save_state(session, state)
        session.commit()
    with Session(engine) as session:
        return load_state(session)


def test_seed_round_trip_is_lossless(engine):
    state = build_initial_state(NOW)
    loaded = _round_trip(engine, state)
    expected, actual = drop_none(state.to_json()), drop_none(loaded.to_json())
    for key in expected:
        diff = first_difference(expected[key], actual[key], f"$.{key}")
        assert diff is None, diff
    # invoice order matters to the engine (duplicate candidates are scanned in order)
    assert list(loaded.invoices) == list(state.invoices)


def test_round_trip_after_rule_change(engine):
    """A state after re-classification (edited drafts, withdrawn escalations, new audit rows) also survives."""
    state = build_initial_state(NOW)
    state.settings = state.settings.model_copy(update={"price_tol_pct": 1.0, "dup_sensitivity": "High"})
    reclassify_all(state, "Daniel Weber", NOW + 3_600_000)
    loaded = _round_trip(engine, state)
    assert first_difference(drop_none(state.to_json()), drop_none(loaded.to_json())) is None


def test_save_replaces_previous_content(engine):
    _round_trip(engine, build_initial_state(NOW))
    loaded = _round_trip(engine, build_initial_state(NOW + 86_400_000))
    assert len(loaded.invoices) == 50
    with Session(engine) as session:
        assert (
            session.scalar(select(InvoiceRow).where(InvoiceRow.id == "INV-2207")).received_at
            == NOW + 86_400_000 - 52 * 3_600_000
        )


def test_timestamps_are_real_utc_datetimes(engine):
    _round_trip(engine, build_initial_state(NOW))
    with engine.connect() as conn:
        raw = conn.exec_driver_sql("SELECT received_at FROM invoices WHERE id = 'INV-2207'").scalar()
    assert str(raw).startswith("2026-12-06 05:00:00")  # NOW - 52 h, stored as a datetime, not a number


def test_constraints_reject_bad_rows(engine):
    with Session(engine) as session:
        session.add(VendorRow(id="x", name="X", currency="JPY", contact="c", email="e"))
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        _ = session.add(
            AuditEntryRow(
                id="a", position=0, subject_id="INV-1", actor="A", role="Robot", timestamp=NOW, action="x", reason="y"
            )
        )
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


def test_foreign_keys_enforced(engine):
    state = build_initial_state(NOW)
    with Session(engine) as session:
        save_state(session, state)
        session.commit()
        row = session.get(InvoiceRow, "INV-2207")
        row.vendor_id = "no-such-vendor"
        with pytest.raises(IntegrityError):
            session.flush()


def test_every_table_created(engine):
    tables = set(inspect(engine).get_table_names())
    assert {
        "vendors",
        "purchase_orders",
        "purchase_order_lines",
        "goods_receipts",
        "goods_receipt_lines",
        "invoices",
        "invoice_lines",
        "email_threads",
        "email_messages",
        "documents",
        "audit_entries",
        "feed_items",
        "notifications",
        "agent_settings",
        "email_templates",
        "counters",
        "demo_invoice_templates",
        "report_baselines",
    } <= tables


# ---- migrations and the seed command ------------------------------------------------------------------------


@pytest.fixture
def db_url(tmp_path):
    return f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"


def test_migrations_create_exactly_the_models_schema(db_url):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.db.seed import upgrade

    upgrade(db_url)
    eng = make_engine(db_url)
    with eng.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    eng.dispose()
    assert diff == [], f"models and migrations differ, run alembic revision --autogenerate: {diff}"


def test_migrations_downgrade_and_upgrade_again(db_url):
    from alembic import command

    from app.db.seed import alembic_config, upgrade

    upgrade(db_url)
    command.downgrade(alembic_config(db_url), "base")
    eng = make_engine(db_url)
    assert set(inspect(eng).get_table_names()) <= {"alembic_version"}
    eng.dispose()
    upgrade(db_url)
    eng = make_engine(db_url)
    assert "invoices" in inspect(eng).get_table_names()
    eng.dispose()


def test_seed_command(db_url, capsys):
    from app.db.seed import main

    assert main(["--url", db_url]) == 0
    assert "seeded" in capsys.readouterr().out
    eng = make_engine(db_url)
    with Session(eng) as session:
        first = load_state(session)
    assert len(first.invoices) == 50 and len(first.documents) == 2

    # a second run keeps the data (it might have changed since)
    assert main(["--url", db_url]) == 0
    assert "left as is" in capsys.readouterr().out

    # --reset re-seeds
    with Session(eng) as session:
        session.get(InvoiceRow, "INV-2207").status = "Resolved"
        session.commit()
    assert main(["--url", db_url, "--reset"]) == 0
    with Session(eng) as session:
        assert session.get(InvoiceRow, "INV-2207").status == "Exception"
    eng.dispose()


def _diff_save_scenario(engine, steps, apply, now):
    """Run ``steps`` with the differential save (as commands do); after each, the database must load back exactly
    the state in memory, invoice order included."""
    state = build_initial_state(now)
    _round_trip(engine, state)
    for step in steps:
        with Session(engine) as session:
            state = load_state(session)
            before = state.to_json()
            apply(state, step)
            save_changes(session, before, state)
            session.commit()
        with Session(engine) as session:
            loaded = load_state(session)
        diff = first_difference(drop_none(state.to_json()), drop_none(loaded.to_json()))
        assert diff is None, f"{step['name']}: {diff}"
        assert list(loaded.invoices) == list(state.invoices), step["name"]


def test_differential_save_matches_memory_for_every_action(engine):
    from tests.test_actions_parity import apply_step
    from tests.test_actions_parity import fixture as actions_fixture

    fx = actions_fixture()
    _diff_save_scenario(engine, fx["steps"], apply_step, fx["now"])


def test_differential_save_matches_memory_for_every_upload_step(engine):
    """Uploads add documents, purchase orders, receipts and a new supplier (which writes everything again)."""
    from tests.test_documents_parity import fixture as documents_fixture
    from tests.test_documents_parity import run_step

    last = {"doc": ""}

    def apply(state, step):
        last["doc"] = run_step(state, step, last["doc"])["docId"]

    fx = documents_fixture()
    _diff_save_scenario(engine, fx["steps"], apply, fx["now"])
