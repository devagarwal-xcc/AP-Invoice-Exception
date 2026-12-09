"""Uploaded documents: the review form, its checks, and what happens on confirm.

Ported from frontend/src/store/documents.ts (and the store's addUploadedDocument / confirmDocument /
discardDocument), proven identical by tests/test_documents_parity.py.

Any document can arrive at any time; documents are linked by PO number:
- a PO becomes a PO record and links any goods receipt that was waiting for it;
- a goods receipt is stored under its PO number (added to an earlier one for a partial delivery); if the PO is not
  in the system yet it waits, and links automatically when the PO arrives;
- an invoice becomes an invoice record and the agent runs on it.
Whenever a PO or goods receipt arrives, open invoices on that PO are re-checked by the agent. Every document is
confirmed by a person first; nothing is created straight from what was read.
"""

import re
from datetime import UTC, datetime
from typing import Literal

from pydantic import Field

from app.engine.actions import ActionError, Notice, Outcome, _finish_processing
from app.engine.agent import (
    AGENT,
    USERS,
    Actor,
    add_feed,
    build_lines,
    log_audit,
    net_days,
    run_agent,
    totals,
    user_actor,
)
from app.engine.defaults import PEOPLE
from app.engine.format import DAY, fmt_money
from app.engine.models import Currency, GoodsReceipt, GRNLine, Invoice, Model, POLine, PurchaseOrder, Vendor
from app.engine.numbers import js_round, js_str, round2
from app.engine.policy import is_open
from app.engine.state import AppState, DocRecord, Extraction, VendorMeta

DocType = Literal["invoice", "po", "grn"]
DOC_TYPE_LABEL = {"invoice": "Invoice", "po": "Purchase order", "grn": "Goods receipt"}
DOC_NUMBER_LABEL = {"invoice": "Supplier invoice number", "po": "PO number", "grn": "GRN number"}
SOURCES = {
    "invoice": ["Supplier email", "Supplier portal", "Paper scan"],
    "po": ["Procurement", "ERP export"],
    "grn": ["Warehouse", "Requester confirmation"],
}
NEW_VENDOR = "__new"
CURRENCIES = ("USD", "EUR", "GBP")


class FormLine(Model):
    description: str = Field(max_length=500)
    qty: float
    unit_price: float = 0  # ignored for goods receipts


class NewVendorForm(Model):
    name: str = Field("", max_length=200)
    currency: Currency = "USD"
    email: str = Field("", max_length=320)


class DocForm(Model):
    """The review form: what the person confirms (pre-filled from what was read)."""

    type: DocType
    source: str = Field(max_length=100)
    vendor_id: str = Field("", max_length=100, description="An existing supplier id, '__new', or '' (none chosen)")
    new_vendor: NewVendorForm = NewVendorForm()
    number: str = Field("", max_length=100)
    po_no: str = Field("", max_length=100)
    date: str = Field("", max_length=10, description="yyyy-mm-dd")
    currency: Currency = "USD"
    terms: str = Field("", max_length=100)
    tax_rate: float = 0  # percent
    requester: str = Field("", max_length=200)
    received_by: str = Field("", max_length=200)
    lines: list[FormLine] = Field(default_factory=list, max_length=500)
    edited: list[str] = Field(default_factory=list, description="Fields the person changed (count as 100% sure)")


class Check(Model):
    tone: Literal["error", "warning", "ok"]
    text: str


# ---- helpers ---------------------------------------------------------------------------------------------------------

_NOISE = re.compile(r"\b(inc|ltd|llc|gmbh|bv|sa|ab|co|corp|limited|the)\b", re.A)


def _norm(s: str) -> str:
    s = re.sub(r"[.,&()]", " ", s.lower())
    return re.sub(r"\s+", " ", _NOISE.sub(" ", s)).strip()


