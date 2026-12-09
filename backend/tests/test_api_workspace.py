"""The workspace snapshot and its revision (phase 7: what the web app loads and polls)."""

import json

from sqlalchemy.orm import Session

from app.db.state_io import load_state
from app.engine.ts_json import ts_json
from tests.conftest import NOW

BASE = "/api/v1"

# The keys the web app persists (frontend/src/store/persist.ts PERSISTED_KEYS), in order.
PERSISTED_KEYS = [
    "vendors",
    "catalog",
    "invoices",
    "pos",
    "grns",
    "threads",
    "documents",
    "audit",
    "feed",
    "notifications",
    "settings",
    "history",
    "yesterday",
    "counters",
]


def revision(api, role: str = "clerk") -> int:
    r = api.as_(role).get(f"{BASE}/workspace/revision")
    assert r.status_code == 200
    return r.json()["revision"]


def test_snapshot_is_the_stored_workspace_in_the_frontend_shape(wapi):
    r = wapi.as_("clerk").get(f"{BASE}/workspace")
    assert r.status_code == 200
    body = r.json()
    assert list(body["data"]) == PERSISTED_KEYS
    with Session(wapi.engine) as session:
        assert body["data"] == json.loads(json.dumps(ts_json(load_state(session))))
    assert body["revision"] == revision(wapi)
    assert len(body["data"]["invoices"]) == 50 and body["data"]["counters"]["invoice"] == 2231
    assert body["data"]["invoices"]["INV-2220"]["approval"] is None  # present as null: the frontend tests !== null
    assert "heldBy" not in body["data"]["invoices"]["INV-2220"]  # optional and empty: left out


def test_snapshot_is_for_ap_staff_only(wapi):
    assert wapi.as_("manager").get(f"{BASE}/workspace").status_code == 200
    assert wapi.as_("requester").get(f"{BASE}/workspace").status_code == 403  # it has prices
    assert wapi.get(f"{BASE}/workspace").status_code == 401
    assert revision(wapi, "requester") >= 0  # the revision carries no data: every role may poll it


def test_every_write_raises_the_revision(wapi):
    r0 = revision(wapi)
    wapi.as_("clerk").post(f"{BASE}/invoices/INV-2207/approval")
    r1 = revision(wapi)
    assert r1 == r0 + 1
    wapi.as_("clerk").post(f"{BASE}/notifications/read-all")
    assert revision(wapi) == r1 + 1
    tid = wapi.as_("clerk").get(f"{BASE}/threads").json()[0]["id"]
    wapi.as_("clerk").post(f"{BASE}/threads/{tid}/read")
    assert revision(wapi) == r1 + 2
    wapi.as_("requester").post(f"{BASE}/demo/reset")
    assert revision(wapi) == r1 + 3  # never goes back, even when the data does


def test_refused_and_replayed_commands_do_not_raise_the_revision(wapi):
    h = {"Idempotency-Key": "ws-1"}
    assert wapi.as_("clerk").post(f"{BASE}/invoices/INV-2207/approval", headers=h).status_code == 200
    r1 = revision(wapi)
    assert wapi.as_("clerk").post(f"{BASE}/invoices/INV-2207/approval", headers=h).status_code == 200  # replay
    assert wapi.as_("clerk").post(f"{BASE}/invoices/INV-2215/approval").status_code == 403  # needs the manager
    assert revision(wapi) == r1


def test_snapshot_follows_commands(wapi):
    wapi.as_("clerk").post(f"{BASE}/invoices/INV-2210/approval")  # confirm the duplicate
    data = wapi.as_("clerk").get(f"{BASE}/workspace").json()["data"]
    assert data["invoices"]["INV-2210"]["status"] == "Rejected"
    assert data["audit"][-1]["invoiceId"] == "INV-2210"
    assert data["invoices"]["INV-2210"]["resolvedAt"] == NOW


# ---- null versus missing: the snapshot is what JSON.stringify of the TypeScript state gives -----------------------


def _without_random_ids(state: dict) -> dict:
    from tests.parity_utils import RANDOM_ID_LISTS, without_ids

    return {k: without_ids(v) if k in RANDOM_ID_LISTS else v for k, v in state.items()}


def test_snapshot_matches_the_typescript_seed_key_for_key():
    """Exact, empty values included: a ``null`` the frontend expects is there, an absent key stays absent."""
    from app.engine.ts_json import ts_json
    from app.seed.build import build_initial_state
    from tests.parity_utils import first_difference, load_fixture

    for seed in load_fixture("seed_parity.json")["seeds"]:
        actual = json.loads(json.dumps(ts_json(build_initial_state(seed["now"]))))
        diff = first_difference(_without_random_ids(seed["state"]), _without_random_ids(actual))
        assert diff is None, diff


def test_snapshot_matches_the_typescript_state_after_every_action():
    """The 38-step scenario (every action, all roles) ends in the same JSON as the frontend store, key for key."""
    from app.engine.ts_json import ts_json
    from app.seed.build import build_initial_state
    from tests.parity_utils import first_difference, load_fixture
    from tests.test_actions_parity import apply_step, thread_links

    fx = load_fixture("actions_parity.json")
    s = build_initial_state(fx["now"])
    for step in fx["steps"]:
        apply_step(s, step)
    actual = json.loads(json.dumps(ts_json(s)))
    expected = dict(fx["final"])
    expected["notifications"] = thread_links(expected["notifications"], expected["threads"])
    actual["notifications"] = thread_links(actual["notifications"], actual["threads"])
    diff = first_difference(_without_random_ids(expected), _without_random_ids(actual))
    assert diff is None, diff
