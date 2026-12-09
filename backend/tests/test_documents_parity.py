"""The Python document reader and review logic must behave exactly like the legacy reader and the frontend store.

Fixture: ``npm run parity:export`` (frontend/tests/export-documents.ts):
- frontend/tests/support/extract.ts on all 26 sample files (text and extraction);
- the upload scenarios S1–S10 and guard rails driven through the real store (upload, pre-filled form, checks,
  confirm, agent), with what changed after each step.
The Python reader adds two keys the legacy one does not have (``method``, ``checks``); they are compared separately.
"""

import pytest

from app.documents.pdf_text import pdf_text
from app.documents.reader import read_document
from app.engine import documents as docs
from app.engine.actions import ActionError
from app.engine.state import AppState, Extraction
from app.seed.build import build_initial_state
from tests.parity_utils import drop_none, first_difference, load_fixture, without_ids
from tests.test_actions_parity import changed, snake, thread_links

SAMPLES = load_fixture("documents_parity.json")["samples"]
STEPS = load_fixture("documents_parity.json")["steps"]
NEW_KEYS = ("method", "checks")


def fixture() -> dict:
    return load_fixture("documents_parity.json")


def sample_bytes(name: str) -> bytes:
    from app.core.config import get_settings

    return (get_settings().samples_dir / name).read_bytes()


def legacy_view(extraction: dict) -> dict:
    return {k: v for k, v in extraction.items() if k not in NEW_KEYS}


# ---- reader ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("sample", SAMPLES, ids=[s["file"] for s in SAMPLES])
def test_reader_identical(sample):
    data = sample_bytes(sample["file"])
    if sample["text"] is not None:
        assert pdf_text(data) == sample["text"]
    actual = read_document(data, fixture()["now"]).to_json()
    expected = dict(sample["extraction"])
    if actual["method"] == "none":  # images: the server's message says that no OCR engine is set up
        assert "no OCR engine" in actual["message"]
        expected.pop("message")
        actual.pop("message")
    diff = first_difference(drop_none(expected), drop_none(legacy_view(actual)))
    assert diff is None, diff


@pytest.mark.parametrize("sample", SAMPLES, ids=[s["file"] for s in SAMPLES])
def test_reader_checks_find_nothing_wrong_in_the_samples(sample):
    e = read_document(sample_bytes(sample["file"]), fixture()["now"])
    if sample["file"].endswith(".pdf"):
        assert e.method == "pdf-text"
        assert [c.text for c in e.checks if c.tone != "ok"] == []
    else:
        assert e.method == "none" and not e.ok


# ---- review and confirm ----------------------------------------------------------------------------------------------


def apply_adjust(form: docs.DocForm, adjust: dict | None) -> docs.DocForm:
    if not adjust:
        return form
    data = form.model_dump()
    for k, v in adjust.items():
        if k == "newVendor":
            data["new_vendor"].update({snake(a): b for a, b in v.items()})
        elif k == "lines":
            data["lines"] = [{snake(a): b for a, b in ln.items()} for ln in v]
        else:
            data[snake(k)] = v
    return docs.DocForm.model_validate(data)


def strip_new_keys(documents: list[dict]) -> list[dict]:
    """Leave out the reader's new keys, and the message on images (the server says why OCR did not run)."""
    out = []
    for d in documents:
        e = legacy_view(d["extraction"])
        if d["mime"].startswith("image/"):
            e.pop("message", None)
        out.append({**d, "extraction": e})
    return out


def record(before: dict, after: dict) -> dict:
    old_feed = {f["id"] for f in before["feed"]}
    old_notes = {n["id"] for n in before["notifications"]}
    return {
        "invoices": changed(before["invoices"], after["invoices"]),
        "pos": changed(before["pos"], after["pos"]),
        "grns": changed(before["grns"], after["grns"]),
        "vendors": changed(before["vendors"], after["vendors"]),
        "vendorMeta": changed(before["catalog"]["vendorMeta"], after["catalog"]["vendorMeta"]),
        "documents": strip_new_keys(after["documents"]),
        "newAudit": without_ids(after["audit"][len(before["audit"]) :]),
        "newFeed": without_ids([f for f in after["feed"] if f["id"] not in old_feed]),
        "newNotifications": without_ids(
            thread_links([n for n in after["notifications"] if n["id"] not in old_notes], after["threads"])
        ),
        "threads": without_ids(after["threads"]),
        "counters": after["counters"],
    }


