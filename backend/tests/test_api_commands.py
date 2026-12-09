"""Command endpoints (phase 5): workflow actions over HTTP, saved in the database.

- The whole frontend scenario (tests/fixtures/actions_parity.json) replayed through the API ends in exactly the
  state the frontend store reached, with the same notices.
- Roles and states are checked on the server (403 / 409), bad input is a 422, a refused action changes nothing.
- Idempotency-Key, persistence, read marks, demo reset.
"""

import pytest
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.state_io import load_state
from tests.conftest import NOW
from tests.parity_utils import drop_none, first_difference, load_fixture, without_ids
from tests.test_actions_parity import thread_links, thread_of

BASE = "/api/v1"
MIN = 60_000


def state(api):
    with Session(api.engine) as session:
        return load_state(session)


def audit_count(api) -> int:
    return len(state(api).audit)


# ---- the frontend scenario through the API ------------------------------------------------------------------------


def call_step(api, step: dict):
    """Send one fixture step as the matching HTTP request."""
    a = step.get("args") or {}
    inv = step.get("invoiceId")
    as_ = api.as_(step["role"])
    tid = thread_of(state(api), step["threadOf"]) if step.get("threadOf") else None
    match step["action"]:
        case "processNewInvoice":
            return as_.post(f"{BASE}/demo/invoices")
        case "updateDraft":
            return as_.patch(f"{BASE}/invoices/{inv}/draft", json=a)
        case "sendDraft":
            return as_.post(f"{BASE}/invoices/{inv}/email")
        case "approve":
            return as_.post(f"{BASE}/invoices/{inv}/approval")
        case "escalate":
            return as_.post(f"{BASE}/invoices/{inv}/escalation", json={"note": a.get("note", "")})
        case "hold":
            return as_.post(f"{BASE}/invoices/{inv}/hold", json={"reason": a["reason"]})
        case "releaseHold":
            return as_.delete(f"{BASE}/invoices/{inv}/hold")
        case "reject":
            return as_.post(f"{BASE}/invoices/{inv}/recommendation-rejection", json={"reason": a["reason"]})
        case "override":
            return as_.post(f"{BASE}/invoices/{inv}/override", json={"action": a["alt"], "reason": a["reason"]})
        case "notDuplicate":
            return as_.post(f"{BASE}/invoices/{inv}/not-duplicate", json={"reason": a["reason"]})
        case "regenerateDraft":
            return as_.post(f"{BASE}/invoices/{inv}/draft/reset")
        case "sendFollowUp":
            return as_.post(f"{BASE}/threads/{tid}/follow-ups")
        case "simulateReply":
            return as_.post(f"{BASE}/threads/{tid}/simulated-replies")
        case "requesterReply":
            return as_.post(f"{BASE}/my-requests/{tid}/reply", json={"note": a["note"]})
        case "markThreadRead":
            return as_.post(f"{BASE}/threads/{tid}/read")
        case "markNotificationRead":
            nid = state(api).notifications[a["index"]].id
            return as_.post(f"{BASE}/notifications/{nid}/read")
        case "markAllNotificationsRead":
            return as_.post(f"{BASE}/notifications/read-all")
        case "bulkApprove":
            return as_.post(f"{BASE}/invoices/bulk-approval", json={"invoiceIds": a["ids"]})
        case "completeSeedProcessing":
            return as_.post(f"{BASE}/invoices/{inv}/processing")
        case "updateSettings":
            return as_.patch(f"{BASE}/settings", json={**a["patch"], "label": a["label"]})
        case "updateTemplate":
            return as_.put(f"{BASE}/settings/templates/{a['key']}", json=a["tpl"])
    raise AssertionError(step["action"])


def test_frontend_scenario_through_the_api(wapi, clock):
    fx = load_fixture("actions_parity.json")
    assert fx["now"] == NOW
    for step in fx["steps"]:
        clock.now = step["at"]
        r = call_step(wapi, step)
        assert r.status_code in (200, 201, 204), (step["name"], r.status_code, r.text)
        if step["notice"] is not None:
            assert drop_none(r.json()["notice"]) == drop_none(step["notice"]), step["name"]

    actual = state(wapi).to_json()
    expected = fx["final"]
    for key in expected:
        exp, act = drop_none(expected[key]), drop_none(actual[key])
        if key == "notifications":
            exp, act = thread_links(exp, expected["threads"]), thread_links(act, actual["threads"])
        if key in ("audit", "feed", "notifications", "threads"):
            exp, act = without_ids(exp), without_ids(act)
        diff = first_difference(exp, act, f"$.{key}")
        assert diff is None, diff


