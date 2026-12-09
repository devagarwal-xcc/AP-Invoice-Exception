"""The Python actions must change the workspace exactly like the frontend store's actions.

The fixture is produced by ``npm run parity:export`` (frontend/tests/export-actions.ts): the real Zustand store,
on the seed with a fixed clock, is driven through demo flows F1–F5 and every other action. After each step it
recorded the changed invoices, POs and goods receipts, the new audit entries, feed items and notifications, the
threads, settings, counters and the notice (toast). Random uid() ids are left out of the comparison.
"""

import json
import re

import pytest

from app.engine import actions
from app.engine.agent import USERS
from app.engine.models import EmailTemplate
from app.engine.state import AppState
from app.seed.build import build_initial_state
from tests.parity_utils import drop_none, first_difference, load_fixture, without_ids


def fixture() -> dict:
    return load_fixture("actions_parity.json")


def snake(key: str) -> str:
    return "".join(f"_{c.lower()}" if c.isupper() else c for c in key)


def thread_of(s: AppState, invoice_id: str) -> str:
    """The invoice's open thread, or its last one (same rule as the export)."""
    threads = [t for t in s.threads if t.invoice_id == invoice_id]
    open_ = [t for t in threads if t.status != "Closed"]
    return (open_ or threads)[-1].id


def apply_step(s: AppState, step: dict) -> actions.Outcome | None:
    """Run one fixture step with the Python actions."""
    role, now, a = step["role"], step["at"], step.get("args") or {}
    inv = step.get("invoiceId")
    thread = thread_of(s, step["threadOf"]) if step.get("threadOf") else None
    match step["action"]:
        case "processNewInvoice":
            return actions.process_new_invoice(s, now)
        case "updateDraft":
            return actions.update_draft(s, inv, role, now, {snake(k): v for k, v in a.items()})
        case "sendDraft":
            return actions.send_draft(s, inv, role, now)
        case "approve":
            return actions.approve(s, inv, role, now)
        case "escalate":
            return actions.escalate(s, inv, role, now, a.get("note", ""))
        case "hold":
            return actions.hold(s, inv, role, now, a["reason"])
        case "releaseHold":
            return actions.release_hold(s, inv, role, now)
        case "reject":
            return actions.reject_recommendation(s, inv, role, now, a["reason"])
        case "override":
            return actions.override(s, inv, role, now, a["alt"], a["reason"])
        case "notDuplicate":
            return actions.not_duplicate(s, inv, role, now, a["reason"])
        case "regenerateDraft":
            return actions.regenerate_draft(s, inv, role, now)
        case "sendFollowUp":
            return actions.send_follow_up(s, thread, role, now)
        case "simulateReply":
            return actions.receive_reply(s, thread, now)
        case "requesterReply":
            return actions.receive_reply(s, thread, now, a["note"], from_requester=True)
        case "markThreadRead":
            actions.mark_thread_read(s, thread)
            return None
        case "markNotificationRead":
            actions.mark_notification_read(s, s.notifications[a["index"]].id)
            return None
        case "markAllNotificationsRead":
            actions.mark_all_notifications_read(s)
            return None
        case "bulkApprove":
            return actions.bulk_approve(s, a["ids"], role, now)
        case "completeSeedProcessing":
            return actions.complete_processing(s, inv, now)
        case "updateSettings":
            patch = {snake(k): v for k, v in a["patch"].items()}
            return actions.update_settings(s, patch, a["label"], role, now)
        case "updateTemplate":
            return actions.update_template(s, a["key"], EmailTemplate.model_validate(a["tpl"]), role, now)
    raise AssertionError(f"unknown action {step['action']}")


def thread_links(notifications: list[dict], threads: list[dict]) -> list[dict]:
    """Links to threads carry random ids: replace them with the thread's position."""
    pos = {t["id"]: i for i, t in enumerate(threads)}

    def fix(n: dict) -> dict:
        link = re.sub(r"/communications/(th-[0-9a-z]+)", lambda m: f"/communications/#{pos.get(m[1], '?')}", n["link"])
        return {**n, "link": link}

    return [fix(n) for n in notifications]


