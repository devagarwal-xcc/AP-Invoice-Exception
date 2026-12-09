"""OCR for scans and photos: an engine interface, the PaddleOCR engines, and turning OCR boxes into text lines.

Engines (chosen by ``AP_OCR_ENGINE``, default ``auto``):
- ``PaddleInProcess``: PaddleOCR imported into this process. Needs paddlepaddle, published for Python 3.9-3.13.
- ``PaddleWorker``: PaddleOCR in another Python (``AP_OCR_PYTHON``, e.g. a Python 3.12 venv with
  requirements-ocr.txt), run as a subprocess with app/documents/ocr_worker.py. Lets the backend run on a Python
  that PaddleOCR does not support yet.
- none: OCR is off or not installed; scans are typed in by hand on the review screen.

Everything stays on this machine: no document is sent to a cloud service.
"""

import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

WORKER = Path(__file__).with_name("ocr_worker.py")


@dataclass
class OcrLine:
    """One piece of text the engine found: its text, the engine's score (0-1) and box (x0, y0, x1, y1) in pixels."""

    text: str
    score: float
    box: tuple[float, float, float, float]


class OcrError(Exception):
    pass


class OcrEngine(Protocol):
    name: str

    def read(self, images: list[Path]) -> list[list[OcrLine]]:
        """OCR each image (PNG/JPEG file); one list of lines per image."""
        ...


def _parse(pages: list) -> list[list[OcrLine]]:
    return [
        [OcrLine(str(x["text"]), float(x["score"]), tuple(float(v) for v in x["box"])) for x in page] for page in pages
    ]


class PaddleInProcess:
    name = "PaddleOCR"

    def __init__(self, lang: str = "en"):
        from app.documents import ocr_worker  # imports paddleocr lazily inside

        self._worker = ocr_worker
        self._lang = lang

    def read(self, images: list[Path]) -> list[list[OcrLine]]:
        try:
            return _parse(self._worker.run([str(p) for p in images], self._lang))
        except Exception as e:  # pragma: no cover - depends on the OCR install
            raise OcrError(str(e)) from e


class PaddleWorker:
    name = "PaddleOCR (worker)"

    def __init__(self, python: str, lang: str = "en", timeout: float = 180, worker: Path = WORKER):
        self.python, self.lang, self.timeout, self.worker = python, lang, timeout, worker

    def read(self, images: list[Path]) -> list[list[OcrLine]]:
        try:
            done = subprocess.run(
                [self.python, str(self.worker), "--lang", self.lang, *[str(p) for p in images]],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            raise OcrError(f"OCR worker could not run: {e}") from e
        if done.returncode != 0:
            last = (done.stderr or "").strip().splitlines()[-1:] or ["no output"]
            raise OcrError(f"OCR worker failed: {last[0][:300]}")
        try:
            return _parse(json.loads(done.stdout.strip().splitlines()[-1]))
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise OcrError(f"OCR worker answered something unexpected: {e}") from e


def paddle_importable() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("paddleocr") is not None
    except (ImportError, ValueError):
        return False


def make_engine(mode: str, python: str | None, lang: str = "en", timeout: float = 180) -> OcrEngine | None:
    """The configured engine, or None when OCR is off or not installed."""
    if mode == "off":
        return None
    if python:
        return PaddleWorker(python, lang, timeout)
    if paddle_importable():
        return PaddleInProcess(lang)
    return None


# ---- PDF pages and images to OCR input -------------------------------------------------------------------------------

MAX_PAGES = 5
MAX_PIXELS = 40_000_000  # refuse decompression bombs


def render_pdf_pages(data: bytes, folder: Path, scale: float = 3.0, max_pages: int = MAX_PAGES) -> list[Path]:
    """Render the first pages of a PDF to PNG files (about 216 dpi) for OCR."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    paths = []
    try:
        for i in range(min(len(pdf), max_pages)):
            image = pdf[i].render(scale=scale).to_pil()
            path = folder / f"page-{i + 1}.png"
            image.save(path)
            paths.append(path)
    finally:
        pdf.close()
    return paths


def prepare_image(data: bytes, folder: Path) -> Path:
    """Check that the bytes are a real image of a sane size, apply its EXIF rotation, save it as PNG for OCR."""
    import io

    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
        image = Image.open(io.BytesIO(data))
        image = ImageOps.exif_transpose(image).convert("RGB")
    except Exception as e:  # PIL raises many types for broken files and bombs
        raise OcrError(f"the image could not be opened ({e.__class__.__name__})") from e
    path = folder / "image.png"
    image.save(path)
    return path


def ocr_document(engine: OcrEngine, data: bytes, kind: str) -> list[list[OcrLine]]:
    """OCR an image file or a (scanned) PDF; one list of lines per page."""
    with tempfile.TemporaryDirectory(prefix="ap-ocr-") as tmp:
        folder = Path(tmp)
        images = render_pdf_pages(data, folder) if kind == "pdf" else [prepare_image(data, folder)]
        if not images:
            return []
        return engine.read(images)


# ---- layout: OCR boxes back into lines of text ---------------------------------------------------------------------


def lines_from_ocr(pages: list[list[OcrLine]]) -> tuple[str, list[float]]:
    """Group boxes into rows (by vertical overlap), order them left to right, and separate table cells by two
    spaces (as in a text PDF), so the same field parser reads both. Returns the text and one score per line."""
    out: list[str] = []
    scores: list[float] = []
    for page in pages:
        boxes = sorted((b for b in page if b.text.strip()), key=lambda b: ((b.box[1] + b.box[3]) / 2, b.box[0]))
        rows: list[list[OcrLine]] = []
        for b in boxes:
            h = max(b.box[3] - b.box[1], 1)
            if rows:
                last = rows[-1]
                top = min(x.box[1] for x in last)
                bottom = max(x.box[3] for x in last)
                overlap = min(bottom, b.box[3]) - max(top, b.box[1])
                if overlap > 0.5 * min(h, bottom - top or 1):
                    last.append(b)
                    continue
            rows.append([b])
        for row in rows:
            row.sort(key=lambda b: b.box[0])
            parts = [row[0].text.strip()]
            for prev, cur in zip(row, row[1:], strict=False):
                char_w = (prev.box[2] - prev.box[0]) / max(len(prev.text), 1)
                gap = cur.box[0] - prev.box[2]
                parts.append(("  " if gap > 1.5 * char_w else " ") + cur.text.strip())
            out.append("".join(parts))
            scores.append(min(b.score for b in row))
    return "\n".join(out), scores