# ---- answers ------------------------------------------------------------------------------------------------------


def test_approve_sends_email_and_returns_updated_invoice(wapi):
    r = wapi.as_("clerk").post(f"{BASE}/invoices/INV-2207/approval")
    assert r.status_code == 200
    body = r.json()
    assert body["outcome"] == "email"
    assert body["notice"] == {
        "tone": "success",
        "title": "Email sent to Jonas Keller",
        "message": "INV-2207 is now awaiting reply · see Communications",
    }
    inv = body["invoice"]
    assert inv["invoice"]["awaitingReply"] is True
    assert inv["primaryAction"]["label"] == "Awaiting reply"
    assert [a["action"] for a in inv["auditEntries"]][-2:] == ["Recommendation approved", "Email sent to Jonas Keller"]
    assert inv["threads"][-1]["status"] == "Awaiting reply"
    # Saved: a new request sees it.
    again = wapi.as_("clerk").get(f"{BASE}/invoices/INV-2207").json()
    assert again["invoice"]["awaitingReply"] is True


def test_manager_approval_flow_f5(wapi):
    clerk = wapi.as_("clerk").post(f"{BASE}/invoices/INV-2215/approval")
    assert clerk.status_code == 403
    assert "Requires manager approval" in clerk.json()["error"]["message"]
    r = wapi.as_("manager").post(f"{BASE}/invoices/INV-2215/approval")
    assert r.status_code == 200
    inv = r.json()["invoice"]["invoice"]
    assert (inv["approval"], inv["approvedBy"], inv["status"]) == ("manager", "Daniel Weber", "Resolved")
    last = r.json()["invoice"]["auditEntries"][-1]
    assert (last["actor"], last["role"], last["outcome"]) == ("Daniel Weber", "Manager", "accepted")


def test_duplicate_confirmation_f4(wapi):
    before = wapi.as_("clerk").get(f"{BASE}/reports/dashboard").json()["kpis"]["duplicates"]
    r = wapi.as_("clerk").post(f"{BASE}/invoices/INV-2210/approval")
    assert r.json()["outcome"] == "duplicate"
    assert r.json()["invoice"]["invoice"]["status"] == "Rejected"
    assert wapi.as_("clerk").get(f"{BASE}/reports/dashboard").json()["kpis"]["duplicates"] == before + 1


def test_requester_confirms_delivery_f3(wapi):
    assert wapi.as_("clerk").post(f"{BASE}/invoices/INV-2209/approval").status_code == 200
    mine = wapi.as_("requester").get(f"{BASE}/my-requests").json()
    req = next(r for r in mine if r["invoiceId"] == "INV-2209")
    assert req["status"] == "Action needed"
    r = wapi.as_("requester").post(f"{BASE}/my-requests/{req['thread']['id']}/reply", json={"note": "All arrived."})
    assert r.status_code == 200, r.text
    assert r.json()["request"]["status"] == "Answered"
    assert "unitPrice" not in r.text and '"total"' not in r.text  # the requester never sees prices
    inv = wapi.as_("clerk").get(f"{BASE}/invoices/INV-2209").json()
    assert inv["invoice"]["status"] == "Matched"
    assert inv["goodsReceipt"]["no"] == "GRN-5530"


def test_process_new_invoice_f1(wapi):
    r = wapi.as_("clerk").post(f"{BASE}/demo/invoices")
    assert r.status_code == 201
    inv = r.json()["invoice"]["invoice"]
    assert (inv["id"], inv["status"], inv["approval"]) == ("INV-2231", "Matched", "auto")


def test_settings_change_reclassifies(wapi):
    r = wapi.as_("manager").patch(f"{BASE}/settings", json={"priceTolPct": 3})
    assert r.status_code == 200
    body = r.json()
    assert body["changed"] == ["priceTolPct"]
    assert body["settings"]["priceTolPct"] == 3
    assert "INV-2219" in body["reclassify"]["changedIds"]
    rules = wapi.as_("manager").get(f"{BASE}/audit-entries", params={"subjectId": "RULES"}).json()
    entries = rules["items"] if isinstance(rules, dict) else rules
    assert any(e["action"] == "Rule changed: price tolerance → 3%" for e in entries)
    assert wapi.as_("clerk").get(f"{BASE}/invoices/INV-2219").json()["invoice"]["status"] == "Matched"


