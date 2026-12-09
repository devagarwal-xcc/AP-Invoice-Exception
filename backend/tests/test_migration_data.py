"""Existing data must survive the move from one JSON document to per-record tables, and back."""
import json

import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from app import workspace_store as store
from app.config import BASE_DIR
from app.db import SessionLocal, engine
from app.models import Base

SEED = json.loads((BASE_DIR / "app" / "seed" / "workspace.seed.json").read_text(encoding="utf-8"))


def cfg():
    c = Config(str(BASE_DIR / "alembic.ini"))
    c.set_main_option("script_location", str(BASE_DIR / "alembic"))
    return c


def fresh_schema():
    if engine.dialect.name == "postgresql":
        with engine.begin() as c:
            c.exec_driver_sql("DROP SCHEMA public CASCADE")
            c.exec_driver_sql("CREATE SCHEMA public")
    else:
        Base.metadata.drop_all(engine)
        with engine.begin() as c:
            c.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
            c.exec_driver_sql("DROP TABLE IF EXISTS workspace")


def test_a_database_at_the_old_layout_is_migrated_without_losing_anything():
    fresh_schema()
    command.upgrade(cfg(), "0003")  # the layout with ONE json document in `workspace.data`
    doc = {**SEED, "documents": [{"id": "DOC-0001", "type": "invoice", "status": "needs_review", "fileName": "a.pdf", "mime": "application/pdf", "size": 1,
                                  "sha256": "x", "uploadedBy": "P", "uploadedAt": 1, "extraction": {"ok": True, "confidence": 90, "message": "", "fields": {}, "fieldConfidence": {}}}]}
    with engine.begin() as c:
        c.execute(sa.text("INSERT INTO workspace (id, version, updated_at, seeded_at, data) VALUES (1, 7, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', :d)"),
                  {"d": json.dumps(doc)})

    with engine.connect() as c:  # what the old column actually held (PostgreSQL jsonb re-sorts object keys, SQLite keeps them)
        held = c.execute(sa.text("SELECT data FROM workspace")).scalar()
    held = held if isinstance(held, dict) else json.loads(held)
    command.upgrade(cfg(), "head")
    with SessionLocal() as db:
        s = store.load(db)
    assert s.version == 7 and s.seeded_at == "2026-01-01T00:00:00Z"
    for key in doc:
        assert s.data[key] == doc[key], key  # every collection and setting is identical
    for key in ("vendors", "pos", "grns", "invoices"):
        assert list(s.data[key]) == list(held[key]), f"{key} keeps the order it had"
    with engine.connect() as c:
        assert c.execute(sa.text("SELECT COUNT(*) FROM invoices")).scalar() == 50
        assert "data" not in [col["name"] for col in sa.inspect(c).get_columns("workspace")]


def test_downgrade_rebuilds_the_original_document():
    fresh_schema()
    command.upgrade(cfg(), "head")
    with SessionLocal() as db:
        store.replace_all(db, SEED, previous_version=4)
        db.commit()
    command.downgrade(cfg(), "0003")
    with engine.connect() as c:
        raw = c.execute(sa.text("SELECT version, data FROM workspace")).one()
    data = raw[1] if isinstance(raw[1], dict) else json.loads(raw[1])
    assert raw[0] == 5 and data == SEED
    command.upgrade(cfg(), "head")  # and forward again
    with SessionLocal() as db:
        assert store.load(db).data == SEED


def test_saves_write_only_the_records_that_changed():
    fresh_schema()
    command.upgrade(cfg(), "head")
    with SessionLocal() as db:
        store.replace_all(db, SEED)
        db.commit()
    with SessionLocal() as db:
        state = store.load(db, lock=True)
        import copy
        after = copy.deepcopy(state.data)
        after["invoices"]["INV-2204"]["status"] = "On hold"
        after["feed"].insert(0, {"id": "fd-new", "ts": 1, "kind": "hold", "text": "x", "actor": "A"})
        after["counters"]["invoice"] += 1
        db.expire_all()
        writes = []
        spy = lambda conn, cur, stmt, *a: writes.append(stmt.split()[0:3])
        sa.event.listen(engine, "before_cursor_execute", spy)
        try:
            store.save(db, state, after)
            db.commit()
        finally:
            sa.event.remove(engine, "before_cursor_execute", spy)
    touched = {w[2] if w[0] == "INSERT" else w[1] for w in writes if w[0] in ("INSERT", "UPDATE", "DELETE")}
    assert touched == {"feed_items", "invoices", "workspace"}  # nothing else was rewritten
    with SessionLocal() as db:
        got = store.load(db).data
    assert got["invoices"]["INV-2204"]["status"] == "On hold" and got["feed"][0]["id"] == "fd-new" and got["counters"]["invoice"] == after["counters"]["invoice"]
    assert len(got["audit"]) == len(SEED["audit"]) and got["feed"][1:] == SEED["feed"]


def test_the_feed_keeps_only_what_the_rules_keep():
    fresh_schema()
    command.upgrade(cfg(), "head")
    with SessionLocal() as db:
        store.replace_all(db, SEED)
        db.commit()
    with SessionLocal() as db:
        state = store.load(db, lock=True)
        import copy
        after = copy.deepcopy(state.data)
        after["feed"] = after["feed"][:5]  # the rules cap the feed: rows that fall off are deleted
        store.save(db, state, after)
        db.commit()
    with SessionLocal() as db:
        assert store.load(db).data["feed"] == SEED["feed"][:5]
