"""From document text to fields: type, labelled fields, the line-item table, per-field confidence.

Ported from parseFields() in frontend/tests/support/extract.ts (identical output on text, proven by
tests/test_documents_parity.py). For OCR text, each line can carry the OCR engine's score: a field read from a
line the engine was unsure about gets that lower confidence, so the review screen points at it.
"""

import re
from dataclasses import dataclass, field

from app.documents.pdf_text import JS_WS, js_trim
from app.engine.numbers import js_round

WS = f"[{JS_WS}]"

_CURRENCY_TOKENS = re.compile(r"[€£$]|USD|EUR|GBP")
_NUMBER = re.compile(r"-?[0-9]+(\.[0-9]+)?")


def num(s: str) -> float | None:
    t = js_trim(_CURRENCY_TOKENS.sub("", s).replace(",", ""))
    return float(t) if _NUMBER.fullmatch(t) else None


_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_ISO = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")
_DMY_NAME = re.compile(r"([0-9]{1,2})[ -]([A-Za-z]{3})[a-z]*[ -,]+([0-9]{4})")
_MDY = re.compile(r"([0-9]{1,2})/([0-9]{1,2})/([0-9]{4})")


def iso_date(s: str) -> str | None:
    if m := _ISO.search(s):
        return f"{m[1]}-{m[2]}-{m[3]}"
    m = _DMY_NAME.search(s)
    if m and m[2].lower() in _MONTHS:
        return f"{m[3]}-{_MONTHS.index(m[2].lower()) + 1:02d}-{int(m[1]):02d}"
    if m := _MDY.search(s):
        return f"{m[3]}-{int(m[1]):02d}-{int(m[2]):02d}"
    return None


def detect_type(text: str) -> str | None:
    # 1. A title line ("INVOICE", "PURCHASE ORDER", "GOODS RECEIPT NOTE") is the strongest signal.
    for line in (js_trim(x).lower() for x in text.split("\n")):
        if re.fullmatch(r"goods receipt( note)?|goods received note|delivery note|grn", line):
            return "grn"
        if line == "purchase order":
            return "po"
        if re.fullmatch(r"(tax )?invoice", line):
            return "invoice"
    # 2. Otherwise keywords anywhere in the text.
    t = text.lower()
    if re.search(r"goods receipt|delivery note|grn no", t):
        return "grn"
    if "purchase order" in t:
        return "po"
    if "invoice" in t:
        return "invoice"
    return None


@dataclass
class Parsed:
    detected_type: str | None
    confidence: int
    fields: dict = field(default_factory=dict)
    field_confidence: dict = field(default_factory=dict)
    lines: list[dict] = field(default_factory=list)


_TOTAL_STOP = re.compile(r"(subtotal|total|tax|vat|note|notes|please|checked|approved|questions)\b", re.I | re.A)
_CELL_SPLIT = re.compile(f"{WS}{{2,}}")