def test_settings_without_change_does_nothing(wapi):
    before = audit_count(wapi)
    r = wapi.as_("manager").patch(f"{BASE}/settings", json={"priceTolPct": 2})
    assert r.status_code == 200
    assert r.json()["changed"] == []
    assert audit_count(wapi) == before


def test_template_update(wapi):
    tpl = {"name": "Price query", "subject": "Price {{invoice_no}}", "body": "Hello {{vendor_contact}}"}
    r = wapi.as_("manager").put(f"{BASE}/settings/templates/price", json=tpl)
    assert r.status_code == 200
    assert r.json()["settings"]["templates"]["price"] == tpl
    assert wapi.as_("manager").put(f"{BASE}/settings/templates/nope", json=tpl).status_code == 422


# ---- roles ---------------------------------------------------------------------------------------------------------

WRITE_ROUTES = [
    ("post", "/invoices/INV-2207/approval", None),
    ("post", "/invoices/bulk-approval", {"invoiceIds": ["INV-2207"]}),
    ("post", "/invoices/INV-2207/email", None),
    ("patch", "/invoices/INV-2207/draft", {"subject": "x"}),
    ("post", "/invoices/INV-2207/draft/reset", None),
    ("post", "/invoices/INV-2207/escalation", None),
    ("post", "/invoices/INV-2207/hold", {"reason": "x"}),
    ("delete", "/invoices/INV-2200/hold", None),
    ("post", "/invoices/INV-2207/recommendation-rejection", {"reason": "x"}),
    ("post", "/invoices/INV-2207/override", {"action": "resolve", "reason": "long enough reason"}),
    ("post", "/invoices/INV-2210/not-duplicate", {"reason": "long enough reason"}),
    ("post", "/invoices/INV-2228/processing", None),
    ("post", "/threads/x/follow-ups", None),
    ("post", "/threads/x/simulated-replies", None),
    ("post", "/threads/x/read", None),
    ("post", "/notifications/x/read", None),
    ("post", "/notifications/read-all", None),
    ("patch", "/settings", {"priceTolPct": 3}),
    ("put", "/settings/templates/price", {"name": "a", "subject": "b", "body": "c"}),
    ("post", "/demo/invoices", None),
]


@pytest.mark.parametrize(("method", "path", "body"), WRITE_ROUTES)
def test_requester_cannot_act(wapi, method, path, body):
    before = audit_count(wapi)
    r = getattr(wapi.as_("requester"), method)(f"{BASE}{path}", **({"json": body} if body else {}))
    assert r.status_code == 403, (path, r.status_code)
    assert audit_count(wapi) == before


@pytest.mark.parametrize(
    ("method", "path", "body"), [r for r in WRITE_ROUTES if r[1].startswith("/settings")], ids=["settings", "template"]
)
def test_clerk_cannot_change_rules(wapi, method, path, body):
    r = getattr(wapi.as_("clerk"), method)(f"{BASE}{path}", json=body)
    assert r.status_code == 403


def test_clerk_cannot_escalate_past_manager_by_override(wapi):
    r = wapi.as_("clerk").post(
        f"{BASE}/invoices/INV-2215/override", json={"action": "approve", "reason": "approve it anyway please"}
    )
    assert r.status_code == 403


def test_manager_does_not_escalate_to_himself(wapi):
    assert wapi.as_("manager").post(f"{BASE}/invoices/INV-2207/escalation").status_code == 403


def test_requester_cannot_answer_other_threads(wapi):
    s = state(wapi)
    supplier = next(t for t in s.threads if t.counterpart_type == "supplier")
    other = next(t for t in s.threads if t.counterpart_type == "requester" and t.counterpart_name != "Sophie Martin")
    for t in (supplier, other):
        r = wapi.as_("requester").post(f"{BASE}/my-requests/{t.id}/reply", json={"note": "hi"})
        assert r.status_code == 404


# ---- states (409) and input (422); a refused action changes nothing -----------------------------------------------


