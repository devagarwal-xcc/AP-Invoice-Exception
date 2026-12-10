"""Accuracy floor on a deterministic synthetic corpus (4 layouts x clean / light scan / phone photo x 2 documents = 24).
Needs RapidOCR (Python 3.12 environment). The floors sit below what was measured so the test catches real regressions
(a parser change, a worse OCR step) without failing on small library differences. Measured when written:
clean 96% core / 100% lines, light scan 98% / 69%, photo 100% / 88%.
Run the full evaluation with:  python -m tools.ocr_eval --n 3"""
import random
import statistics

import pytest

pytest.importorskip("rapidocr_onnxruntime", reason="RapidOCR needs a Python version ONNX Runtime supports (use the .venv312 environment)")

from app.extraction import read_document  # noqa: E402
from app.ocr import RapidOcrEngine  # noqa: E402
from tools.ocr_eval import LAYOUTS, VENDOR_CCY, VENDORS, make_truth, render, score  # noqa: E402

CORE = ("number", "date", "total", "po", "supplier", "currency")
FLOORS = {"clean": (0.88, 0.90), "scan_light": (0.88, 0.50), "photo": (0.90, 0.65)}  # (core fields, line items read)


@pytest.fixture(scope="module")
def results():
    engine, rng, rows = RapidOcrEngine(), random.Random(2026), []
    for layout in LAYOUTS:
        for cond in FLOORS:
            for i in range(2):
                t = make_truth(rng, layout)
                data, ext = render(t, cond, rng, None, i)
                s = score(read_document(data, ext, VENDORS, None, engine, None, VENDOR_CCY), t)
                rows.append({**s, "cond": cond, "layout": layout})
    return rows


@pytest.mark.parametrize("cond", list(FLOORS))
def test_accuracy_floor_per_condition(results, cond):
    g = [r for r in results if r["cond"] == cond]
    core = statistics.mean(float(r[k]) for r in g for k in CORE)
    lines = statistics.mean(float(r["lines_read"]) for r in g)
    floor_core, floor_lines = FLOORS[cond]
    assert core >= floor_core, f"{cond}: core fields {core:.0%} fell below {floor_core:.0%}"
    assert lines >= floor_lines, f"{cond}: line items {lines:.0%} fell below {floor_lines:.0%}"


def test_every_layout_reads_line_items_at_all(results):
    """A layout that suddenly reads no rows is the 'table cells never reassembled' bug coming back."""
    for layout in LAYOUTS:
        g = [r for r in results if r["layout"] == layout and r["cond"] == "clean"]
        assert statistics.mean(float(r["lines_read"]) for r in g) >= 0.5, f"{layout}: line items are not being read"