def run_step(s: AppState, step: dict, last_doc: str) -> dict:
    now, kind = step["at"], step["kind"]
    out: dict = {"docId": None, "form": None, "checks": None, "result": None, "notice": None}
    if kind in ("upload", "blank"):
        up = step["upload"]
        if kind == "upload":
            extraction = read_document(sample_bytes(step["file"]), now)
        else:
            extraction = Extraction.model_validate(up["extraction"])
        doc = docs.new_doc_record(
            s,
            file_id=up["fileId"],
            file_name=up["fileName"],
            mime=up["mime"],
            size=up["size"],
            extraction=extraction,
            role="clerk",
            now=now,
        )
        doc_id = doc.id
    elif kind == "confirmExisting":
        doc_id = step["docId"]
    else:
        doc_id = last_doc
    out["docId"] = doc_id

    if kind == "discardLast":
        out["notice"] = docs.discard_document(s, doc_id, "clerk", now, step["reason"]).notice.to_json()
        return out
    doc = next(d for d in s.documents if d.id == doc_id)
    form = apply_adjust(docs.initial_form(s, doc, now), step.get("adjust"))
    out["form"] = form.to_json()
    out["checks"] = [c.to_json() for c in docs.check_form(s, doc, form)]
    if kind == "checkLast":
        return out
    try:
        o = docs.confirm_document(s, doc_id, form, "clerk", now)
        out["result"] = {"ok": True, "rechecked": o.extra["rechecked"], "summary": o.extra["summary"]}
        if o.extra["invoiceId"]:
            out["result"]["invoiceId"] = o.extra["invoiceId"]
        out["notice"] = o.notice.to_json()
    except ActionError as e:
        out["result"] = {"ok": False, "error": e.message, "rechecked": [], "summary": ""}
        out["notice"] = {"tone": "error", "title": "Cannot confirm document", "message": e.message}
    return out


@pytest.fixture(scope="module")
def replay() -> list:
    s = build_initial_state(fixture()["now"])
    results = []
    last = ""
    for step in STEPS:
        before = s.to_json()
        out = run_step(s, step, last)
        last = out["docId"]
        results.append((step, out, record(before, s.to_json())))
    results.append(({"name": "final"}, None, s.to_json()))
    return results


NAMES = [st["name"] for st in STEPS]


@pytest.mark.parametrize("index", range(len(STEPS)), ids=NAMES)
def test_form_checks_and_result_identical(replay, index):
    step, out, _ = replay[index]
    assert out["docId"] == step["docId"]
    for key in ("form", "checks", "result"):
        diff = first_difference(drop_none(step[key]), drop_none(out[key]), f"$.{key}")
        assert diff is None, f"{step['name']}: {diff}"
    if step["notice"] is not None:
        assert drop_none(out["notice"]) == drop_none(step["notice"]), step["name"]


@pytest.mark.parametrize("index", range(len(STEPS)), ids=NAMES)
def test_state_changes_identical(replay, index):
    step, _, actual = replay[index]
    for key in actual:
        expected = drop_none(step[key])
        if key in ("newAudit", "newFeed", "threads"):
            expected = without_ids(expected)
        if key == "newNotifications":
            expected = without_ids(thread_links(expected, step["threads"]))
        if key == "documents":
            expected = strip_new_keys(expected)
        diff = first_difference(expected, drop_none(actual[key]), f"$.{key}")
        assert diff is None, f"{step['name']}: {diff}"


def test_final_state_identical(replay):
    actual = replay[-1][2]
    expected = fixture()["final"]
    for key in expected:
        exp, act = drop_none(expected[key]), drop_none(actual[key])
        if key == "notifications":
            exp, act = thread_links(exp, expected["threads"]), thread_links(act, actual["threads"])
        if key in ("audit", "feed", "notifications", "threads"):
            exp, act = without_ids(exp), without_ids(act)
        if key == "documents":
            exp, act = strip_new_keys(exp), strip_new_keys(act)
        diff = first_difference(exp, act, f"$.{key}")
        assert diff is None, diff


def test_scenarios_reach_the_expected_outcomes(replay):
    """Guard against a vacuous fixture: the scenarios end where the brief says."""
    final = replay[-1][2]
    by_ref = {i["vendorRef"]: i for i in final["invoices"].values()}
    s3 = next(out for step, out, _ in replay if step["name"] == "S3 invoice price variance")
    assert s3["notice"]["title"].endswith("Price variance")
    assert by_ref["SSG-61001"]["approval"] == "auto"
    assert by_ref["MC-51003"]["exceptionType"] == "Qty mismatch"  # the second delivery (GRN-8599) re-checked it
    assert by_ref["AE-61004"]["exceptionType"] == "Qty mismatch"
    assert by_ref["PF-91007"]["exceptionType"] == "Missing PO"
    assert by_ref["KIT-71010"]["extractionConfidence"] == 100
    assert final["grns"]["PO-8103"]["no"] == "GRN-8503 + GRN-8599"
    assert "granite-tool-co" in final["vendors"]