def match_vendor(s: AppState, name: str | None) -> str:
    """An existing supplier for a name read from a document ('' when none)."""
    if not name:
        return ""
    n = _norm(name)
    if not n:
        return ""
    vendors = list(s.vendors.values())
    v = next((v for v in vendors if _norm(v.name) == n), None) or next(
        (v for v in vendors if _norm(v.name).startswith(n) or n.startswith(_norm(v.name))), None
    )
    return v.id if v else ""


def iso_today(now: float) -> str:
    return datetime.fromtimestamp(now / 1000, UTC).strftime("%Y-%m-%d")


def date_ts(iso: str) -> float:
    """Noon local time on that day (the frontend's ``new Date(`${iso}T12:00:00`)``)."""
    return datetime.strptime(iso, "%Y-%m-%d").replace(hour=12).timestamp() * 1000


def _valid_date(iso: str) -> bool:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", iso):
        return False
    try:
        date_ts(iso)
    except (ValueError, OverflowError, OSError):
        return False
    return True


def _norm_po(po: str) -> str:
    return po.strip().upper()


def grn_numbers(s: AppState, po_no: str) -> list[str]:
    """Goods receipt numbers stored under a PO (several when deliveries were added together)."""
    g = s.grns.get(po_no)
    return [x for x in (g.no if g else "").split(" + ") if x]


def form_totals(form: DocForm) -> dict[str, float]:
    acc = 0.0
    for ln in form.lines:
        acc += (ln.qty or 0) * (ln.unit_price or 0)
    subtotal = round2(acc)
    tax = round2(subtotal * ((form.tax_rate or 0) / 100))
    return {"subtotal": subtotal, "tax": tax, "total": round2(subtotal + tax)}


def _usable(form: DocForm) -> list[FormLine]:
    return [ln for ln in form.lines if ln.description.strip()]


def initial_form(s: AppState, doc: DocRecord, now: float, doc_type: str | None = None) -> DocForm:
    """Pre-fill the review form from what was read, the matched supplier and the PO already in the system."""
    t = doc_type or doc.type
    e = doc.extraction
    f = e.fields
    po_no = "" if t == "po" else _norm_po(f.po_no or "")
    po = s.pos.get(po_no) if po_no else None
    vendor_id = match_vendor(s, f.supplier) or (po.vendor_id if po else "") or (NEW_VENDOR if f.supplier else "")
    vendor = s.vendors.get(vendor_id) if vendor_id and vendor_id != NEW_VENDOR else None
    meta = s.catalog.vendor_meta.get(vendor.id) if vendor else None
    lines = [FormLine(description=ln.description, qty=ln.qty, unit_price=ln.unit_price or 0) for ln in e.lines]
    if not lines and t == "grn" and po:
        lines = [FormLine(description=ln.description, qty=ln.qty, unit_price=0) for ln in po.lines]
    if not lines:
        lines = [FormLine(description="", qty=1, unit_price=0)]
    currency = f.currency or (vendor.currency if vendor else None) or "USD"
    if f.requester and f.requester in PEOPLE:
        requester = f.requester
    elif po is not None:
        requester = po.requester
    else:
        requester = meta.requester if meta else ""
    return DocForm(
        type=t,
        source=doc.source if doc.source in SOURCES[t] else SOURCES[t][0],
        vendor_id=vendor_id,
        new_vendor=NewVendorForm(name=(f.supplier or "") if vendor_id == NEW_VENDOR else "", currency=currency),
        number=_norm_po(f.number or "") if t == "po" else (f.number or ""),
        po_no=po_no,
        date=f.date or iso_today(now),
        currency=currency,
        terms=f.terms or (meta.terms if meta else None) or "Net 30",
        tax_rate=f.tax_rate if f.tax_rate is not None else (js_round(meta.tax * 100) if meta else 0),
        requester=requester,
        received_by=f.received_by or "",
        lines=lines,
        edited=[],
    )


