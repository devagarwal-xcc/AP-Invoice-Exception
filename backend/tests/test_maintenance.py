import copy

from app import maintenance, workspace_store as store
from app.db import SessionLocal
from app.domain.followups import scan_due_followups
from app.domain.fmt import HOUR
from app.models import AuthSession

from .test_engine_parity import SEED


def waiting(s):
    return [t for t in s["threads"] if t["status"] == "Awaiting reply"]


def test_a_due_follow_up_is_flagged_once_per_email_and_never_sent():
    s = copy.deepcopy(SEED)
    now = max(t["lastOutboundAt"] for t in s["threads"]) + 100 * HOUR
    due = [t["id"] for t in waiting(s) if now - t["lastOutboundAt"] >= s["settings"]["followUpHours"] * HOUR]
    msgs = {t["id"]: len(t["messages"]) for t in s["threads"]}
    n_notes = len(s["notifications"])
    flagged = scan_due_followups(s, now)
    assert set(flagged) >= set(due) and flagged
    assert len(s["notifications"]) == n_notes + len(flagged) and s["notifications"][0]["title"].startswith("Follow-up due on INV-")
    assert {t["id"]: len(t["messages"]) for t in s["threads"]} == msgs  # nothing was sent: a person decides
    assert scan_due_followups(s, now + HOUR) == []  # not repeated for the same outbound email
    t = next(x for x in s["threads"] if x["id"] == flagged[0])
    t["lastOutboundAt"] = now  # a follow-up was sent: the clock restarts
    assert scan_due_followups(s, now + 10 * HOUR) == [] and flagged[0] in scan_due_followups(s, now + 200 * HOUR)


def test_closed_and_resolved_work_is_not_flagged():
    s = copy.deepcopy(SEED)
    t = waiting(s)[0]
    t["lastOutboundAt"] = 0
    s["invoices"][t["invoiceId"]]["status"] = "Resolved"
    assert t["id"] not in scan_due_followups(s, 10**13)
    t2 = waiting(s)[1]
    t2["status"] = "Closed"
    assert t2["id"] not in scan_due_followups(s, 10**13)


def test_the_scan_persists_flags_through_the_store_and_purges_old_sessions(client, clerk):
    with SessionLocal() as db:
        state = store.load(db, lock=True)
        after = copy.deepcopy(state.data)
        waiting(after)[0]["lastOutboundAt"] = 1  # waited for ages
        store.save(db, state, after)
        db.commit()
    with SessionLocal() as db:
        flagged = maintenance.flag_due_followups(db)
    assert flagged
    with SessionLocal() as db:
        assert maintenance.flag_due_followups(db) == []  # idempotent
        d = store.load(db).data
    assert any(n["title"].startswith("Follow-up due on") for n in d["notifications"])
    with SessionLocal() as db:
        db.add(AuthSession(token="old", user_id=db.query(AuthSession).first().user_id, expires_at="2000-01-01T00:00:00.000Z"))
        db.commit()
        assert maintenance.purge_expired_sessions(db) == 1
        assert db.get(AuthSession, "old") is None and db.query(AuthSession).count() >= 1  # live sessions stay
    assert maintenance.run_once() == {"followUpsFlagged": 0, "sessionsPurged": 0, "idempotencyKeysPurged": 0}
