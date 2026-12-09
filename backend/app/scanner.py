"""Malware scanning of uploads (design doc section 10) behind an adapter. Off by default; set CLAMAV_HOST to scan every
upload with ClamAV (the clamd INSTREAM protocol). If a scanner is configured but cannot be reached the upload is refused:
failing open would let anything through whenever the scanner is down."""
import socket
import struct
from typing import Protocol

from .config import settings


class ScanError(Exception):
    pass


class Scanner(Protocol):
    def scan(self, data: bytes) -> str | None:
        """Return the threat's name, or None if the content is clean. Raises ScanError if it cannot be scanned."""


class NoScanner:
    def scan(self, data: bytes) -> str | None:
        return None


class ClamdScanner:
    CHUNK = 64 * 1024

    def __init__(self, host: str, port: int = 3310, timeout: float = 30.0) -> None:
        self.host, self.port, self.timeout = host, port, timeout

    def scan(self, data: bytes) -> str | None:
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout) as s:
                s.sendall(b"zINSTREAM\0")
                for i in range(0, len(data), self.CHUNK):
                    chunk = data[i : i + self.CHUNK]
                    s.sendall(struct.pack("!I", len(chunk)) + chunk)
                s.sendall(struct.pack("!I", 0))
                reply = b""
                while not reply.endswith(b"\0") and len(reply) < 4096:
                    part = s.recv(4096)
                    if not part:
                        break
                    reply += part
        except OSError as e:
            raise ScanError(f"the malware scanner could not be reached: {e}") from e
        text = reply.rstrip(b"\0").decode("utf-8", "replace").strip()
        if text.endswith("OK"):
            return None
        if text.endswith("FOUND"):
            return text.removeprefix("stream:").removesuffix("FOUND").strip() or "malware"
        raise ScanError(f"unexpected scanner reply: {text[:100]!r}")


_scanner: Scanner | None = None


def get_scanner() -> Scanner:
    global _scanner
    if _scanner is None:
        _scanner = ClamdScanner(settings.clamav_host, settings.clamav_port) if settings.clamav_host else NoScanner()
    return _scanner


def set_scanner(s: Scanner | None) -> None:
    global _scanner
    _scanner = s