def form_confidence(doc: DocRecord, form: DocForm) -> int:
    """Confidence of the confirmed data: fields the person typed or changed count as 100."""
    if form.type == "invoice":
        keys = ["supplier", "number", "date", "currency", "lines", "total"]
    elif form.type == "po":
        keys = ["supplier", "number", "date", "lines"]
    else:
        keys = ["number", "poNo", "date", "lines"]
    fc = doc.extraction.field_confidence
    vals = [
        100 if (k in form.edited or (("lines" if k == "total" else k) in form.edited) or k not in fc) else fc[k]
        for k in keys
    ]
    return max(40, js_round(sum(vals) / len(vals)))


# ---- checks ----------------------------------------------------------------------------------------------------------


def check_form(s: AppState, doc: DocRecord, form: DocForm) -> list[Check]:
    """Live checks for the review screen. Errors block confirming; warnings explain what the agent will do."""
    out: list[Check] = []

    def err(text: str) -> None:
        out.append(Check(tone="error", text=text))

    def warn(text: str) -> None:
        out.append(Check(tone="warning", text=text))

    def ok(text: str) -> None:
        out.append(Check(tone="ok", text=text))

    def vname(vid: str) -> str:
        v = s.vendors.get(vid)
        return v.name if v else "undefined"

    number = _norm_po(form.number) if form.type == "po" else form.number.strip()
    po_no = number if form.type == "po" else _norm_po(form.po_no)
    po = s.pos.get(po_no) if po_no else None
    lines = _usable(form)
    vendor_name = form.new_vendor.name.strip() if form.vendor_id == NEW_VENDOR else vname(form.vendor_id)

    if not number:
        err(f"Enter the {DOC_NUMBER_LABEL[form.type].lower()}.")
    if not _valid_date(form.date):
        err("Enter a valid date.")
    if not lines:
        err("Add at least one line item.")
    if any(not (ln.qty > 0) for ln in lines):
        err("Every line needs a quantity above 0.")
    if form.type != "grn" and any(not (ln.unit_price >= 0) for ln in lines):
        err("Unit prices cannot be negative.")
    if form.type != "grn" and not form.vendor_id:
        err("Choose the supplier.")
    if form.vendor_id == NEW_VENDOR:
        if not form.new_vendor.name.strip():
            err("Enter the new supplier’s name.")
        elif existing := match_vendor(s, form.new_vendor.name):
            warn(
                f"A supplier called {s.vendors[existing].name} already exists: choose it instead of creating a new one."
            )
        else:
            ok(f'New supplier "{form.new_vendor.name.strip()}" will be created.')

    not_on_po = [ln for ln in lines if not any(p.description == ln.description.strip() for p in po.lines)] if po else []

    def open_on_po(p: str) -> list[Invoice]:
        return [i for i in s.invoices.values() if i.po_no == p and is_open(i) and not i.approval]

    def not_on_po_warnings() -> None:
        for ln in not_on_po:
            warn(f'"{ln.description.strip()}" is not a line on {po_no} (descriptions must match the PO exactly).')

    if form.type == "invoice":
        if not po_no:
            warn("No PO number: the agent will flag Missing PO and ask the requester for one.")
        elif not po:
            warn(
                f"{po_no} is not in the system yet: the agent will flag Missing PO. Upload the PO later and this "
                "invoice is re-checked automatically."
            )
        else:
            if form.vendor_id and form.vendor_id != NEW_VENDOR and po.vendor_id != form.vendor_id:
                warn(f"{po_no} belongs to {vname(po.vendor_id)}, not {vendor_name}.")
            else:
                ok(f"{po_no} found (requester {po.requester}).")
            grns = grn_numbers(s, po_no)
            if grns:
                ok(f"Goods receipt {' + '.join(grns)} found: the agent can run the full 3-way match.")
            else:
                warn(f"No goods receipt for {po_no} yet: the agent will flag Missing GRN until one is uploaded.")
            not_on_po_warnings()
        dup = next(
            (
                i
                for i in s.invoices.values()
                if i.vendor_id == form.vendor_id and i.vendor_ref == number and i.status != "Rejected"
            ),
            None,
        )
        if dup and number:
            warn(f"{number} is already in the system as {dup.id}: the agent will hold it as a likely duplicate.")
        read = doc.extraction.fields.total
        t = form_totals(form)
        if read is not None and abs(read - t["total"]) > 0.01:
            warn(
                f"The line items add up to {fmt_money(t['total'], form.currency)}, but the document total reads "
                f"{fmt_money(read, form.currency)}. Check quantities, prices and the tax rate."
            )
        v = s.vendors.get(form.vendor_id)
        if v and v.currency != form.currency:
            warn(f"{v.name} normally invoices in {v.currency}, this invoice is in {form.currency}.")

    if form.type == "po" and number:
        if number in s.pos:
            err(f"{number} already exists in the system.")
        else:
            waiting = grn_numbers(s, number)
            if waiting:
                ok(f"Goods receipt {' + '.join(waiting)} is waiting for this PO: it will be linked.")
            inv = open_on_po(number)
            if inv:
                ids = ", ".join(i.id for i in inv)
                ok(
                    f"{ids} refer{'s' if len(inv) == 1 else ''} to this PO: the agent will re-check "
                    f"{'it' if len(inv) == 1 else 'them'}."
                )

    if form.type == "grn":
        if not po_no:
            err("Enter the PO number this goods receipt belongs to.")
        else:
            if number and number in grn_numbers(s, po_no):
                err(f"{number} is already recorded against {po_no}.")
            elif number and any(number in g.no.split(" + ") for g in s.grns.values()):
                err(f"{number} is already recorded against another PO.")
            if not po:
                warn(
                    f"{po_no} is not in the system yet: the goods receipt will wait and link automatically when the "
                    "PO is uploaded."
                )
            else:
                ok(f"{po_no} found ({vname(po.vendor_id)}).")
                if form.vendor_id and form.vendor_id != NEW_VENDOR and form.vendor_id != po.vendor_id:
                    warn(f"{po_no} belongs to {vname(po.vendor_id)}, not {vendor_name}.")
                not_on_po_warnings()
                for ln in lines:
                    p = next((x for x in po.lines if x.description == ln.description.strip()), None)
                    if p and ln.qty > p.qty:
                        warn(
                            f'More "{ln.description.strip()}" received ({js_str(ln.qty)}) than ordered '
                            f"({js_str(p.qty)})."
                        )
            prev = grn_numbers(s, po_no)
            if prev:
                ok(
                    f"{po_no} already has {' + '.join(prev)}: received quantities will be added together "
                    "(partial delivery)."
                )
            inv = open_on_po(po_no)
            if inv and po:
                ok(f"{', '.join(i.id for i in inv)} on {po_no} will be re-checked by the agent.")
    return out


