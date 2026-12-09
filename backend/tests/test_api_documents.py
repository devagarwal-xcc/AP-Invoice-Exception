"""Documents (phase 6): upload, reading fallbacks, OCR plumbing, verification checks, review, confirm, discard, files.

- The upload scenarios S1–S10 run through the API (real multipart uploads of the sample files) end in exactly the
  state the frontend store reached (tests/fixtures/documents_parity.json).
- The reader's fallbacks: built-in text reader → pypdf → OCR → manual entry. OCR is tested with stand-in engines
  (PaddleOCR is not installed for this Python); the real engine is tested when it is available.
"""

import io
import json
import sys
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy.orm import Session

from app.api.v1.endpoints.documents import get_ocr
from app.core.config import get_settings
from app.db.state_io import load_state
from app.documents import ocr as ocr_mod
from app.documents import reader as reader_mod
from app.documents.fields import parse_fields
from app.documents.ocr import OcrError, OcrLine, PaddleWorker, lines_from_ocr, render_pdf_pages
from app.documents.reader import read_document
from app.documents.verify import verify
from tests.conftest import NOW
from tests.parity_utils import drop_none, first_difference, load_fixture, without_ids
from tests.test_actions_parity import thread_links
from tests.test_documents_parity import NEW_KEYS

BASE = "/api/v1"


@pytest.fixture(autouse=True)
def upload_dir(tmp_path, monkeypatch):
    """Uploads go to a temporary folder."""
    folder = tmp_path / "uploads"
    monkeypatch.setattr(get_settings(), "upload_dir", folder)
    return folder


def sample(name: str) -> bytes:
    return (get_settings().samples_dir / name).read_bytes()


def state(api):
    with Session(api.engine) as session:
        return load_state(session)


def upload(api, data: bytes, name: str, role: str = "clerk", **kwargs):
    mime = "application/pdf" if name.endswith(".pdf") else "image/png"
    return api.as_(role).post(f"{BASE}/documents", files={"file": (name, data, mime)}, **kwargs)


def png(width: int = 40, height: int = 20) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buf, "PNG")
    return buf.getvalue()


# ---- the frontend scenarios through the API  ------------------------------------------------------------------------


def adjusted(form: dict, adjust: dict | None) -> dict:
    form = json.loads(json.dumps(form))
    for k, v in (adjust or {}).items():
        if k == "newVendor":
            form["newVendor"].update(v)
        else:
            form[k] = v
    return form


def comparable_documents(documents: list[dict]) -> list[dict]:
    """File ids differ (sample:<name> in the store, F-<random> on the server); images carry the server's message."""
    out = []
    for d in documents:
        e = {k: v for k, v in d["extraction"].items() if k not in NEW_KEYS}
        if d["mime"].startswith("image/"):
            e.pop("message", None)
        d = {**d, "extraction": e}
        d.pop("fileId")
        if d["fileName"] == "x.png":
            d.pop("size")
        out.append(d)
    return out


