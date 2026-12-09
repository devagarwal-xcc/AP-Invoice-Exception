"""Dashboard, queue and report numbers on the server must equal the browser selectors' numbers
(golden data from `npm run seed:export`), for the seed and for a busy state after real actions."""
import copy
import json
from pathlib import Path

import pytest

from app.domain import actions, metrics
from app.domain.actions import make_ctx
from app.domain.replies import receive_reply
from .test_engine_parity import SEED, assert_same, norm

MG = json.loads((Path(__file__).parent / "golden" / "metrics_golden.json").read_text(encoding="utf-8"))
NOW = MG["now"]


def busy_state():
    s = copy.deepcopy(SEED)
    A, D, E = MG["sequence"]["A"], MG["sequence"]["D"], MG["sequence"]["E"]
    clerk = make_ctx(s, "Priya Sharma", "clerk")
    actions.apply_command(clerk, "approve", s["invoices"][A], {}, NOW)
    actions.apply_command(clerk, "approve", s["invoices"][D], {}, NOW)
    thread = next(t for t in s["threads"] if t["invoiceId"] == A and t["status"] != "Closed")["id"]
    receive_reply(clerk, thread, "", False, NOW)
    actions.apply_command(make_ctx(s, "Daniel Weber", "manager"), "approve", s["invoices"][E], {}, NOW)
    return s


@pytest.mark.parametrize("name", ["seed", "busy"])
def test_metrics_match_the_browser_selectors(name):
    s = SEED if name == "seed" else busy_state()
    g = MG[name]
    assert_same(metrics.compute_kpis(s, NOW), g["kpis"], "kpis")
    for role in ("clerk", "manager"):
        got = [{"rank": q["rank"], "id": q["inv"]["id"], "priority": q["priority"], "action": q["action"]} for q in metrics.queue_items(s, role, NOW)]
        assert_same(norm(got), norm(g["queue"][role]), f"queue.{role}")
        assert_same(metrics.needs_attention(s, role, NOW), g["attention"][role], f"attention.{role}")
    assert_same(metrics.exceptions_by_type(s), g["byType"], "byType")
    assert_same(metrics.resolved_per_day(s, NOW), g["perDay"], "perDay")
    assert_same(metrics.acceptance(s), g["acceptance"], "acceptance")
    assert_same(norm(metrics.weekly_reports(s, NOW)), norm(g["weekly"]), "weekly")
    assert metrics.unread_threads(s) == g["unread"]


def test_the_busy_state_really_differs_from_the_seed():
    assert MG["busy"]["kpis"]["openExceptions"] < MG["seed"]["kpis"]["openExceptions"] and MG["busy"]["acceptance"]["total"] > MG["seed"]["acceptance"]["total"]