# ---- confirm ---------------------------------------------------------------------------------------------------------


def _ensure_vendor(s: AppState, form: DocForm, doc: DocRecord, actor: Actor, now: float) -> str | None:
    if form.vendor_id != NEW_VENDOR:
        return form.vendor_id or None
    name = form.new_vendor.name.strip()
    vid = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", name.lower())) or "supplier"
    k = 2
    while vid in s.vendors:
        vid = f"{vid}-{k}"
        k += 1
    currency = form.new_vendor.currency if form.new_vendor.currency in CURRENCIES else form.currency
    s.vendors[vid] = Vendor(
        id=vid,
        name=name,
        currency=currency,
        contact="Accounts Receivable team",
        email=form.new_vendor.email.strip(),
        country="",
        address="",
        ref_prefix="",
    )
    s.catalog.vendor_meta[vid] = VendorMeta(
        tax=(form.tax_rate or 0) / 100, terms=form.terms or "Net 30", requester=form.requester or "Sophie Martin"
    )
    log_audit(s, doc.id, actor, "Supplier created", f"{name} ({currency}) added from {doc.file_name}", now)
    return vid


def recheck_invoices_for_po(s: AppState, po_no: str, what: str, actor: Actor, now: float) -> list[str]:
    """Re-run the agent on the open invoices of a PO after a PO or goods receipt arrived."""
    ids: list[str] = []
    for k, inv in enumerate(list(s.invoices.values())):
        if inv.po_no != po_no or inv.status == "Processing" or not is_open(inv) or inv.approval:
            continue
        if inv.status == "On hold" and inv.held_by and inv.held_by != "Agent":
            continue
        before = inv.exception_type or inv.status
        inv.awaiting_reply = False
        inv.human_locked = False
        inv.manual_review = False
        for t in s.threads:
            if t.invoice_id == inv.id and t.status not in ("Closed", "Replied"):
                t.status = "Closed"
        log_audit(
            s, inv.id, actor, f"{what} linked", f"Uploaded document linked to {po_no}; 3-way match re-run", now + k
        )
        run_agent(s, inv, now + k + 1, reason=f"{what} uploaded")
        if inv.status == "Matched":
            after = "Matched · auto-approved" if inv.approval == "auto" else "Matched"
        else:
            after = inv.exception_type or inv.status
        add_feed(
            s,
            "resolve" if inv.status == "Matched" else "process",
            f"Re-checked {inv.id} after {what} arrived: {before} → {after}",
            inv.id,
            "Agent",
            now + k + 1,
        )
        ids.append(inv.id)
    return ids


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def confirm_document_draft(s: AppState, doc: DocRecord, form: DocForm, actor: Actor, now: float) -> dict:
    """Create the record a confirmed document stands for. Invoices are created as Processing (see confirm_document).

    The document is known to be awaiting review and the form to pass check_form (confirm_document checks both).
    """
    vendor_id = _ensure_vendor(s, form, doc, actor, now)
    lines = [
        {"description": ln.description.strip(), "qty": ln.qty, "unit_price": ln.unit_price or 0} for ln in _usable(form)
    ]
    number = _norm_po(form.number) if form.type == "po" else form.number.strip()
    po_no = number if form.type == "po" else _norm_po(form.po_no)
    ts = date_ts(form.date)
    first = actor.name.split(" ")[0]

    doc.type = form.type
    doc.source = form.source
    doc.number = number
    doc.po_no = po_no or None
    doc.vendor_id = vendor_id
    doc.confirmed_by = actor.name
    doc.confirmed_at = now
    doc.note = None

    rechecked: list[str] = []
    summary = ""
    invoice_id = None

    if form.type == "po":
        meta = s.catalog.vendor_meta.get(vendor_id)
        s.pos[number] = PurchaseOrder(
            no=number,
            vendor_id=vendor_id,
            requester=form.requester or (meta.requester if meta else "") or "Unknown requester",
            created_at=ts,
            lines=[POLine(**ln) for ln in lines],
        )
        doc.status = "linked"
        doc.record_ref = number
        log_audit(
            s,
            doc.id,
            actor,
            f"{number} created from upload",
            f"{_plural(len(lines), 'line')}, requester {s.pos[number].requester}; source: {form.source}",
            now,
        )
        vendor = s.vendors.get(vendor_id)
        add_feed(
            s, "receive", f"{first} uploaded {number} ({vendor.name if vendor else 'undefined'})", None, actor.name, now
        )
        for d in s.documents:  # goods receipts that were waiting for this PO
            if d.type == "grn" and d.status == "waiting" and d.po_no == number:
                d.status = "linked"
                d.note = None
                log_audit(
                    s,
                    d.id,
                    AGENT,
                    f"Linked to {number}",
                    f"The PO arrived ({doc.id}); goods receipt {d.number} is now linked",
                    now + 1,
                )
        rechecked = recheck_invoices_for_po(s, number, number, AGENT, now + 2)
        linked = grn_numbers(s, number)
        summary = f"{number} saved" + (f" and linked to {' + '.join(linked)}" if linked else "")

    if form.type == "grn":
        prev = s.grns.get(po_no)
        if prev:
            for ln in lines:
                m = next((x for x in prev.lines if x.description == ln["description"]), None)
                if m:
                    m.qty_received += ln["qty"]
                else:
                    prev.lines.append(GRNLine(description=ln["description"], qty_received=ln["qty"]))
            prev.no = f"{prev.no} + {number}"
            prev.received_at = max(prev.received_at, ts)
        else:
            s.grns[po_no] = GoodsReceipt(
                no=number,
                po_no=po_no,
                received_at=ts,
                posted_by=f"{form.received_by or form.source} · uploaded by {actor.name}",
                lines=[GRNLine(description=ln["description"], qty_received=ln["qty"]) for ln in lines],
            )
        po_exists = po_no in s.pos
        doc.status = "linked" if po_exists else "waiting"
        doc.record_ref = number
        doc.note = None if po_exists else f"Waiting for {po_no}"
        reason = (
            f"Goods receipt against {po_no}{' (added to the earlier delivery)' if prev else ''}; source: {form.source}"
            f"{f', received by {form.received_by}' if form.received_by else ''}"
            f"{'' if po_exists else f'; {po_no} not in the system yet, waiting'}"
        )
        log_audit(s, doc.id, actor, f"{number} recorded from upload", reason, now)
        add_feed(s, "receive", f"{first} uploaded goods receipt {number} for {po_no}", None, actor.name, now)
        if po_exists:
            rechecked = recheck_invoices_for_po(s, po_no, number, AGENT, now + 1)
        summary = f"{number} linked to {po_no}" if po_exists else f"{number} saved, waiting for {po_no}"

    if form.type == "invoice":
        invoice_id = f"INV-{s.counters.invoice}"
        s.counters.invoice += 1
        vendor = s.vendors[vendor_id]
        meta = s.catalog.vendor_meta.get(vendor_id)
        po = s.pos.get(po_no) if po_no else None
        inv_lines = build_lines(invoice_id, [[ln["description"], ln["qty"], ln["unit_price"]] for ln in lines])
        tax_rate = (form.tax_rate or 0) / 100
        t = totals(inv_lines, tax_rate)
        inv = Invoice(
            id=invoice_id,
            vendor_id=vendor_id,
            vendor_ref=number,
            currency=form.currency,
            invoice_date=ts,
            received_at=now,
            due_date=ts + net_days(form.terms) * DAY,
            terms=form.terms or (meta.terms if meta else "") or "Net 30",
            po_no=po_no or None,
            requester=form.requester
            or (po.requester if po else "")
            or (meta.requester if meta else "")
            or "Sophie Martin",
            lines=inv_lines,
            tax_rate=tax_rate,
            **t,
            extraction_confidence=form_confidence(doc, form),
            status="Processing",
            milestones={"received": now},
        )
        s.invoices[invoice_id] = inv
        doc.status = "linked"
        doc.record_ref = invoice_id
        n = len(form.edited)
        edits = f"; {_plural(n, 'field')} corrected by {first}" if n else ""
        log_audit(
            s,
            doc.id,
            actor,
            f"{invoice_id} created from upload",
            f"Invoice {number} from {vendor.name}; source: {form.source}{edits}",
            now,
        )
        log_audit(
            s,
            invoice_id,
            actor,
            "Invoice uploaded",
            f"{doc.file_name} uploaded by {actor.name} ({actor.role}) (source: {form.source}); fields reviewed and "
            f"confirmed{edits}",
            now,
        )
        add_feed(
            s,
            "receive",
            f"{first} uploaded {invoice_id} from {vendor.name} ({fmt_money(t['total'], form.currency)})",
            invoice_id,
            actor.name,
            now,
        )
        summary = f"{invoice_id} created: the agent is processing it"

    return {"invoiceId": invoice_id, "rechecked": rechecked, "summary": summary}


