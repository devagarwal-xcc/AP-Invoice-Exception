"""Reads what it can from an uploaded file. Deterministic and conservative: a field that is not found
stays missing (never invented) and the reviewer sees it as "not found".

Cascade (design doc 5.2.1):
  1. PyMuPDF text layer, page by page.
  2. A page with no usable text, and every PNG/JPG, is rendered and read with OCR (RapidOCR).
  3. The method used is recorded per page and per field; OCR-read fields are capped below the review
     threshold so the reviewer always checks them.
"""
import re
from typing import Any, Callable

import pymupdf  # PyMuPDF

from .config import settings
from .extraction_worker import WorkerFailed
from .ocr import OcrEngine

CUR = {"$": "USD", "€": "EUR", "£": "GBP", "USD": "USD", "EUR": "EUR", "GBP": "GBP"}
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
I = re.I
MAX_PAGES = 30
OCR_CONFIDENCE_CAP = 80  # below the UI's "check" threshold (85): OCR output is always reviewed
KEYS = ["number", "date", "supplier", "poNo", "lines"]


# An amount with 2 decimals in either convention: 1,234.56  1.234,56  1 234,56  1234,56  1234.56
AMT = r"(?:\d{1,3}(?:[.,\s]\d{3})+|\d+)[.,]\d{2}"


_WELL_FORMED = re.compile(r"^\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{2})?$|^\d+(?:[.,]\d{2})?$")


def _num(x: str) -> float | None:
    """Parse an amount written either way: 1,234.56 (US/UK) or 1.234,56 (EU). Returns None for text that is not a
    well-formed amount (OCR garbles digits and separators: "2145.523.00"); a bad number must never break a document."""
    x = re.sub(r"\s+", "", x.strip())
    if not _WELL_FORMED.match(x):
        return None
    seps = [i for i, c in enumerate(x) if c in ".,"]
    if not seps:
        return float(x)
    last = seps[-1]
    tail = x[last + 1 :]
    if len(tail) == 2 or (len(seps) == 1 and len(tail) != 3):  # the last separator is the decimal point
        return float(re.sub(r"[.,]", "", x[:last]) + "." + tail)
    return float(re.sub(r"[.,]", "", x))  # only thousands separators: 1,234 / 1.234.567


