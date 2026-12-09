"""Email drafts: merge fields and template rendering."""

import re

from app.engine.format import fmt_date, fmt_money, fmt_num, fmt_pct, fmt_unit
from app.engine.models import DraftEmail, Invoice, MatchLine, Person, Settings, Vendor

_FIELD = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")


def render_template(text: str, fields: dict[str, str]) -> str:
    """Replaces ``{{field}}`` with its value; unknown fields are left as written."""
    return _FIELD.sub(lambda m: fields.get(m.group(1), m.group(0)), text)


def merge_fields(
    invoice: Invoice,
    vendor: Vendor,
    lines: list[MatchLine],
    people: dict[str, Person],
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    focus = (
        next((x for x in lines if x.status in ("price", "price_qty")), None)
        or next((x for x in lines if x.status == "qty"), None)
        or (lines[0] if lines else None)
    )
    qty_focus = next((x for x in lines if not x.qty_ok), None) or focus
    requester = people.get(invoice.requester)
    cur = invoice.currency

    if focus is not None and focus.price_variance_amt is not None:
        total_off = abs(sum(x.price_variance_amt or 0 for x in lines if not x.price_ok))
        variance_amount = fmt_money(total_off or abs(focus.price_variance_amt), cur)
    else:
        variance_amount = "n/a"

    fields = {
        "vendor": vendor.name,
        "vendor_contact": vendor.contact,
        "invoice_no": invoice.id,
        "vendor_ref": invoice.vendor_ref,
        "po_no": invoice.po_no if invoice.po_no is not None else "(no PO)",
        "line_item": focus.description if focus else "",
        "invoice_price": fmt_unit(focus.price_inv, cur) if focus else "",
        "po_price": fmt_unit(focus.price_po, cur) if focus and focus.price_po is not None else "n/a",
        "variance_pct": fmt_pct(focus.price_variance_pct) if focus and focus.price_variance_pct is not None else "n/a",
        "variance_amount": variance_amount,
        "qty_invoiced": fmt_num(qty_focus.qty_inv) if qty_focus else "",
        "qty_received": fmt_num(qty_focus.qty_grn) if qty_focus and qty_focus.qty_grn is not None else "n/a",
        "qty_short": fmt_num(abs(qty_focus.qty_variance))
        if qty_focus and qty_focus.qty_variance is not None
        else "n/a",
        "amount": fmt_money(invoice.total, cur),
        "requester": invoice.requester,
        "requester_first": (requester.name if requester else invoice.requester).split(" ")[0],
        "duplicate_of": "",
        "invoice_date": fmt_date(invoice.invoice_date),
    }
    if extra:
        fields.update(extra)
    return fields


def build_draft(
    template: str,
    invoice: Invoice,
    vendor: Vendor,
    lines: list[MatchLine],
    settings: Settings,
    people: dict[str, Person],
    extra: dict[str, str] | None = None,
) -> DraftEmail:
    t = settings.templates[template]
    fields = merge_fields(invoice, vendor, lines, people, extra)
    to_requester = template in ("grn", "po")
    person = people.get(invoice.requester)
    person_email = person.email if person else ""
    return DraftEmail(
        template=template,
        recipient_type="requester" if to_requester else "supplier",
        to_name=invoice.requester if to_requester else vendor.contact,
        to=person_email if to_requester else vendor.email,
        cc="" if to_requester else person_email,
        subject=render_template(t.subject, fields),
        body=render_template(t.body, fields),
        edited=False,
    )
