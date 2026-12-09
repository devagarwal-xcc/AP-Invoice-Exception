"""The Python seed and agent must build and change the workspace exactly like the TypeScript ones.

The fixture is produced by ``npm run parity:export`` (frontend/tests/export-seed.ts): the full persisted seed state
at two clocks, and four rule changes followed by reclassifyAll. Random uid() ids are left out of the comparison.
"""

import pytest

from app.engine.agent import compute_kpis, reclassify_all, uid
from app.seed.build import build_initial_state
from tests.parity_utils import comparable_state, drop_none, first_difference, load_fixture, without_ids


def fixture() -> dict:
    return load_fixture("seed_parity.json")


@pytest.mark.parametrize("index", range(len(fixture()["seeds"])))
def test_seed_state_identical(index):
    expected = fixture()["seeds"][index]
    actual = build_initial_state(expected["now"]).to_json()
    assert set(actual) == set(expected["state"]), "persisted keys differ"
    for key in expected["state"]:
        diff = first_difference(
            comparable_state({key: expected["state"][key]}), comparable_state({key: actual[key]}), f"$.{key}"
        )
        assert diff is None, diff


@pytest.mark.parametrize("name", [r["name"] for r in fixture()["ruleChanges"]])
def test_rule_change_reclassifies_identically(name):
    rc = next(r for r in fixture()["ruleChanges"] if r["name"] == name)
    now = fixture()["seeds"][0]["now"]
    s = build_initial_state(now)
    s.settings = s.settings.model_copy(update=_snake(rc["patch"]))
    result = reclassify_all(s, "Daniel Weber", rc["at"])

    assert result.to_json() == rc["result"]
    actual = s.to_json()
    for key in ("invoices", "audit", "feed", "notifications"):
        exp = drop_none(rc[key])
        act = drop_none(actual[key])
        if key != "invoices":
            exp, act = without_ids(exp), without_ids(act)
        diff = first_difference(exp, act, f"$.{key}")
        assert diff is None, diff


def test_rule_changes_actually_change_something():
    """Guard against a vacuous fixture: the rule changes must move invoices."""
    assert sum(len(r["result"]["changedIds"]) for r in fixture()["ruleChanges"]) > 0


def test_seed_is_deterministic_apart_from_ids():
    a = comparable_state(build_initial_state(1_800_000_000_000).to_json())
    b = comparable_state(build_initial_state(1_800_000_000_000).to_json())
    assert a == b


def test_seed_shape():
    s = build_initial_state(1_800_000_000_000)
    assert len(s.vendors) == 12
    assert sorted(s.invoices) == [f"INV-{n}" for n in range(2180, 2230)]
    assert s.counters.invoice == 2231 and s.counters.grn == 5530 and s.counters.doc == 3
    assert [d.id for d in s.documents] == ["DOC-0002", "DOC-0001"]
    assert s.grns["PO-8106"].no == "GRN-8506" and "PO-8106" not in s.pos  # a GRN waiting for its PO
    assert s.invoices["INV-2210"].status == "On hold" and s.invoices["INV-2210"].duplicate_of == "INV-2198"
    assert s.invoices["INV-2215"].escalated is True
    assert s.invoices["INV-2228"].status == "Processing" and s.invoices["INV-2229"].status == "Processing"
    kpis = compute_kpis(s, 1_800_000_000_000)
    assert kpis["openExceptions"] == s.yesterday.open_exceptions - 2


def test_uid_unique_and_shaped():
    ids = {uid("au") for _ in range(2000)}
    assert len(ids) == 2000
    assert all(i.startswith("au-") for i in ids)


def _snake(patch: dict) -> dict:
    import re

    return {re.sub(r"(?<!^)(?=[A-Z])", "_", k).lower(): v for k, v in patch.items()}


# ---- queue, dashboard and report figures (selectors.ts) ---------------------------------------------------

ROLES = ("clerk", "manager", "requester")


@pytest.mark.parametrize("index", range(len(fixture()["seeds"])))
def test_selectors_identical(index):
    from app.engine.selectors import (
        acceptance,
        exceptions_by_type,
        needs_attention,
        queue_items,
        resolved_per_day,
        unread_threads,
        weekly_reports,
    )

    expected = fixture()["seeds"][index]["selectors"]
    now = fixture()["seeds"][index]["now"]
    s = build_initial_state(now)
    actual = {
        "kpis": compute_kpis(s, now),
        "queue": {
            r: [
                {"id": q["inv"].id, "priority": q["priority"], "rank": q["rank"], "action": q["action"]}
                for q in queue_items(s, r, now)
            ]
            for r in ROLES
        },
        "needsAttention": {r: needs_attention(s, r, now) for r in ROLES},
        "exceptionsByType": exceptions_by_type(s),
        "resolvedPerDay": resolved_per_day(s, now),
        "acceptance": acceptance(s),
        "weeklyReports": weekly_reports(s, now),
        "unreadThreads": unread_threads(s),
    }
    for key in expected:
        diff = first_difference(drop_none(expected[key]), drop_none(actual[key]), f"$.{key}")
        assert diff is None, diff
