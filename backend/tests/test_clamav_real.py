"""The scanner client against a REAL ClamAV. Skipped unless CLAMAV_TEST_HOST is set:
   docker compose --profile scan up -d clamav   then   CLAMAV_TEST_HOST=localhost pytest tests/test_clamav_real.py"""
import os

import pytest

from app import scanner
from app.scanner import ClamdScanner

from .test_documents import INVOICE, post, text_pdf
from .test_upload_safety import EICAR

HOST = os.environ.get("CLAMAV_TEST_HOST")
pytestmark = pytest.mark.skipif(not HOST, reason="set CLAMAV_TEST_HOST (e.g. localhost) to test against a real ClamAV")


def test_real_clamav_passes_clean_files_and_catches_the_eicar_test_file():
    s = ClamdScanner(HOST, 3310, timeout=60)
    assert s.scan(text_pdf(INVOICE)) is None
    assert s.scan(b"harmless " * 200_000) is None  # a 1.8 MB stream in many chunks
    threat = s.scan(EICAR.encode())  # ClamAV matches the exact 68-byte EICAR file, not text embedded in other content
    assert threat and "EICAR" in threat.upper()


def test_uploads_go_through_a_real_scanner_when_it_is_configured(client, clerk):
    # An upload must start with %PDF-, so the exact-file EICAR cannot be sent through the API; the infected path is covered
    # with a protocol-accurate fake in test_upload_safety.py. Here: the real scanner sits in the upload path and passes a clean file.
    scanner.set_scanner(ClamdScanner(HOST, 3310, timeout=60))
    try:
        assert post(client, clerk, "ok.pdf", text_pdf(INVOICE)).status_code == 201
    finally:
        scanner.set_scanner(None)
