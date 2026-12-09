"""Read an uploaded document: what type it is, its fields and line items, how sure we are, and what looks wrong.

Fallback chain, first one that finds text wins:
1. PDF text layer, built-in reader (app/documents/pdf_text.py, same as the legacy reader);
2. PDF text layer, pypdf (other font encodings);
3. OCR of the page images or the photo (PaddleOCR, if set up: app/documents/ocr.py);
4. nothing readable: ``ok`` is false and a person types the fields in on the review screen.

Then the same field parser runs on the text, the verification checks (app/documents/verify.py) lower the
confidence of anything that does not add up, and the result is a suggestion: a person confirms or corrects every
document before any record is created.
"""

from app.documents.fields import parse_fields
from app.documents.ocr import OcrEngine, OcrError, lines_from_ocr, ocr_document
from app.documents.pdf_text import letter_count, pdf_text, pypdf_text
from app.documents.verify import verify
from app.engine.state import Extraction

PDF, PNG, JPEG = "pdf", "png", "jpeg"
MIME = {PDF: "application/pdf", PNG: "image/png", JPEG: "image/jpeg"}
MIN_LETTERS = 20


def sniff(data: bytes) -> str | None:
    """The file type from its first bytes (the name and the browser's content type are not trusted)."""
    if data[:5] == b"%PDF-":
        return PDF
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return PNG
    if data[:3] == b"\xff\xd8\xff":
        return JPEG
    return None


def _empty(message: str, method: str) -> Extraction:
    return Extraction(
        ok=False,
        message=message,
        detected_type=None,
        confidence=0,
        fields={},
        field_confidence={},
        lines=[],
        method=method,
        checks=[],
    )


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def read_document(data: bytes, now: float, ocr: OcrEngine | None = None) -> Extraction:
    kind = sniff(data)
    if kind is None:
        return _empty("This is not a PDF, PNG or JPEG file.", "none")

    text, method, scores = "", "none", None
    if kind == PDF:
        try:
            text, method = pdf_text(data), "pdf-text"
        except Exception:  # a damaged PDF: try the next reader
            text = ""
        if letter_count(text) < MIN_LETTERS:
            text, method = pypdf_text(data), "pdf-text-pypdf"

    ocr_problem = None
    if letter_count(text) < MIN_LETTERS and ocr is not None:
        try:
            text, scores = lines_from_ocr(ocr_document(ocr, data, kind))
            method = "ocr"
        except OcrError as e:
            ocr_problem = str(e)
            text = ""

    if letter_count(text) < MIN_LETTERS:
        if ocr_problem:
            message = f"OCR could not read this file ({ocr_problem}). Enter the fields by hand."
        elif method == "ocr":
            message = (
                "OCR found no readable text (the scan may be blurred, dark or handwritten). Enter the fields by hand."
            )
        elif kind == PDF:
            message = (
                "No readable text found in this PDF (it may be a scanned image)"
                + ("" if ocr else " and no OCR engine is set up on the server")
                + ". Enter the fields by hand."
            )
        else:
            message = (
                "This is an image (scan or photo) and no OCR engine is set up on the server, so it cannot be read "
                "automatically: enter the fields by hand. The file stays attached."
            )
        return _empty(message, method if method == "ocr" else "none")

    parsed = parse_fields(text, scores)
    checks = verify(parsed, text, now)
    found = len(parsed.fields)
    result = Extraction(
        ok=True,
        message="",
        detected_type=parsed.detected_type,
        confidence=parsed.confidence,
        fields=parsed.fields,
        field_confidence=parsed.field_confidence,
        lines=parsed.lines,
        method=method,
        checks=[c.to_json() for c in checks],
    )
    if not parsed.detected_type and found < 2:
        result.ok = False
        result.message = (
            f"The {'scan' if method == 'ocr' else 'PDF'} has text, but it does not look like an invoice, "
            "purchase order or goods receipt. Check the type and enter the fields by hand."
        )
        return result
    source = "scan (OCR)" if method == "ocr" else "PDF"
    result.message = f"Read {_plural(found, 'field')} and {_plural(len(parsed.lines), 'line item')} from the {source}."
    return result