def _to_iso(raw: str) -> str | None:
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", raw)
    if m:
        return m.group(0)
    m = re.search(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", raw)
    if m:  # day first (EU style)
        return f"{m[3]}-{m[2].zfill(2)}-{m[1].zfill(2)}"
    m = re.search(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?,?\s+(\d{4})", raw)
    if m and m[2].lower() in MONTHS:
        return f"{m[3]}-{str(MONTHS.index(m[2].lower()) + 1).zfill(2)}-{m[1].zfill(2)}"
    return None


def detect_type(text: str) -> str | None:
    score = {
        "invoice": len(re.findall(r"\binvoice\b", text, I)) + (3 if re.search(r"tax invoice|invoice (no|number|#)", text, I) else 0),
        "po": len(re.findall(r"purchase order", text, I)) * 2 + (3 if re.search(r"\bPO (no|number|#)", text, I) else 0),
        "grn": len(re.findall(r"goods receipt|delivery note|received note", text, I)) * 2 + (3 if re.search(r"\bGRN\b", text) else 0),
    }
    best = max(score, key=lambda k: score[k])
    return best if score[best] > 0 else None


class TooManyPages(Exception):
    def __init__(self, n: int):
        self.n = n


def manual_only(why: str, pages: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": False, "confidence": 0, "message": why, "fields": {}, "fieldConfidence": {}}
    if pages:
        out["pages"] = pages
    return out


def fuzzy_supplier(text: str, vendor_names: list[str]) -> str | None:
    """OCR often drops or swaps a letter ("Brightine"). Accept a known supplier whose name is nearly the same as a
    line of the text, but only when exactly one supplier is that close: never guess between two."""
    import difflib

    lines = [re.sub(r"\s+", " ", l).strip().lower() for l in text.split("\n") if l.strip()]
    close = []
    for name in vendor_names:
        n = name.lower()
        best = max((difflib.SequenceMatcher(None, n, l).ratio() for l in lines), default=0)
        if best >= 0.9:
            close.append(name)
    return close[0] if len(close) == 1 else None


def parse_fields(text: str, vendor_names: list[str], hint: str | None = None, fuzzy: bool = False) -> dict[str, Any]:
    """Label-based field patterns over plain text. Returns fields, per-field confidence and line items."""
    t = text.replace("\r", "")
    detected = hint or detect_type(t)
    fields: dict[str, Any] = {}
    conf: dict[str, int] = {}

    def put(k: str, v: Any, c: int) -> None:
        fields[k] = v
        conf[k] = c

    lower = t.lower()
    sup = next((n for n in vendor_names if n.lower() in lower), None)
    if sup:
        put("supplier", sup, 95)
    elif fuzzy and (near := fuzzy_supplier(t, vendor_names)):
        put("supplier", near, 80)  # a near match from OCR text: shown as "check"

    po = re.search(r"\bPO[-\s]?(\d{3,})\b", t, I)
    if po:
        put("poNo", f"PO-{po[1]}", 95)

    if detected == "po":
        m = re.search(r"(?:PO|purchase order)\s*(?:no\.?|number|#)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]{2,})", t, I)
    elif detected == "grn":
        m = re.search(r"\b(GRN[-\s]?\d+)\b", t, I) or re.search(r"(?:GRN|receipt|delivery note)\s*(?:no\.?|number|#)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]{2,})", t, I)
    else:
        m = re.search(r"invoice[ \t]*(?:no\.?(?![A-Za-z])|number|#)[ \t]*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]{2,})", t, I)
    if m:
        put("number", re.sub(r"\s+", "-", m[1]).upper(), 95)
    elif detected not in ("po", "grn"):
        # OCR sometimes garbles the label itself ("Tnivoice No:"). Accept "<word> No: CODE-12345" with a code-like value, flagged "check".
        elsewhere = {"order", "purchase", "customer", "account", "delivery", "phone", "your", "tax", "vat", "ship", "bill", "reference", "contract"}  # not the invoice number
        for near in re.finditer(r"\b([A-Za-z]{4,9})[ \t]*[Nn][Oo]\.?[ \t]*[:\-][ \t]*([A-Z]{1,5}[-/]?\d{3,}[A-Z0-9\-/]*)", t):
            if near[1].lower() in elsewhere or re.match(r"PO[-/ ]?" + chr(92) + "d", near[2], re.I):
                continue
            put("number", near[2].upper(), 75)
            break

    m = re.search(r"(?:invoice date|date of issue|po date|order date|received(?: date)?|delivery date|date)\s*[:\-]?\s*([0-9A-Za-z ,./-]{6,20})", t, I)
    d = _to_iso(m[1]) if m else _to_iso(t)
    if d:
        put("date", d, 90 if m else 60)

    totals = [
        x
        for x in re.finditer(r"(?:grand\s+total|total\s+(?:due|amount|payable|incl\.?\s*vat|gross)|amount\s+due|balance\s+due|total)\s*(?:\(?(USD|EUR|GBP)\)?)?\s*[:\-]?\s*([$€£]|USD|EUR|GBP)?\s*[^\w\s]{0,2}\s*(" + AMT + r")\s*([€£$])?", t, I)
        if not re.search(r"sub\s*$", t[max(0, x.start() - 4) : x.start()], I)
    ]
    if totals:
        last = totals[-1]
        if _num(last[3]) is not None:
            put("total", _num(last[3]), 90)
            sym = last[1] or last[2] or last[4]
            if sym:
                put("currency", CUR.get(sym.upper()) or CUR.get(sym), 95)
    if "currency" not in fields:
        c = re.search(r"([$€£])\s?\d", t) or re.search(r"\d\s?([€£$])", t) or re.search(r"\b(USD|EUR|GBP)\b", t)
        if c:
            put("currency", CUR[c[1]], 75)

    m = re.search(r"\b(\d+\s*/\s*\d+\s*net\s*\d+|net\s*\d+)\b", t, I)
    if m:
        terms = re.sub(r"\s+", " ", m[1])
        terms = re.sub(r"net", "Net", terms, count=1, flags=I)
        put("terms", re.sub(r"\s*/\s*", "/", terms), 90)
    m = re.search(r"(?:vat|tax|gst)[^\d%\n]{0,20}(\d+(?:\.\d+)?)\s*%", t, I)
    if m:
        put("taxRate", float(m[1]), 90)
    m = re.search(r"(?:requester|requested by|buyer|ordered by)\s*[:\-]?\s*([A-Z][a-z]+(?: [A-Z][a-z]+)+)", t)
    if m:
        put("requester", m[1], 85)
    m = re.search(r"received by\s*[:\-]?\s*([^\n]{3,40})", t, I)
    if m:
        put("receivedBy", m[1].strip(), 80)

    # Line items: "description qty unit amount" (invoice/PO) or "description qty" under a Qty header (GRN).
    lines: list[dict[str, Any]] = []
    checked = 0
    for raw in t.split("\n"):
        ln = raw.strip()
        full = re.match(r"^(.{3,}?)\s+(\d+(?:\.\d+)?)\s+[^\w\s]{0,2}\s?(" + AMT + r")\s*[^\w\s]{0,2}\s+[^\w\s]{0,2}\s?(" + AMT + r")\s*[^\w\s]{0,2}$", ln)
        if full and detected != "grn":
            qty, unit, amount = float(full[2]), _num(full[3]), _num(full[4])
            if unit is None or amount is None:
                continue  # a garbled number: leave this row out rather than guess
            lines.append({"description": full[1].strip(), "qty": qty, "unitPrice": unit})
            if abs(qty * unit - amount) < 0.02:
                checked += 1
        elif detected == "grn":
            g = re.match(r"^(.{3,}?)\s+(?:\d+(?:\.\d+)?\s+)?(\d+(?:\.\d+)?)$", ln)
            if g and re.search(r"[A-Za-z]{3}", g[1]) and ":" not in g[1] and not re.match(r"^(page|total|qty|date|received|goods|grn|po|supplier)", g[1], I):
                lines.append({"description": g[1].strip(), "qty": float(g[2]), "unitPrice": 0})
    if lines:
        conf["lines"] = 70 if detected == "grn" else (95 if checked == len(lines) else 70)
    return {"fields": fields, "conf": conf, "lines": lines, "detected": detected}


# ---------------------------------------------------------------------------------------------------
# Cascade
# ---------------------------------------------------------------------------------------------------

def _usable(text: str) -> bool:
    """A page has a usable text layer: enough readable characters and few replacement/control characters."""
    t = text.strip()
    if len(t) < settings.ocr_min_text_chars:
        return False
    bad = sum(1 for c in t if c == "\ufffd" or (ord(c) < 32 and c not in "\n\r\t"))
    return bad / len(t) < 0.10


def _ocr_page(png: bytes, ocr: OcrEngine) -> tuple[str, float | None]:
    lines = ocr.read(png)
    if not lines:
        return "", None
    return "\n".join(t for t, _ in lines), min(s for _, s in lines)


def read_pages(data: bytes, ext: str, ocr: OcrEngine | None) -> list[dict[str, Any]]:
    """Per page: {page, method: text_layer | ocr_rapidocr | none, ocrScore, text}."""
    pages: list[dict[str, Any]] = []

    def scan(png: bytes, n: int) -> None:
        if ocr is None:
            pages.append({"page": n, "method": "none", "ocrScore": None, "text": ""})
            return
        try:
            text, score = _ocr_page(png, ocr)
        except Exception:  # a page that timed out or failed is left for a person; the other pages still count
            pages.append({"page": n, "method": "none", "ocrScore": None, "text": ""})
            return
        pages.append({"page": n, "method": "ocr_rapidocr" if text.strip() else "none", "ocrScore": round(score, 3) if score is not None else None, "text": text})

    if ext == "pdf":
        doc = pymupdf.open(stream=data, filetype="pdf")
        try:
            if doc.needs_pass:
                raise ValueError("password-protected PDF")
            if doc.page_count > MAX_PAGES:
                raise TooManyPages(doc.page_count)
            for i, page in enumerate(doc):
                if i >= MAX_PAGES:
                    break
                text = page.get_text()
                if _usable(text):
                    pages.append({"page": i + 1, "method": "text_layer", "ocrScore": None, "text": text})
                else:
                    scan(page.get_pixmap(dpi=settings.ocr_dpi).tobytes("png"), i + 1)
        finally:
            doc.close()
    else:
        scan(data, 1)
    return pages


LLM_CONFIDENCE_CAP = 70  # an AI suggestion is always shown as "check"
GAP_KEYS = ("number", "date", "total", "supplier")


def _isolated() -> bool:
    mode = settings.extraction_isolation or ("process" if settings.app_env == "production" else "inline")
    return mode == "process"


def _pages(data: bytes, ext: str, ocr: OcrEngine | None) -> list[dict[str, Any]]:
    """Open and OCR the pages: in a worker process when isolation is on (an OCR engine passed in is then ignored: the worker owns its own)."""
    if _isolated():
        from .extraction_worker import read_pages_isolated

        return read_pages_isolated(data, ext)
    return read_pages(data, ext, ocr)


def read_document(data: bytes, ext: str, vendor_names: list[str], hint: str | None, ocr: OcrEngine | None,
                  gap_filler: Callable[[str, str | None], dict[str, Any]] | None = None, vendor_currencies: dict[str, str] | None = None) -> dict[str, Any]:
    try:
        pages = _pages(data, ext, ocr)
    except WorkerFailed as e:
        return manual_only(f"The file could not be read safely ({e}). Enter the fields by hand.")
    except TooManyPages as e:
        return manual_only(f"This PDF has {e.n} pages; the limit is {MAX_PAGES}. Split it and upload the part you need.")
    except Exception:
        return manual_only("The file could not be read. Enter the fields by hand.")
    meta = [{"page": p["page"], "method": p["method"], "ocrScore": p["ocrScore"]} for p in pages]
    if not pages:
        return manual_only("The file has no pages.", meta)

    text_txt = "\n".join(p["text"] for p in pages if p["method"] == "text_layer")
    ocr_txt = "\n".join(p["text"] for p in pages if p["method"] == "ocr_rapidocr")
    unread = [p for p in pages if p["method"] == "none"]
    if not text_txt.strip() and not ocr_txt.strip():
        why = (
            "Scan or image, and no OCR engine is available on this server. Enter the fields by hand."
            if ocr is None
            else "OCR could not read any text from this file. Enter the fields by hand."
        )
        return manual_only(why, meta)

    detected = hint or detect_type(text_txt + "\n" + ocr_txt)
    a = parse_fields(text_txt, vendor_names, detected) if text_txt.strip() else {"fields": {}, "conf": {}, "lines": []}
    b = parse_fields(ocr_txt, vendor_names, detected, fuzzy=True) if ocr_txt.strip() else {"fields": {}, "conf": {}, "lines": []}
    scores = [p["ocrScore"] for p in pages if p["method"] == "ocr_rapidocr" and p["ocrScore"] is not None]
    cap = min([OCR_CONFIDENCE_CAP] + [round(s * 100) for s in scores])

    fields, conf, methods = dict(a["fields"]), dict(a["conf"]), {k: "text_layer" for k in a["conf"]}
    for k, v in b["fields"].items():  # text layer wins; OCR fills the gaps, capped
        if k not in fields:
            fields[k], conf[k], methods[k] = v, min(b["conf"][k], cap), "ocr_rapidocr"
    lines = a["lines"] or b["lines"]
    if lines and "lines" not in conf:
        conf["lines"], methods["lines"] = min(b["conf"].get("lines", 70), cap), "ocr_rapidocr"
    elif lines:
        methods["lines"] = "text_layer"

    if "currency" not in fields and vendor_currencies and fields.get("supplier") in vendor_currencies:
        # OCR often drops or garbles the currency symbol; a known supplier invoices in one currency. Shown as "check".
        fields["currency"], conf["currency"], methods["currency"] = vendor_currencies[fields["supplier"]], 70, "supplier_default"
    # Last resort for fields the label rules could not read: ask the model, but keep only values it can point to in the text.
    llm_keys: list[str] = []
    if gap_filler and (any(k not in fields for k in GAP_KEYS) or not lines):
        try:
            for k, v in gap_filler(text_txt + " " + ocr_txt, detected).items():
                if k == "lines":
                    if not lines and v:
                        lines = [{"description": l["description"], "qty": l["qty"], "unitPrice": l.get("unitPrice", 0)} for l in v]
                        conf["lines"], methods["lines"] = 65, "llm"
                        llm_keys.append("lines")
                elif k not in fields:
                    fields[k], conf[k], methods[k] = v, LLM_CONFIDENCE_CAP, "llm"
                    llm_keys.append(k)
        except Exception:  # the model must never break reading a document
            llm_keys = []

    found = [k for k in KEYS if k in conf]
    confidence = round(sum(conf[k] for k in found) / max(1, len(found)))
    all_text = text_txt + "\n" + ocr_txt
    ok = len(all_text.strip()) > 30 and bool(fields.get("number") or fields.get("total") or lines)
    msg = (
        f"Found {len(found)} of {len(KEYS)} key fields"
        + (f" and {len(lines)} line item{'' if len(lines) == 1 else 's'}" if lines else "")
        + "."
        if ok
        else "The text could not be read reliably."
    )
    n_ocr = sum(1 for p in pages if p["method"] == "ocr_rapidocr")
    if llm_keys:
        msg += f" {len(llm_keys)} field{'s' if len(llm_keys) > 1 else ''} suggested by the AI assistant ({', '.join(llm_keys)}): check {'them' if len(llm_keys) > 1 else 'it'}."
    if n_ocr:
        msg += f" {n_ocr} page{'s' if n_ocr > 1 else ''} read with OCR: check every field."
    if unread:
        msg += f" {len(unread)} page{'s' if len(unread) > 1 else ''} could not be read."
    out: dict[str, Any] = {
        "ok": ok,
        "confidence": confidence if ok else 0,
        "message": msg,
        "fields": fields,
        "fieldConfidence": conf,
        "fieldMethods": methods,
        "pages": meta,
        "needsReview": n_ocr > 0 or bool(unread) or bool(llm_keys),
    }
    if detected:
        out["detectedType"] = detected
    if lines:
        out["lines"] = lines
    return out