def test_upload_scenarios_through_the_api(wapi, clock):
    fx = load_fixture("documents_parity.json")
    last = ""
    for step in fx["steps"]:
        clock.now = step["at"]
        kind = step["kind"]
        if kind in ("upload", "blank"):
            data, name = (sample(step["file"]), step["file"]) if kind == "upload" else (png(), "x.png")
            r = upload(wapi, data, name)
            assert r.status_code == 201, (step["name"], r.text)
            review = r.json()
        elif kind == "confirmExisting":
            review = wapi.as_("clerk").get(f"{BASE}/documents/{step['docId']}/review").json()
        else:
            review = wapi.as_("clerk").get(f"{BASE}/documents/{last}/review").json()
        doc_id = review["document"]["id"]
        assert doc_id == step["docId"], step["name"]
        last = doc_id
        if kind == "discardLast":
            r = wapi.as_("clerk").post(f"{BASE}/documents/{doc_id}/discard", json={"reason": step["reason"]})
            assert r.status_code == 200
            continue
        form = adjusted(review["form"], step.get("adjust"))
        assert drop_none(form) == drop_none(step["form"]), step["name"]
        checks = wapi.as_("clerk").post(f"{BASE}/documents/{doc_id}/checks", json=form).json()
        assert checks == step["checks"], step["name"]
        if kind == "checkLast":
            continue
        r = wapi.as_("clerk").post(f"{BASE}/documents/{doc_id}/confirmation", json=form)
        if step["result"]["ok"]:
            assert r.status_code == 200, (step["name"], r.text)
            assert drop_none(r.json()["notice"]) == drop_none(step["notice"]), step["name"]
            assert r.json()["rechecked"] == step["result"]["rechecked"]
        else:
            assert r.status_code in (409, 422), step["name"]
            assert r.json()["error"]["message"] == step["result"]["error"]

    actual = state(wapi).to_json()
    expected = fx["final"]
    for key in expected:
        exp, act = drop_none(expected[key]), drop_none(actual[key])
        if key == "notifications":
            exp, act = thread_links(exp, expected["threads"]), thread_links(act, actual["threads"])
        if key in ("audit", "feed", "notifications", "threads"):
            exp, act = without_ids(exp), without_ids(act)
        if key == "documents":
            exp, act = comparable_documents(exp), comparable_documents(act)
        diff = first_difference(exp, act, f"$.{key}")
        assert diff is None, diff


# ---- upload --------------------------------------------------------------------------------------------------------


def test_upload_reads_and_records_the_document(wapi, upload_dir):
    data = sample("s1-summit-po-8101.pdf")
    r = upload(wapi, data, "C:\\fakepath\\s1-summit-po-8101.pdf")
    assert r.status_code == 201
    body = r.json()
    doc = body["document"]
    assert doc["id"] == "DOC-0003" and doc["status"] == "needs_review" and doc["type"] == "po"
    assert doc["fileName"] == "s1-summit-po-8101.pdf"  # folders stripped
    assert doc["extraction"]["method"] == "pdf-text"
    assert body["form"]["number"] == "PO-8101"
    assert any(c["tone"] == "ok" for c in body["checks"]) or body["checks"] == []
    stored = list(upload_dir.iterdir())
    assert len(stored) == 1 and stored[0].read_bytes() == data
    f = wapi.as_("clerk").get(f"{BASE}/documents/DOC-0003/file")
    assert f.status_code == 200 and f.content == data
    assert f.headers["content-type"] == "application/pdf"
    assert f.headers["x-content-type-options"] == "nosniff"
    audit = [a for a in state(wapi).audit if a.invoice_id == "DOC-0003"]
    assert [a.action for a in audit] == ["Document uploaded"]


@pytest.mark.parametrize(
    ("data", "name", "status"),
    [
        (b"", "empty.pdf", 400),
        (b"hello, not a document", "notes.txt", 415),
        (b"MZ\x90\x00 executable", "invoice.pdf", 415),  # the name says PDF, the bytes do not
    ],
)
def test_upload_rejects_bad_files(wapi, upload_dir, data, name, status):
    r = upload(wapi, data, name)
    assert r.status_code == status
    assert not upload_dir.exists() or not list(upload_dir.iterdir())
    assert len(state(wapi).documents) == 2


