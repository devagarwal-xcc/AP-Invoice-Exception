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


def rows_from_boxes(items: list[tuple[float, float, float, str, float, float]]) -> list[tuple[str, float]]:
    """Rebuild reading lines from text boxes. OCR returns every cell of a table as its own box; a human reads "Packing tape
    240 3.10 744.00" as one row. Boxes whose centres sit on the same visual row become one line, left to right.
    items: (x_left, y_centre, height, text, score, angle_radians_of_the_box_top_edge). A skewed scan is rotated back first."""
    import math

    items = [i for i in items if i[3].strip()]
    if not items:
        return []
    wide = sorted(i[5] for i in items if i[2] > 0)
    tilt = wide[len(wide) // 2] if wide else 0.0  # the page's skew: the typical angle of the boxes' top edges
    c, s = math.cos(-tilt), math.sin(-tilt)
    rot = [(x * c - y * s, x * s + y * c, h, text, score) for x, y, h, text, score, _ in items]
    rot.sort(key=lambda i: i[1])
    hs = sorted(i[2] for i in rot)
    med = hs[len(hs) // 2] or 1.0
    rows: list[list] = []
    cur_y = 0.0
    for it in rot:
        if rows and abs(it[1] - cur_y) <= 0.6 * med:
            rows[-1].append(it)
        else:
            rows.append([it])
        cur_y = sum(i[1] for i in rows[-1]) / len(rows[-1])
    return [("   ".join(i[3].strip() for i in sorted(r, key=lambda i: i[0])), min(i[4] for i in r)) for r in rows]


def _stretch_contrast(png: bytes) -> bytes:
    """Grayscale + contrast stretch. Measured on synthetic scans (tools/ocr_eval.py) it was the one preprocessing step that
    helped both rough and clean scans; upscaling and denoising helped rough scans but hurt clean ones, so they are not used."""
    import io

    from PIL import Image, ImageOps

    try:
        out = io.BytesIO()
        ImageOps.autocontrast(Image.open(io.BytesIO(png)).convert("L"), cutoff=1).save(out, "PNG")
        return out.getvalue()
    except Exception:  # never let preprocessing be the reason a page is lost
        return png


class RapidOcrEngine:
    def __init__(self) -> None:
        try:
            from rapidocr_onnxruntime import RapidOCR  # type: ignore[import-not-found]
        except Exception as e:  # not installed, or no ONNX Runtime for this Python version
            raise OcrUnavailable(f"RapidOCR is not available: {e}") from e
        self._engine = RapidOCR()

    def read(self, image_png: bytes) -> list[tuple[str, float]]:
        import math

        result, _ = self._engine(_stretch_contrast(image_png))
        items = []
        for box, text, score in result or []:
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            angle = math.atan2(box[1][1] - box[0][1], box[1][0] - box[0][0])
            items.append((min(xs), sum(ys) / len(ys), max(ys) - min(ys), str(text), float(score), angle))
        return rows_from_boxes(items)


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
