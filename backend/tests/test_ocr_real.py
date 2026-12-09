"""Real OCR on a degraded scan. Runs only where RapidOCR is installed (Python 3.9-3.13); skipped otherwise."""
import io
import random

import pymupdf
import pytest
from PIL import Image, ImageFilter

pytest.importorskip("rapidocr_onnxruntime", reason="RapidOCR needs a Python version ONNX Runtime supports (use the .venv312 environment)")

from app import ocr  # noqa: E402
from app.extraction import fuzzy_supplier, parse_fields, read_document  # noqa: E402
from .test_documents import post  # noqa: E402

SUPPLIERS = ["Brightline Packaging", "Meridian Chemicals BV", "Kestrel IT Services"]


def scanned_invoice(fmt="JPEG") -> bytes:
    """An invoice page rendered to pixels, then rotated, blurred and speckled like a bad scan."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 90), "\n".join(["Tax Invoice", "Brightline Packaging", "Invoice No: SCAN-4471", "Invoice Date: 2026-03-05", "PO-7741", "Description   Qty   Unit   Amount",
                                          "Corrugated shipping boxes 18x12x10   2000   1.20   2400.00", "Total Due: $2,400.00"]), fontsize=14, lineheight=1.8)
    img = Image.open(io.BytesIO(page.get_pixmap(dpi=200).tobytes("png"))).convert("L")
    random.seed(1)
    img = img.rotate(1.5, expand=True, fillcolor=255).filter(ImageFilter.GaussianBlur(0.8))
    px = img.load()
    for _ in range(img.width * img.height // 60):
        px[random.randrange(img.width), random.randrange(img.height)] = random.choice((0, 255))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, fmt, quality=70)
    return buf.getvalue()


def test_a_real_scan_is_read_and_always_flagged_for_review():
    e = read_document(scanned_invoice(), "jpg", SUPPLIERS, None, ocr.RapidOcrEngine())  # the real engine, whatever OCR_ENGINE says
    f = e["fields"]
    assert e["ok"] and f["number"] == "SCAN-4471" and f["date"] == "2026-03-05" and f["poNo"] == "PO-7741" and f["total"] == 2400.0 and f["currency"] == "USD"
    assert e["pages"][0]["method"] == "ocr_rapidocr" and e["pages"][0]["ocrScore"] > 0.8
    assert e["needsReview"] is True and all(c < 85 for c in e["fieldConfidence"].values())  # OCR output is never trusted blindly
    assert f.get("supplier") == "Brightline Packaging"  # "Brightine" in the OCR text is recovered by the fuzzy match


def test_a_scanned_pdf_and_an_uploaded_image_take_the_same_path(client, clerk):
    ocr.set_ocr_engine(ocr.RapidOcrEngine())  # the real engine, not the fake the other tests use
    e = post(client, clerk, "scan.jpg", scanned_invoice()).json()["extraction"]
    assert e["fields"]["number"] == "SCAN-4471" and e["needsReview"] is True
    sd = pymupdf.open()
    sd.new_page().insert_image(sd[0].rect if sd.page_count else pymupdf.Rect(0, 0, 595, 842), stream=scanned_invoice())
    e = post(client, clerk, "scan.pdf", sd.tobytes()).json()["extraction"]
    assert e["pages"][0]["method"] == "ocr_rapidocr" and e["fields"]["total"] == 2400.0


def test_fuzzy_supplier_matching_never_guesses():
    assert fuzzy_supplier("Brightine Packaging\nInvoice", SUPPLIERS) == "Brightline Packaging"
    assert fuzzy_supplier("Totally Different Co\nInvoice", SUPPLIERS) is None
    assert fuzzy_supplier("Meridian Chemical BV", ["Meridian Chemicals BV", "Meridian Chemicals B.V."]) is None  # two equally close: ambiguous, so no guess
    assert "supplier" not in parse_fields("Brightine Packaging", SUPPLIERS)["fields"]  # text-layer parsing stays exact
    assert parse_fields("Brightine Packaging", SUPPLIERS, fuzzy=True)["conf"]["supplier"] == 80
