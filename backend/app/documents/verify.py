"""Checks on what was read from a document, before anyone sees it.

Reading can go wrong (a 1 read as 7 by OCR, a missed line, the wrong date format). These checks look for internal
contradictions in the document itself: lines that do not add up to the subtotal, a subtotal and tax that do not
give the total, a tax amount that does not match the tax rate, impossible dates, a currency label that disagrees
with the symbols on the page. A failed check lowers the confidence of the fields involved, so the review screen
flags them, and adds a warning that says what to look at.

Checks against the system (supplier, PO, goods receipt, duplicates) happen on the review form:
app/engine/documents.py check_form.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from app.documents.fields import Parsed, needed_fields, overall_confidence
from app.engine.format import fmt_money

LOW = 60  # confidence given to a field whose check failed
TOLERANCE = 0.011
LABELS = {
    "supplier": "supplier",
    "number": "document number",
    "poNo": "PO number",
    "date": "date",
    "currency": "currency",
    "lines": "line items",
    "total": "total",
}


@dataclass
class ReadCheck:
    tone: str  # "ok" | "warning"
    text: str
    field: str | None = None

    def to_json(self) -> dict:
        out = {"tone": self.tone, "text": self.text}
        if self.field:
            out["field"] = self.field
        return out


def _lower(p: Parsed, key: str) -> None:
    if key in p.field_confidence:
        p.field_confidence[key] = min(p.field_confidence[key], LOW)


def verify(p: Parsed, text: str, now: float) -> list[ReadCheck]:
    """Run the checks, lower the confidence of failed fields (in place) and return what was found."""
    checks: list[ReadCheck] = []
    f = p.fields
    cur = f.get("currency") or "USD"

    def money(x: float) -> str:
        return fmt_money(x, cur)

    for key in needed_fields(p.detected_type, f):
        if key == "lines" and not p.lines or key != "lines" and key not in f:
            checks.append(ReadCheck("warning", f"Could not read the {LABELS.get(key, key)}: enter it by hand.", key))

    if any(not (ln["qty"] > 0) for ln in p.lines):
        checks.append(ReadCheck("warning", "A line has a quantity of 0 or less: check the quantities.", "lines"))
        _lower(p, "lines")

    if p.detected_type in ("invoice", "po") and p.lines:
        lines_sum = 0.0
        for ln in p.lines:
            lines_sum += ln["qty"] * (ln.get("unitPrice") or 0)
        sub, tax, total, rate = f.get("subtotal"), f.get("tax"), f.get("total"), f.get("taxRate")
        failed = False
        if sub is not None and abs(lines_sum - sub) > TOLERANCE:
            checks.append(
                ReadCheck(
                    "warning",
                    f"The line items add up to {money(lines_sum)}, but the subtotal reads {money(sub)}: a line or an "
                    "amount may be misread.",
                    "lines",
                )
            )
            failed = True
        if sub is not None and tax is not None and total is not None and abs(sub + tax - total) > TOLERANCE:
            checks.append(
                ReadCheck(
                    "warning",
                    f"Subtotal {money(sub)} + tax {money(tax)} is not the total {money(total)}.",
                    "total",
                )
            )
            _lower(p, "total")
            _lower(p, "tax")
            failed = True
        if sub is not None and tax is not None and rate is not None and abs(sub * rate / 100 - tax) > 0.02:
            checks.append(
                ReadCheck("warning", f"Tax {money(tax)} is not {rate:g}% of the subtotal {money(sub)}.", "taxRate")
            )
            _lower(p, "tax")
            _lower(p, "taxRate")
            failed = True
        if sub is None and total is not None and rate is not None:
            expected = lines_sum * (1 + rate / 100)
            if abs(expected - total) > 0.02:
                checks.append(
                    ReadCheck(
                        "warning",
                        f"The line items plus {rate:g}% tax give {money(expected)}, "
                        f"but the total reads {money(total)}.",
                        "total",
                    )
                )
                _lower(p, "total")
                failed = True
        if not failed and total is not None and (sub is not None or rate is not None):
            checks.append(ReadCheck("ok", "The amounts add up (line items, subtotal, tax and total)."))

    if date := f.get("date"):
        try:
            ts = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=UTC).timestamp() * 1000
        except ValueError:
            ts = None
        day = 86_400_000
        if ts is None:
            checks.append(ReadCheck("warning", f"The date {date} does not exist: check it.", "date"))
            _lower(p, "date")
        elif ts > now + 7 * day:
            checks.append(ReadCheck("warning", f"The date {date} is in the future: check it.", "date"))
            _lower(p, "date")
        elif ts < now - 400 * day:
            checks.append(ReadCheck("warning", f"The date {date} is more than a year ago: check it.", "date"))
            _lower(p, "date")

    if cur_label := f.get("currency"):
        symbols = {"€": "EUR", "£": "GBP", "$": "USD"}
        seen = {code for sym, code in symbols.items() if sym in text}
        # The code written next to amounts ("GBP 744.00") backs the label; the label line itself does not count.
        body = "\n".join(ln for ln in text.split("\n") if not re.match(r"\s*currency\b", ln, re.I))
        if seen and cur_label not in seen and not re.search(rf"\b{cur_label}\b", body):
            checks.append(
                ReadCheck(
                    "warning",
                    f"The currency reads {cur_label}, but the amounts are shown in {', '.join(sorted(seen))}.",
                    "currency",
                )
            )
            _lower(p, "currency")

    p.confidence = overall_confidence(p.detected_type, f, p.field_confidence)
    return checks