def _document(s: AppState, doc_id: str) -> DocRecord:
    doc = next((d for d in s.documents if d.id == doc_id), None)
    if doc is None:
        raise ActionError(404, f"{doc_id} not found")
    return doc


def confirm_document(s: AppState, doc_id: str, form: DocForm, role: str, now: float) -> Outcome:
    """Confirm a reviewed document: create its record; for an invoice, the agent reads and decides at once."""
    if role == "requester":
        raise ActionError(403, "Requesters cannot add documents")
    doc = _document(s, doc_id)
    if doc.status != "needs_review":
        raise ActionError(409, f"{doc_id} is already {'discarded' if doc.status == 'discarded' else 'confirmed'}")
    first_error = next((c for c in check_form(s, doc, form) if c.tone == "error"), None)
    if first_error:
        raise ActionError(422, first_error.text)
    actor = user_actor(role)
    r = confirm_document_draft(s, doc, form, actor, now)
    extra = {"rechecked": r["rechecked"], "summary": r["summary"], "invoiceId": r["invoiceId"]}
    if r["invoiceId"]:
        inv = s.invoices[r["invoiceId"]]
        source = "the uploaded file" if form.type == "invoice" else "upload"
        inv.milestones["extracted"] = now
        log_audit(
            s,
            inv.id,
            AGENT,
            f"Extracted {len(inv.lines)} line items",
            f"Fields read from {source} and confirmed by {USERS[role]['first']}; "
            f"confidence {js_str(inv.extraction_confidence)}%",
            now,
        )
        return Outcome("invoice", _finish_processing(s, inv, now), extra)

    def outcome(i: str) -> str:
        inv = s.invoices[i]
        if inv.status == "Matched":
            return "matched · auto-approved" if inv.approval == "auto" else "matched"
        return inv.exception_type or inv.status

    re_ids = r["rechecked"]
    message = f"Agent re-checked {' · '.join(f'{i}: {outcome(i)}' for i in re_ids)}" if re_ids else None
    return Outcome(form.type, Notice("success", r["summary"], message), extra)


