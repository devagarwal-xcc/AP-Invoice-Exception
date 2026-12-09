"""OCR behind an adapter. RapidOCR (ONNX Runtime, CPU, runs inside the backend) is the real engine;
tests plug in a fake. If the engine cannot load, scans fall back to manual entry instead of failing."""
import logging
from typing import Protocol

from .config import settings

log = logging.getLogger("ocr")


class OcrUnavailable(Exception):
    pass


class OcrEngine(Protocol):
    def read(self, image_png: bytes) -> list[tuple[str, float]]:
        """Return recognised text lines with a 0-1 score each, in reading order."""


class RapidOcrEngine:
    def __init__(self) -> None:
        try:
            from rapidocr_onnxruntime import RapidOCR  # type: ignore[import-not-found]
        except Exception as e:  # not installed, or no ONNX Runtime for this Python version
            raise OcrUnavailable(f"RapidOCR is not available: {e}") from e
        self._engine = RapidOCR()

    def read(self, image_png: bytes) -> list[tuple[str, float]]:
        result, _ = self._engine(image_png)
        return [(str(text), float(score)) for _box, text, score in (result or [])]


class OcrTimeout(Exception):
    pass


class LimitedOcr:
    """Capacity limits around any engine (design doc 9.5): a worker pool caps how many pages are read at once (extra pages
    wait their turn), each page has a timeout, and a failed call is retried a bounded number of times."""

    def __init__(self, engine: OcrEngine, workers: int, timeout: float, retries: int) -> None:
        from concurrent.futures import ThreadPoolExecutor

        self._engine, self._timeout, self._retries = engine, timeout, retries
        self._pool = ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="ocr")

    def read(self, image_png: bytes) -> list[tuple[str, float]]:
        from concurrent.futures import TimeoutError as FutureTimeout

        last: Exception | None = None
        for _ in range(1 + max(0, self._retries)):
            future = self._pool.submit(self._engine.read, image_png)
            try:
                return future.result(timeout=self._timeout)
            except FutureTimeout:
                future.cancel()
                raise OcrTimeout(f"OCR took longer than {self._timeout:g}s") from None  # a slow page is not retried: it would only be slow again
            except Exception as e:
                last = e
        raise OcrUnavailable(f"OCR failed: {last}") from last


_engine: OcrEngine | None = None
_tried = False


def get_ocr_engine() -> OcrEngine | None:
    """The configured engine, or None when OCR is disabled or cannot load."""
    global _engine, _tried
    if _engine is None and not _tried and settings.ocr_engine == "rapidocr":
        _tried = True
        try:
            _engine = LimitedOcr(RapidOcrEngine(), settings.ocr_max_concurrent, settings.ocr_page_timeout_seconds, settings.ocr_retries)
        except OcrUnavailable as e:
            log.warning("%s: scans and images will need manual entry", e)
    return _engine


def set_ocr_engine(engine: OcrEngine | None) -> None:
    global _engine, _tried
    _engine, _tried = engine, engine is None