def test_upload_size_limit(wapi, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_mb", 0)
    assert upload(wapi, sample("s1-summit-po-8101.pdf"), "a.pdf").status_code == 413


def test_upload_needs_a_file_and_staff(wapi):
    assert wapi.as_("clerk").post(f"{BASE}/documents").status_code == 422
    assert upload(wapi, sample("s1-summit-po-8101.pdf"), "a.pdf", role="requester").status_code == 403


def test_upload_type_can_be_given(wapi):
    r = wapi.as_("clerk").post(
        f"{BASE}/documents",
        files={"file": ("scan.png", png(), "image/png")},
        data={"type": "grn"},
    )
    assert r.status_code == 201
    assert r.json()["document"]["type"] == "grn"
    assert r.json()["form"]["type"] == "grn"


def test_upload_is_idempotent(wapi, upload_dir):
    h = {"Idempotency-Key": "up-1"}
    a = upload(wapi, sample("s1-summit-po-8101.pdf"), "a.pdf", headers=h)
    b = upload(wapi, sample("s1-summit-po-8101.pdf"), "a.pdf", headers=h)
    assert a.json() == b.json() and b.headers.get("Idempotent-Replayed") == "true"
    assert len(list(upload_dir.iterdir())) == 1
    assert len(state(wapi).documents) == 3
    other = upload(wapi, sample("s1-summit-grn-8501.pdf"), "a.pdf", headers=h)
    assert other.status_code == 422


# ---- review, checks, confirm, discard -------------------------------------------------------------------------------


def test_review_and_type_switch(wapi):
    r = wapi.as_("clerk").get(f"{BASE}/documents/DOC-0002/review")
    assert r.status_code == 200
    assert r.json()["form"]["number"] == "PF-91007"
    assert any("No PO number" in c["text"] for c in r.json()["checks"])
    as_po = wapi.as_("clerk").get(f"{BASE}/documents/DOC-0002/review", params={"type": "po"}).json()
    assert as_po["form"]["type"] == "po" and as_po["form"]["source"] == "Procurement"
    assert wapi.as_("clerk").get(f"{BASE}/documents/DOC-9999/review").status_code == 404


def test_checks_change_nothing(wapi):
    before = state(wapi).to_json()
    form = wapi.as_("clerk").get(f"{BASE}/documents/DOC-0002/review").json()["form"]
    form["number"] = ""
    checks = wapi.as_("clerk").post(f"{BASE}/documents/DOC-0002/checks", json=form).json()
    assert {"tone": "error", "text": "Enter the supplier invoice number."} in checks
    assert state(wapi).to_json() == before


def test_confirm_guards(wapi):
    form = wapi.as_("clerk").get(f"{BASE}/documents/DOC-0002/review").json()["form"]
    bad = {**form, "number": ""}
    r = wapi.as_("clerk").post(f"{BASE}/documents/DOC-0002/confirmation", json=bad)
    assert r.status_code == 422 and r.json()["error"]["message"] == "Enter the supplier invoice number."
    assert wapi.as_("requester").post(f"{BASE}/documents/DOC-0002/confirmation", json=form).status_code == 403
    assert wapi.as_("clerk").post(f"{BASE}/documents/DOC-9999/confirmation", json=form).status_code == 404
    ok = wapi.as_("clerk").post(f"{BASE}/documents/DOC-0002/confirmation", json=form)
    assert ok.status_code == 200
    inv = ok.json()["invoice"]["invoice"]
    assert inv["exceptionType"] == "Missing PO" and ok.json()["document"]["status"] == "linked"
    again = wapi.as_("clerk").post(f"{BASE}/documents/DOC-0002/confirmation", json=form)
    assert again.status_code == 409


def test_discard(wapi):
    r = wapi.as_("clerk").post(f"{BASE}/documents/DOC-0002/discard", json={"reason": "Not ours"})
    assert r.status_code == 200
    assert r.json()["document"]["status"] == "discarded" and r.json()["document"]["note"] == "Not ours"
    assert wapi.as_("clerk").post(f"{BASE}/documents/DOC-0002/discard").status_code == 409
    assert wapi.as_("clerk").post(f"{BASE}/documents/DOC-0001/discard").status_code == 409  # waiting, not in review
    assert wapi.as_("requester").post(f"{BASE}/documents/DOC-0002/discard").status_code == 403


def test_reset_deletes_uploads(wapi, upload_dir):
    upload(wapi, sample("s1-summit-po-8101.pdf"), "a.pdf")
    assert list(upload_dir.iterdir())
    assert wapi.as_("clerk").post(f"{BASE}/demo/reset").status_code == 200
    assert not upload_dir.exists()
    assert len(state(wapi).documents) == 2


# ---- files and samples ----------------------------------------------------------------------------------------------


def test_seeded_document_file_is_the_sample(wapi):
    r = wapi.as_("clerk").get(f"{BASE}/documents/DOC-0001/file")
    assert r.status_code == 200
    assert r.content == sample(state(wapi).documents[-1].file_id.removeprefix("sample:")) or r.content[:5] == b"%PDF-"


def test_samples(wapi):
    sets = wapi.as_("clerk").get(f"{BASE}/samples").json()
    assert [s["id"] for s in sets] == [f"S{i}" for i in range(1, 11)]
    assert sum(len(s["files"]) for s in sets) == 26
    r = wapi.as_("clerk").get(f"{BASE}/samples/s1-summit-po-8101.pdf")
    assert r.status_code == 200 and r.content == sample("s1-summit-po-8101.pdf")
    assert wapi.as_("requester").get(f"{BASE}/samples").status_code == 403


def test_every_sample_in_the_manifest_can_be_downloaded(wapi):
    sets = wapi.as_("clerk").get(f"{BASE}/samples").json()
    names = [f["file"] for s in sets for f in s["files"]]
    assert any(n != n.lower() for n in names)  # invoice numbers are upper case (HIS-71002)
    for name in names:
        r = wapi.as_("clerk").get(f"{BASE}/samples/{name}")
        assert r.status_code == 200 and r.content == sample(name), name


@pytest.mark.parametrize("name", ["..%2F..%2Fdata%2Fap.db", "../app/main.py", "nope.pdf", "S1-SUMMIT-PO-8101.PDF"])
def test_sample_paths_cannot_escape(wapi, name):
    assert wapi.as_("clerk").get(f"{BASE}/samples/{name}").status_code == 404


def test_file_ids_are_strict():
    from app.services.files import resolve

    for bad in ["../ap.db", "F-../../x.pdf", "sample:../../backend/data/ap.db", "F-1234.pdf", "sample:x.exe"]:
        assert resolve(bad) is None


def test_file_ids_cannot_reach_a_real_file_outside_the_folders(upload_dir):
    from app.services import files

    upload_dir.mkdir(parents=True)
    outside = upload_dir.parent / "secret.pdf"
    outside.write_bytes(b"%PDF-1.4 not yours")
    assert files.resolve("F-/../../secret.pdf") is None
    assert files._SAMPLE_ID.fullmatch("sample:../secret.pdf") is None  # the manifest check is the second guard


def test_engine_refuses_requesters_on_documents():
    from app.engine import documents as docs
    from app.engine.actions import ActionError
    from app.seed.build import build_initial_state

    s = build_initial_state(NOW)
    doc_id = s.documents[-1].id  # DOC-0002, needs review
    form = docs.initial_form(s, s.documents[-1], NOW)
    for call in (
        lambda: docs.confirm_document(s, doc_id, form, "requester", NOW),
        lambda: docs.discard_document(s, doc_id, "requester", NOW),
    ):
        with pytest.raises(ActionError) as err:
            call()
        assert err.value.status == 403


def test_a_new_document_does_not_release_a_human_hold():
    from app.engine.agent import AGENT
    from app.engine.documents import recheck_invoices_for_po
    from app.seed.build import build_initial_state

    s = build_initial_state(NOW)
    held, free = s.invoices["INV-2209"], s.invoices["INV-2207"]
    held.status, held.held_by, held.hold_reason = "On hold", "Priya Sharma", "Waiting for the warehouse"
    assert recheck_invoices_for_po(s, held.po_no, "GRN-9999", AGENT, NOW) == []
    assert (held.status, held.held_by) == ("On hold", "Priya Sharma")
    assert recheck_invoices_for_po(s, free.po_no, "GRN-9998", AGENT, NOW) == ["INV-2207"]  # the control case


def test_reader_info(wapi):
    info = wapi.as_("clerk").get(f"{BASE}/documents/reader").json()
    assert info["readers"][-1] == "manual entry"
    assert info["accepted"] == ["application/pdf", "image/png", "image/jpeg"]


# ---- reading fallbacks -----------------------------------------------------------------------------------------------


def test_pypdf_fallback_when_the_builtin_reader_finds_nothing(monkeypatch):
    monkeypatch.setattr(reader_mod, "pdf_text", lambda data: "")
    e = read_document(sample("s1-summit-po-8101.pdf"), NOW)
    assert e.method == "pdf-text-pypdf"
    assert e.ok and e.detected_type == "po" and e.fields.number == "PO-8101"
    assert len(e.lines) == 3


def test_scanned_pdf_without_ocr_asks_for_manual_entry(monkeypatch):
    monkeypatch.setattr(reader_mod, "pdf_text", lambda data: "")
    monkeypatch.setattr(reader_mod, "pypdf_text", lambda data: "")
    e = read_document(sample("s1-summit-po-8101.pdf"), NOW)
    assert not e.ok and e.method == "none"
    assert "no OCR engine is set up" in e.message


def test_unknown_bytes_are_not_read():
    assert read_document(b"GIF89a....", NOW).message == "This is not a PDF, PNG or JPEG file."


# ---- OCR (stand-in engines) ------------------------------------------------------------------------------------------

SCAN_TEXT = [
    ("INVOICE", 0.99),
    ("Supplier: Kestrel IT Services", 0.98),
    ("Invoice No: KIT-71010", 0.97),
    ("Invoice Date: 2026-12-05", 0.96),
    ("PO Number: PO-8110", 0.62),  # the engine was unsure here
    ("Currency: GBP", 0.99),
    ("Payment Terms: Net 30", 0.99),
    ("Tax Rate: 20%", 0.99),
    ("Description  Qty  Unit Price  Amount", 0.98),
    ("Firewall configuration (fixed fee)  1  1,450.00  1,450.00", 0.95),
    ("Network switch 24-port  2  310.00  620.00", 0.93),
    ("Subtotal: 2,070.00", 0.99),
    ("Tax (20%): 414.00", 0.99),
    ("Total: 2,484.00", 0.98),
]


def boxes(text_lines: list[tuple[str, float]]) -> list[OcrLine]:
    """Boxes as an OCR engine returns them: one per cell, 10 px per character, rows 30 px apart (shuffled)."""
    out = []
    for row, (line, score) in enumerate(text_lines):
        x = 50.0
        for cell in line.split("  "):
            out.append(OcrLine(cell, score, (x, 40.0 + row * 30, x + 10 * len(cell), 58.0 + row * 30)))
            x += 10 * len(cell) + 60
    return list(reversed(out))


class FakeOcr:
    name = "stand-in OCR"

    def __init__(self, lines=SCAN_TEXT, fail: str | None = None):
        self.lines, self.fail, self.calls = lines, fail, []

    def read(self, images: list[Path]) -> list[list[OcrLine]]:
        self.calls.append([p.suffix for p in images])
        if self.fail:
            raise OcrError(self.fail)
        return [boxes(self.lines)]


def test_layout_rebuilds_rows_and_cells():
    text, scores = lines_from_ocr([boxes(SCAN_TEXT)])
    assert text.split("\n") == [t for t, _ in SCAN_TEXT]
    assert scores == [s for _, s in SCAN_TEXT]


def test_ocr_reads_a_scan_with_per_field_confidence():
    engine = FakeOcr()
    e = read_document(sample("s10-kestrel-invoice-KIT-71010-scan.png"), NOW, engine)
    assert engine.calls == [[".png"]]
    assert e.ok and e.method == "ocr"
    assert e.message == "Read 10 fields and 2 line items from the scan (OCR)."
    assert (e.fields.number, e.fields.po_no, e.fields.total) == ("KIT-71010", "PO-8110", 2484)
    assert e.field_confidence["poNo"] == 62  # capped by the engine's score on that line
    assert e.field_confidence["number"] == 97
    assert e.field_confidence["lines"] == 93
    assert [c.tone for c in e.checks] == ["ok"]


def test_ocr_of_a_scanned_pdf_renders_its_pages(monkeypatch):
    monkeypatch.setattr(reader_mod, "pdf_text", lambda data: "")
    monkeypatch.setattr(reader_mod, "pypdf_text", lambda data: "")
    engine = FakeOcr()
    e = read_document(sample("s1-summit-po-8101.pdf"), NOW, engine)
    assert engine.calls == [[".png"]] and e.method == "ocr"


def test_ocr_failure_falls_back_to_manual_entry():
    e = read_document(png(), NOW, FakeOcr(fail="model files missing"))
    assert not e.ok and e.message == "OCR could not read this file (model files missing). Enter the fields by hand."


def test_ocr_finding_nothing_falls_back_to_manual_entry():
    e = read_document(png(), NOW, FakeOcr(lines=[("x", 0.4)]))
    assert not e.ok and e.method == "ocr" and "no readable text" in e.message


def test_broken_image_is_refused_by_ocr():
    e = read_document(b"\x89PNG\r\n\x1a\n" + b"garbage" * 10, NOW, FakeOcr())
    assert not e.ok and "could not be opened" in e.message


def test_upload_uses_the_configured_ocr(wapi):
    wapi.app.dependency_overrides[get_ocr] = lambda: FakeOcr()
    try:
        r = upload(wapi, sample("s10-kestrel-invoice-KIT-71010-scan.png"), "scan.png")
        assert r.status_code == 201
        body = r.json()
        assert body["document"]["extraction"]["method"] == "ocr"
        assert body["form"]["vendorId"] == "kestrel" and body["form"]["number"] == "KIT-71010"
        info = wapi.as_("clerk").get(f"{BASE}/documents/reader").json()
        assert info["ocr"] is True and info["ocrEngine"] == "stand-in OCR"
    finally:
        wapi.app.dependency_overrides.pop(get_ocr)


def test_render_pdf_pages(tmp_path):
    pages = render_pdf_pages(sample("s1-summit-po-8101.pdf"), tmp_path)
    assert len(pages) == 1
    with Image.open(pages[0]) as im:
        assert im.width > 1500  # about 216 dpi


WORKER_OK = """import json, sys
print("model loaded")  # engines log to stdout; only the last line is the answer
print(json.dumps([[{"text": "INVOICE", "score": 0.9, "box": [0, 0, 70, 20]}] for _ in sys.argv[3:]]))
"""


def test_worker_engine_runs_another_python(tmp_path):
    script = tmp_path / "worker.py"
    script.write_text(WORKER_OK)
    pages = PaddleWorker(sys.executable, worker=script).read([tmp_path / "a.png", tmp_path / "b.png"])
    assert [[ln.text for ln in p] for p in pages] == [["INVOICE"], ["INVOICE"]]
    assert pages[0][0].box == (0, 0, 70, 20)


def test_worker_engine_failures(tmp_path):
    crash = tmp_path / "crash.py"
    crash.write_text("raise SystemExit('paddle not installed')")
    with pytest.raises(OcrError, match="paddle not installed"):
        PaddleWorker(sys.executable, worker=crash).read([tmp_path / "a.png"])
    with pytest.raises(OcrError, match="could not run"):
        PaddleWorker(str(tmp_path / "no-python.exe")).read([tmp_path / "a.png"])
    junk = tmp_path / "junk.py"
    junk.write_text("print('not json')")
    with pytest.raises(OcrError, match="unexpected"):
        PaddleWorker(sys.executable, worker=junk).read([tmp_path / "a.png"])


def test_engine_selection(monkeypatch):
    assert ocr_mod.make_engine("off", "C:/x/python.exe") is None
    assert isinstance(ocr_mod.make_engine("auto", "C:/x/python.exe"), PaddleWorker)
    monkeypatch.setattr(ocr_mod, "paddle_importable", lambda: False)
    assert ocr_mod.make_engine("auto", None) is None


@pytest.mark.skipif(not ocr_mod.paddle_importable(), reason="PaddleOCR is not installed for this Python")
def test_real_paddleocr_reads_the_sample_scan():  # pragma: no cover - needs the OCR install
    e = read_document(sample("s10-kestrel-invoice-KIT-71010-scan.png"), NOW, ocr_mod.make_engine("auto", None))
    assert e.method == "ocr" and e.fields.number == "KIT-71010"


# ---- verification checks ---------------------------------------------------------------------------------------------


def parse_and_verify(lines: list[str], now: float = NOW):
    text = "\n".join(lines)
    p = parse_fields(text)
    return p, verify(p, text, now)


INVOICE = [
    "INVOICE",
    "Supplier: Kestrel IT Services",
    "Invoice No: KIT-1",
    "Invoice Date: 2026-12-05",
    "Currency: GBP",
    "Tax Rate: 20%",
    "Description  Qty  Unit Price  Amount",
    "Network switch 24-port  2  310.00  620.00",
    "Subtotal: 620.00",
    "Tax (20%): 124.00",
    "Total: 744.00",
]


def test_verify_passes_a_consistent_invoice():
    p, checks = parse_and_verify(INVOICE)
    assert [(c.tone, c.text) for c in checks] == [("ok", "The amounts add up (line items, subtotal, tax and total).")]
    assert p.confidence == 97 or p.confidence >= 95


def test_verify_catches_a_misread_total():
    p, checks = parse_and_verify([*INVOICE[:-1], "Total: 749.00"])
    assert any(c.field == "total" and "is not the total" in c.text for c in checks)
    assert p.field_confidence["total"] == 60
    assert p.confidence < 97


def test_verify_catches_a_wrong_tax_amount():
    p, checks = parse_and_verify([*INVOICE[:-2], "Tax (20%): 120.00", "Total: 740.00"])
    assert any(c.field == "taxRate" for c in checks)
    assert p.field_confidence["tax"] == 60


def test_verify_catches_a_misread_line():
    lines = list(INVOICE)
    lines[7] = "Network switch 24-port  7  310.00  620.00"  # 2 read as 7
    p, checks = parse_and_verify(lines)
    assert any(c.field == "lines" for c in checks)
    assert p.field_confidence["lines"] <= 72


@pytest.mark.parametrize(
    ("date", "word"), [("2027-03-01", "future"), ("2024-01-10", "year ago"), ("2026-02-30", "exist")]
)
def test_verify_catches_impossible_dates(date, word):
    lines = list(INVOICE)
    lines[3] = f"Invoice Date: {date}"
    p, checks = parse_and_verify(lines)
    assert any(c.field == "date" and word in c.text for c in checks)
    assert p.field_confidence["date"] == 60


def test_verify_catches_a_currency_contradiction():
    lines = [ln.replace(": 620.00", ": $620.00").replace(": 744.00", ": $744.00") for ln in INVOICE]
    p, checks = parse_and_verify(lines)
    assert any(c.field == "currency" and "USD" in c.text for c in checks)


def test_verify_lists_missing_fields():
    _, checks = parse_and_verify(["INVOICE", "Invoice No: X-1"])
    missing = {c.field for c in checks if c.text.startswith("Could not read")}
    assert missing >= {"supplier", "date", "lines", "total"}