def new_doc_record(
    s: AppState,
    *,
    file_id: str,
    file_name: str,
    mime: str,
    size: int,
    extraction: Extraction,
    role: str,
    now: float,
    doc_type: str | None = None,
) -> DocRecord:
    """Record an uploaded file as a document awaiting review (store.ts addUploadedDocument)."""
    actor = user_actor(role)
    t = doc_type or extraction.detected_type or "invoice"
    doc = DocRecord(
        id=f"DOC-{s.counters.doc:04d}",
        type=t,
        file_id=file_id,
        file_name=file_name,
        mime=mime,
        size=size,
        source=SOURCES[t][0],
        uploaded_by=actor.name,
        uploaded_at=now,
        status="needs_review",
        extraction=extraction,
    )
    s.counters.doc += 1
    s.documents.insert(0, doc)
    detected = ", detected automatically" if extraction.detected_type else ""
    how = (
        f"read automatically, confidence {js_str(extraction.confidence)}%"
        if extraction.ok
        else "could not be read automatically"
    )
    log_audit(s, doc.id, actor, "Document uploaded", f"{file_name} ({DOC_TYPE_LABEL[t].lower()}{detected}); {how}", now)
    return doc


def discard_document(s: AppState, doc_id: str, role: str, now: float, reason: str = "") -> Outcome:
    if role == "requester":
        raise ActionError(403, "Requesters cannot discard documents")
    doc = _document(s, doc_id)
    if doc.status != "needs_review":
        raise ActionError(409, f"{doc_id} is already {doc.status}")
    reason = reason.strip()
    doc.status = "discarded"
    doc.note = reason or None
    log_audit(s, doc.id, user_actor(role), "Document discarded", reason or "No reason given", now)
    return Outcome("discarded", Notice("info", f"{doc.id} discarded", doc.file_name))