@pytest.mark.parametrize(
    ("role", "method", "path", "body", "status"),
    [
        ("clerk", "post", "/invoices/INV-9999/approval", None, 404),
        ("clerk", "post", "/invoices/INV-2186/approval", None, 409),  # closed (resolved by credit note)
        ("clerk", "post", "/invoices/INV-2216/approval", None, 409),  # awaiting reply
        ("clerk", "post", "/invoices/INV-2228/approval", None, 409),  # still processing
        ("clerk", "post", "/invoices/INV-2216/email", None, 409),
        ("clerk", "post", "/invoices/INV-2200/hold", {"reason": "again"}, 409),  # already on hold
        ("clerk", "post", "/invoices/INV-2207/hold", {"reason": "   "}, 422),
        ("clerk", "post", "/invoices/INV-2207/hold", {}, 422),
        ("clerk", "post", "/invoices/INV-2207/hold", {"reason": "x", "extra": 1}, 422),
        ("clerk", "delete", "/invoices/INV-2207/hold", None, 409),  # not on hold
        ("clerk", "delete", "/invoices/INV-2210/hold", None, 409),  # agent duplicate hold: use not-duplicate
        ("clerk", "post", "/invoices/INV-2207/not-duplicate", {"reason": "long enough reason"}, 409),
        ("clerk", "post", "/invoices/INV-2210/not-duplicate", {"reason": "short"}, 422),
        ("clerk", "post", "/invoices/INV-2207/override", {"action": "resolve", "reason": "short"}, 422),
        ("clerk", "post", "/invoices/INV-2207/override", {"action": "pay", "reason": "long enough reason"}, 422),
        ("clerk", "post", "/invoices/INV-2186/override", {"action": "resolve", "reason": "long enough reason"}, 409),
        ("clerk", "post", "/invoices/INV-2216/recommendation-rejection", {"reason": "no"}, 409),
        ("clerk", "patch", "/invoices/INV-2220/draft", {"subject": "x"}, 409),  # no draft
        ("clerk", "patch", "/invoices/INV-2207/draft", {}, 422),
        ("clerk", "post", "/invoices/INV-2229/processing", None, 200),
        ("clerk", "post", "/invoices/INV-2207/processing", None, 409),
        ("clerk", "post", "/invoices/bulk-approval", {"invoiceIds": []}, 422),
        ("manager", "patch", "/settings", {"priceTolPct": -1}, 422),
        ("manager", "patch", "/settings", {"autonomy": "always"}, 422),
        ("manager", "patch", "/settings", {"pay": True}, 422),
    ],
)
def test_guards(wapi, role, method, path, body, status):
    before = state(wapi).to_json()
    kwargs = {"json": body} if body is not None else {}
    r = getattr(wapi.as_(role), method)(f"{BASE}{path}", **kwargs)
    assert r.status_code == status, (path, r.status_code, r.text)
    if status >= 400:
        assert "error" in r.json()
        assert state(wapi).to_json() == before, "a refused action must change nothing"


def test_second_approval_conflicts(wapi):
    assert wapi.as_("clerk").post(f"{BASE}/invoices/INV-2207/approval").status_code == 200
    again = wapi.as_("manager").post(f"{BASE}/invoices/INV-2207/approval")
    assert again.status_code == 409
    assert "Awaiting reply" in again.json()["error"]["message"]


def test_follow_up_only_after_the_interval(wapi, clock):
    wapi.as_("clerk").post(f"{BASE}/invoices/INV-2207/approval")
    tid = thread_of(state(wapi), "INV-2207")
    clock.now = NOW + 47 * 60 * MIN
    assert wapi.as_("clerk").post(f"{BASE}/threads/{tid}/follow-ups").status_code == 409
    clock.now = NOW + 48 * 60 * MIN + 10 * MIN  # 48h10m: rounds to 48 hours, which reads as days
    r = wapi.as_("clerk").post(f"{BASE}/threads/{tid}/follow-ups")
    assert r.status_code == 200
    assert r.json()["thread"]["status"] == "Follow-up sent"
    assert "Following up on our message from 2 days ago" in r.json()["thread"]["messages"][-1]["body"]


def test_reply_only_when_awaited(wapi):
    closed = next(t for t in state(wapi).threads if t.status == "Closed")
    assert wapi.as_("clerk").post(f"{BASE}/threads/{closed.id}/simulated-replies").status_code == 409
    assert wapi.as_("clerk").post(f"{BASE}/threads/nope/simulated-replies").status_code == 404


