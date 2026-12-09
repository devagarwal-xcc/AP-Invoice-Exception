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


_engine: OcrEngine | None = None
_tried = False


def get_ocr_engine() -> OcrEngine | None:
    """The configured engine, or None when OCR is disabled or cannot load."""
    global _engine, _tried
    if _engine is None and not _tried and settings.ocr_engine == "rapidocr":
        _tried = True
        try:
            _engine = RapidOcrEngine()
        except OcrUnavailable as e:
            log.warning("%s: scans and images will need manual entry", e)
    return _engine


def set_ocr_engine(engine: OcrEngine | None) -> None:
    global _engine, _tried
    _engine, _tried = engine, engine is None