def parse_fields(text: str, line_scores: list[float] | None = None) -> Parsed:
    """Type, fields, line items and confidences. ``line_scores`` (0-1, one per text line) come from OCR."""
    raw_lines = text.split("\n")
    pairs = [
        (js_trim(ln), (line_scores[k] if line_scores and k < len(line_scores) else 1.0))
        for k, ln in enumerate(raw_lines)
    ]
    pairs = [(ln, sc) for ln, sc in pairs if ln]
    lines = [ln for ln, _ in pairs]
    scores = [sc for _, sc in pairs]

    detected = detect_type(text)
    fields: dict = {}
    conf: dict = {}

    def cap(c: int, score: float) -> int:
        return c if score >= 1 else min(c, js_round(score * 100))

    def label(labels: list[str]) -> tuple[str, float] | None:
        rx = re.compile(f"^(?:{'|'.join(re.escape(lb) for lb in labels)}){WS}*:{WS}*(.+)$", re.I)
        for ln, sc in zip(lines, scores, strict=True):
            m = rx.match(ln)
            if m and js_trim(m[1]):
                return js_trim(m[1]), sc
        return None

    def put(key: str, value, c: int = 97, score: float = 1.0) -> None:
        if value is None or value == "":
            return
        fields[key] = value
        conf[key] = cap(c, score)

    po = label(["PO Number", "PO No", "PO #", "Purchase Order No", "Purchase Order Number", "Order No"])
    if detected == "po":
        if po:
            put("number", po[0], score=po[1])
    else:
        if po:
            put("poNo", po[0].upper(), score=po[1])
        number = (
            label(["GRN No", "GRN Number", "Goods Receipt No", "Delivery Note No"])
            if detected == "grn"
            else label(["Invoice No", "Invoice Number", "Invoice #"])
        )
        if number:
            put("number", number[0], score=number[1])

    if detected == "po":
        date = label(["PO Date", "Order Date", "Date"])
    elif detected == "grn":
        date = label(["Received Date", "Receipt Date", "Delivery Date", "Date"])
    else:
        date = label(["Invoice Date", "Date"])
    if date:
        put("date", iso_date(date[0]), score=date[1])

    supplier = label(["Supplier", "Vendor", "From"])
    if supplier:
        put("supplier", supplier[0], score=supplier[1])
    elif detected == "invoice" and lines and not re.search("invoice", lines[0], re.I):
        put("supplier", lines[0], 90, scores[0])

    cur = label(["Currency"])
    cur_match = re.search(r"\b(USD|EUR|GBP)\b", cur[0] if cur else "", re.A)
    if cur_match:
        put("currency", cur_match[1], score=cur[1])
    else:
        guess = re.search(r"\b(EUR|GBP|USD)\b", text, re.A)
        g = guess[1] if guess else ("EUR" if "€" in text else "GBP" if "£" in text else "USD" if "$" in text else None)
        put("currency", g, 80)

    if terms := label(["Payment Terms", "Terms"]):
        put("terms", terms[0], score=terms[1])
    if tax_rate := label(["Tax Rate", "VAT Rate"]):
        put("taxRate", num(tax_rate[0].replace("%", "", 1)), score=tax_rate[1])
    if requester := label(["Requester", "Requested By"]):
        put("requester", requester[0], score=requester[1])
    if received_by := label(["Received By"]):
        put("receivedBy", received_by[0], score=received_by[1])

    for ln, sc in zip(lines, scores, strict=True):
        if m := re.match(f"^Subtotal{WS}*:?{WS}*(.+)$", ln, re.I):
            put("subtotal", num(m[1]), score=sc)
        if m := re.match(f"^(?:Tax|VAT)(?:{WS}*\\([^)]*\\))?{WS}*:{WS}*(.+)$", ln, re.I):
            put("tax", num(m[1]), score=sc)
        if m := re.match(f"^(?:Total|Total Due|Amount Due|Invoice Total){WS}*:{WS}*(.+)$", ln, re.I):
            put("total", num(m[1]), score=sc)

    # Line items: the table under a header that mentions Description and Qty
    items: list[dict] = []
    header = next(
        (
            i
            for i, ln in enumerate(lines)
            if re.search("description", ln, re.I) and re.search("(qty|quantity)", ln, re.I)
        ),
        -1,
    )
    consistent = True
    table_score = 1.0
    if header >= 0:
        grn_table = bool(re.search("received", lines[header], re.I))
        for i in range(header + 1, len(lines)):
            ln = lines[i]
            if _TOTAL_STOP.match(ln):
                break
            cells = [js_trim(c) for c in _CELL_SPLIT.split(ln)]
            cells = [c for c in cells if c]
            nums: list[float] = []
            while len(cells) > 1 and num(cells[-1]) is not None:
                nums.insert(0, num(cells.pop()))
            if not nums or not cells:
                continue
            description = " ".join(cells)
            table_score = min(table_score, scores[i])
            if grn_table:
                items.append({"description": description, "qty": nums[-1]})
            else:
                q = nums[0]
                unit = nums[1] if len(nums) > 1 else None
                amount = nums[2] if len(nums) > 2 else None
                if unit is not None and amount is not None and abs(q * unit - amount) > 0.011:
                    consistent = False
                items.append({"description": description, "qty": q, "unitPrice": unit})
    if items:
        conf["lines"] = cap(95 if consistent else 72, table_score)
        if "subtotal" in fields:
            total = 0.0
            for x in items:
                total += x["qty"] * (x.get("unitPrice") or 0)
            if abs(total - fields["subtotal"]) > 0.011:
                conf["lines"] = min(conf["lines"], 70)

    return Parsed(detected, overall_confidence(detected, fields, conf), fields, conf, items)


def needed_fields(detected: str | None, fields: dict) -> list[str]:
    need = {
        "invoice": ["supplier", "number", "date", "currency", "lines", "total"],
        "po": ["supplier", "number", "date", "lines"],
        "grn": ["supplier", "number", "poNo", "date", "lines"],
    }.get(detected or "", ["number", "lines"])
    if detected == "invoice" and fields.get("poNo"):
        need = [*need, "poNo"]
    return need


def overall_confidence(detected: str | None, fields: dict, conf: dict) -> int:
    """Average confidence over the fields this document type needs (missing fields count as 0)."""
    need = needed_fields(detected, fields)
    return js_round(sum(conf.get(k, 0) for k in need) / len(need))
