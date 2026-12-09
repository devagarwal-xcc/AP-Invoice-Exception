"""Duplicate detection: same vendor, received earlier, not rejected or still processing."""

from dataclasses import dataclass

from app.engine.format import DAY, fmt_money, fmt_pct
from app.engine.models import Invoice, Settings
from app.engine.numbers import EPS, js_div, js_round


@dataclass(frozen=True)
class DuplicateResult:
    is_duplicate: bool
    confidence: int = 0
    match_of: str | None = None
    basis: str | None = None


def detect_duplicate(invoice: Invoice, all_invoices: list[Invoice], settings: Settings) -> DuplicateResult:
    candidates = [
        o
        for o in all_invoices
        if o.id != invoice.id
        and o.vendor_id == invoice.vendor_id
        and o.received_at < invoice.received_at
        and o.status not in ("Rejected", "Processing")
    ]

    def days_apart(o: Invoice) -> float:
        return abs(o.invoice_date - invoice.invoice_date) / DAY

    # Exact vendor reference is a duplicate at every sensitivity.
    same_ref = next((o for o in candidates if o.vendor_ref == invoice.vendor_ref), None)
    if same_ref:
        return DuplicateResult(
            True, 95, same_ref.id, f"same vendor and same supplier invoice number ({invoice.vendor_ref})"
        )

    if settings.dup_sensitivity in ("Medium", "High"):
        m = next(
            (o for o in candidates if abs(o.total - invoice.total) < 0.005 and days_apart(o) <= 3 + EPS),
            None,
        )
        if m:
            d = days_apart(m)
            when = "same invoice date" if d < 0.5 else f"invoice dates {js_round(d)} day(s) apart"
            return DuplicateResult(
                True, 78, m.id, f"same vendor, same amount {fmt_money(invoice.total, invoice.currency)}, {when}"
            )

    if settings.dup_sensitivity == "High":
        m = next(
            (
                o
                for o in candidates
                if js_div(abs(o.total - invoice.total), o.total) <= 0.01 + EPS and days_apart(o) <= 7 + EPS
            ),
            None,
        )
        if m:
            diff_pct = js_div(invoice.total - m.total, m.total) * 100
            return DuplicateResult(
                True,
                52,
                m.id,
                f"fuzzy match: same vendor, amount within 1% ({fmt_pct(diff_pct, 2)}), "
                f"invoice dates {js_round(days_apart(m))} days apart",
            )

    return DuplicateResult(False)