def test_bulk_approval_reports_skipped_items(wapi):
    r = wapi.as_("clerk").post(f"{BASE}/invoices/bulk-approval", json={"invoiceIds": ["INV-2212", "INV-2215", "X"]})
    assert r.status_code == 200
    body = r.json()
    assert body["approved"] == 1
    assert [(x["invoiceId"], x["outcome"]) for x in body["results"]] == [
        ("INV-2212", "email"),
        ("INV-2215", None),
        ("X", None),
    ]
    assert body["results"][2]["error"] == "not found"


# ---- idempotency ---------------------------------------------------------------------------------------------------


def test_idempotency_key_replays_the_first_answer(wapi):
    h = {"Idempotency-Key": "k-1"}
    first = wapi.as_("clerk").post(f"{BASE}/invoices/INV-2207/approval", headers=h)
    n = audit_count(wapi)
    second = wapi.as_("clerk").post(f"{BASE}/invoices/INV-2207/approval", headers=h)
    assert (first.status_code, second.status_code) == (200, 200)
    assert second.json() == first.json()
    assert second.headers.get("Idempotent-Replayed") == "true"
    assert "Idempotent-Replayed" not in first.headers
    assert audit_count(wapi) == n, "the retry must not run the action again"


def test_idempotency_key_for_a_different_request(wapi):
    h = {"Idempotency-Key": "k-2"}
    assert wapi.as_("clerk").post(f"{BASE}/invoices/INV-2207/hold", json={"reason": "a"}, headers=h).status_code == 200
    r = wapi.as_("clerk").post(f"{BASE}/invoices/INV-2219/hold", json={"reason": "a"}, headers=h)
    assert r.status_code == 422
    assert "Idempotency-Key" in r.json()["error"]["message"]


def test_idempotency_keys_survive_saves_and_reset_clears_them(wapi):
    h = {"Idempotency-Key": "k-3"}
    wapi.as_("clerk").post(f"{BASE}/invoices/INV-2207/approval", headers=h)
    wapi.as_("clerk").post(f"{BASE}/invoices/INV-2219/approval")  # another save must keep the key
    assert wapi.as_("clerk").post(f"{BASE}/invoices/INV-2207/approval", headers=h).status_code == 200
    assert wapi.as_("clerk").post(f"{BASE}/demo/reset").status_code == 200
    # After the reset the key is forgotten: the approval runs again on the fresh seed.
    r = wapi.as_("clerk").post(f"{BASE}/invoices/INV-2207/approval", headers=h)
    assert r.status_code == 200
    assert "Idempotent-Replayed" not in r.headers


# ---- read marks, reset ---------------------------------------------------------------------------------------------


def test_read_marks(wapi):
    unread = next(t for t in state(wapi).threads if t.unread)
    assert wapi.as_("clerk").post(f"{BASE}/threads/{unread.id}/read").status_code == 204
    assert not next(t for t in state(wapi).threads if t.id == unread.id).unread
    assert wapi.as_("clerk").post(f"{BASE}/threads/nope/read").status_code == 404

    note = state(wapi).notifications[0]
    assert wapi.as_("clerk").post(f"{BASE}/notifications/{note.id}/read").status_code == 204
    assert wapi.as_("clerk").post(f"{BASE}/notifications/nope/read").status_code == 404
    n_unread = sum(1 for n in state(wapi).notifications if not n.read)
    assert wapi.as_("clerk").post(f"{BASE}/notifications/read-all").json() == {"updated": n_unread}
    assert wapi.as_("clerk").post(f"{BASE}/notifications/read-all").json() == {"updated": 0}


def test_reset_restores_the_seed(wapi):
    seed = state(wapi).to_json()
    wapi.as_("clerk").post(f"{BASE}/invoices/INV-2207/approval")
    wapi.as_("manager").patch(f"{BASE}/settings", json={"priceTolPct": 5})
    r = wapi.as_("requester").post(f"{BASE}/demo/reset")
    assert r.status_code == 200
    assert r.json()["counts"]["invoices"] == 50
    after = state(wapi).to_json()
    assert drop_none(after["invoices"]) == drop_none(seed["invoices"])
    assert after["settings"] == seed["settings"]


def test_demo_routes_off_outside_demo_mode(wapi, monkeypatch):
    monkeypatch.setenv("AP_DEMO_MODE", "false")
    get_settings.cache_clear()
    try:
        assert wapi.as_("clerk").post(f"{BASE}/demo/reset").status_code == 404
        assert wapi.as_("clerk").post(f"{BASE}/demo/invoices").status_code == 404
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
