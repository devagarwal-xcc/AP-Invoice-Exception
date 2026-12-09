"""Untrusted files are opened in a separate worker process: a timeout, a crash or a corrupt file cannot take the API down."""
import time

import pytest

from app import extraction_worker as worker
from app.config import settings

from .test_documents import INVOICE, post, scan_pdf, text_pdf


@pytest.fixture()
def isolated(monkeypatch):
    monkeypatch.setattr(settings, "extraction_isolation", "process")
    worker.shutdown()
    yield
    worker.shutdown()


def test_a_text_pdf_is_read_in_a_worker_process(client, clerk, isolated):
    r = post(client, clerk, "inv.pdf", text_pdf(INVOICE))
    e = r.json()["extraction"]
    assert r.status_code == 201 and e["ok"] and e["fields"]["number"] == "INV-2999" and e["pages"] == [{"page": 1, "method": "text_layer", "ocrScore": None}]
    assert worker._pool is not None and all(p.pid for p in worker._pool._processes.values())  # a real child process did the work


def test_a_corrupt_file_is_an_ordinary_manual_entry_not_a_crash(client, clerk, isolated):
    r = post(client, clerk, "broken.pdf", b"%PDF-1.4 this is not really a pdf")
    assert r.status_code == 201 and r.json()["extraction"]["ok"] is False
    assert post(client, clerk, "inv.pdf", text_pdf(INVOICE)).json()["extraction"]["ok"] is True  # the worker is still healthy


def test_a_worker_that_takes_too_long_is_killed_and_replaced(client, clerk, isolated, monkeypatch):
    monkeypatch.setattr(settings, "extraction_timeout_seconds", 0.01)
    r = post(client, clerk, "inv.pdf", text_pdf(INVOICE))
    e = r.json()["extraction"]
    assert r.status_code == 201 and e["ok"] is False and "could not be read safely" in e["message"] and "longer than" in e["message"]  # the file is stored; a person types it in
    assert worker._pool is None  # the stuck worker was discarded
    monkeypatch.setattr(settings, "extraction_timeout_seconds", 90)
    assert post(client, clerk, "inv2.pdf", text_pdf(INVOICE + ["x"])).json()["extraction"]["ok"] is True  # a fresh worker serves the next upload


def test_a_worker_that_dies_is_replaced_and_the_request_still_succeeds(client, clerk, isolated):
    assert post(client, clerk, "a.pdf", text_pdf(INVOICE)).json()["extraction"]["ok"] is True
    for p in list(worker._pool._processes.values()):
        p.kill()  # simulate a parser crash / out-of-memory kill
    time.sleep(0.5)
    r = post(client, clerk, "b.pdf", text_pdf(INVOICE + ["again"]))
    assert r.status_code == 201 and r.json()["extraction"]["ok"] is True  # one fresh attempt on a new worker


def test_the_real_ocr_engine_runs_inside_the_worker(client, clerk, isolated, monkeypatch):
    pytest.importorskip("rapidocr_onnxruntime", reason="needs RapidOCR (Python 3.12 environment)")
    monkeypatch.setenv("OCR_ENGINE", "rapidocr")  # the worker builds its own engine from its environment
    from .test_ocr_real import scanned_invoice

    e = post(client, clerk, "scan.jpg", scanned_invoice()).json()["extraction"]
    assert e["fields"]["number"] == "SCAN-4471" and e["pages"][0]["method"] == "ocr_rapidocr" and e["needsReview"] is True


def test_production_defaults_to_isolation_and_development_does_not(monkeypatch):
    from app.extraction import _isolated

    monkeypatch.setattr(settings, "extraction_isolation", None)
    monkeypatch.setattr(settings, "app_env", "production")
    assert _isolated() is True
    monkeypatch.setattr(settings, "app_env", "development")
    assert _isolated() is False
    monkeypatch.setattr(settings, "extraction_isolation", "process")
    assert _isolated() is True
