import socket
import struct
import threading
import time

import pytest

from app import ocr, scanner
from app.ocr import LimitedOcr, OcrTimeout, OcrUnavailable
from app.scanner import ClamdScanner, NoScanner, ScanError

from .test_documents import INVOICE, post, scan_pdf, text_pdf

EICAR = "X5O!P%@AP[4" + chr(92) + "PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


class FakeClamd:
    """Speaks the clamd INSTREAM protocol on a local port; reports FOUND when the content holds the EICAR test string."""

    def __init__(self):
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(5)
        self.port = self.srv.getsockname()[1]
        self.scanned = 0
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            with conn:
                buf = b""
                while len(buf) < 10:
                    buf += conn.recv(10 - len(buf))
                assert buf == b"zINSTREAM\0"
                data = b""
                while True:
                    n = struct.unpack("!I", self._read(conn, 4))[0]
                    if n == 0:
                        break
                    data += self._read(conn, n)
                self.scanned += 1
                conn.sendall(b"stream: Eicar-Test-Signature FOUND\0" if b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE" in data else b"stream: OK\0")

    @staticmethod
    def _read(conn, n):
        out = b""
        while len(out) < n:
            out += conn.recv(n - len(out))
        return out

    def close(self):
        self.srv.close()


@pytest.fixture()
def clamd():
    fake = FakeClamd()
    scanner.set_scanner(ClamdScanner("127.0.0.1", fake.port, timeout=5))
    yield fake
    scanner.set_scanner(None)
    fake.close()


def test_the_clamd_client_speaks_the_protocol(clamd):
    s = ClamdScanner("127.0.0.1", clamd.port)
    assert s.scan(b"harmless " * 100_000) is None  # several 64 KB chunks
    assert s.scan(b"abc" + EICAR.encode()) == "Eicar-Test-Signature"
    assert clamd.scanned == 2
    assert NoScanner().scan(EICAR.encode()) is None  # the default scanner accepts everything (scanning is opt-in)


def test_an_unreachable_scanner_is_an_error_not_a_pass():
    with pytest.raises(ScanError, match="could not be reached"):
        ClamdScanner("127.0.0.1", 1, timeout=1).scan(b"x")


def test_infected_uploads_are_rejected_and_audited(client, clerk, manager, clamd):
    ok = post(client, clerk, "inv.pdf", text_pdf(INVOICE))
    assert ok.status_code == 201
    bad = post(client, clerk, "evil.pdf", text_pdf(INVOICE) + EICAR.encode())
    assert bad.status_code == 422 and bad.json()["code"] == "malware" and "Eicar-Test-Signature" in bad.json()["error"]
    assert len(client.get("/api/v1/workspace", headers=clerk).json()["data"]["documents"]) == 1  # nothing was stored for the bad one
    log = client.get("/api/v1/audit-log?action=upload_rejected", headers=manager).json()
    assert len(log) == 1 and log[0]["entityId"] == "evil.pdf" and "Eicar" in log[0]["detail"]


def test_uploads_are_refused_when_the_scanner_is_down(client, clerk):
    scanner.set_scanner(ClamdScanner("127.0.0.1", 1, timeout=1))
    try:
        r = post(client, clerk, "inv.pdf", text_pdf(INVOICE))
        assert r.status_code == 503 and r.json()["code"] == "scanner_unavailable"
        assert client.get("/api/v1/workspace", headers=clerk).json()["data"]["documents"] == []  # failed closed
    finally:
        scanner.set_scanner(None)


class Stub:
    def __init__(self, delay=0.0, fail_first=0):
        self.delay, self.fail_first, self.active, self.peak, self.calls = delay, fail_first, 0, 0, 0
        self.lock = threading.Lock()

    def read(self, png):
        with self.lock:
            self.calls += 1
            self.active += 1
            self.peak = max(self.peak, self.active)
            fail = self.calls <= self.fail_first
        time.sleep(self.delay)
        with self.lock:
            self.active -= 1
        if fail:
            raise RuntimeError("model crashed")
        return [("Invoice No: A-1", 0.9)]


def test_ocr_never_runs_more_pages_at_once_than_the_limit():
    stub = Stub(delay=0.05)
    lim = LimitedOcr(stub, workers=2, timeout=10, retries=0)
    threads = [threading.Thread(target=lim.read, args=(b"x",)) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert stub.calls == 8 and stub.peak == 2  # eight pages, two at a time


def test_a_slow_page_times_out_and_a_failed_call_is_retried_once():
    with pytest.raises(OcrTimeout, match="longer than"):
        LimitedOcr(Stub(delay=0.4), workers=1, timeout=0.05, retries=1).read(b"x")
    flaky = Stub(fail_first=1)
    assert LimitedOcr(flaky, workers=1, timeout=5, retries=1).read(b"x") == [("Invoice No: A-1", 0.9)] and flaky.calls == 2
    always = Stub(fail_first=99)
    with pytest.raises(OcrUnavailable, match="model crashed"):
        LimitedOcr(always, workers=1, timeout=5, retries=1).read(b"x")
    assert always.calls == 2  # bounded: first try + one retry


def test_a_page_that_times_out_leaves_the_upload_working(client, clerk):
    ocr.set_ocr_engine(LimitedOcr(Stub(delay=0.4), workers=1, timeout=0.05, retries=0))
    r = post(client, clerk, "scan.pdf", scan_pdf())
    e = r.json()["extraction"]
    assert r.status_code == 201 and e["ok"] is False and e["pages"][0]["method"] == "none"  # a person types it in; nothing crashed