def changed(before: dict, after: dict) -> dict:
    return {
        k: v for k, v in after.items() if json.dumps(before.get(k), sort_keys=True) != json.dumps(v, sort_keys=True)
    }


def step_record(before: dict, after: dict) -> dict:
    old_feed = {f["id"] for f in before["feed"]}
    old_notes = {n["id"] for n in before["notifications"]}
    return {
        "invoices": changed(before["invoices"], after["invoices"]),
        "pos": changed(before["pos"], after["pos"]),
        "grns": changed(before["grns"], after["grns"]),
        "newAudit": without_ids(after["audit"][len(before["audit"]) :]),
        "newFeed": without_ids([f for f in after["feed"] if f["id"] not in old_feed]),
        "newNotifications": without_ids(
            thread_links([n for n in after["notifications"] if n["id"] not in old_notes], after["threads"])
        ),
        "notificationsRead": [n["read"] for n in after["notifications"]],
        "threads": without_ids(after["threads"]),
        "settings": after["settings"],
        "counters": after["counters"],
    }


def expected_record(step: dict) -> dict:
    rec = {k: drop_none(step[k]) for k in ("invoices", "pos", "grns", "notificationsRead", "settings", "counters")}
    for k in ("newAudit", "newFeed", "newNotifications", "threads"):
        rec[k] = without_ids(drop_none(step[k]))
    rec["newNotifications"] = thread_links(rec["newNotifications"], step["threads"])
    return rec


@pytest.fixture(scope="module")
def replay() -> list[tuple[dict, dict, actions.Outcome | None]]:
    """Run the whole scenario once; each test then checks one step."""
    s = build_initial_state(fixture()["now"])
    out = []
    for step in fixture()["steps"]:
        before = s.to_json()
        outcome = apply_step(s, step)
        out.append((step, step_record(before, s.to_json()), outcome))
    out.append(({"name": "final"}, s.to_json(), None))
    return out


STEP_NAMES = [st["name"] for st in fixture()["steps"]]


@pytest.mark.parametrize("index", range(len(STEP_NAMES)), ids=STEP_NAMES)
def test_step_changes_state_identically(replay, index):
    step, actual, _ = replay[index]
    expected = expected_record(step)
    for key in expected:
        diff = first_difference(expected[key], drop_none(actual[key]), f"$.{key}")
        assert diff is None, f"{step['name']}: {diff}"


@pytest.mark.parametrize("index", range(len(STEP_NAMES)), ids=STEP_NAMES)
def test_step_notice_identical(replay, index):
    step, _, outcome = replay[index]
    if step["notice"] is None:  # the frontend showed no toast (draft edits, read marks, an unchanged rule)
        return
    assert outcome is not None
    assert drop_none(outcome.notice.to_json()) == drop_none(step["notice"])


def test_final_state_identical(replay):
    _, actual, _ = replay[-1]
    expected = fixture()["final"]
    for key in expected:
        exp, act = drop_none(expected[key]), drop_none(actual[key])
        if key == "notifications":
            exp, act = thread_links(exp, expected["threads"]), thread_links(act, actual["threads"])
        if key in ("audit", "feed", "notifications", "threads"):
            exp, act = without_ids(exp), without_ids(act)
        diff = first_difference(exp, act, f"$.{key}")
        assert diff is None, diff


def test_scenario_covers_every_action():
    """Guard against a thin fixture: every action and both reply kinds are exercised, by all three roles."""
    steps = fixture()["steps"]
    assert {st["action"] for st in steps} >= {
        "processNewInvoice", "updateDraft", "sendDraft", "approve", "escalate", "hold", "releaseHold", "reject",
        "override", "notDuplicate", "regenerateDraft", "sendFollowUp", "simulateReply", "requesterReply",
        "markThreadRead", "markNotificationRead", "markAllNotificationsRead", "bulkApprove",
        "completeSeedProcessing", "updateSettings", "updateTemplate",
    }  # fmt: skip
    assert {st["role"] for st in steps} == set(USERS)
    assert {st["args"]["alt"] for st in steps if st["action"] == "override"} == {"approve", "reject", "resolve"}
