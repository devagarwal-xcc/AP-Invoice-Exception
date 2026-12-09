"""Uploaded-document logic: validate a reviewed form, then turn a confirmed document into a PO, goods
receipt or invoice, link them by PO number and re-run the agent on invoices that were waiting.
Port of frontend/src/store/documents.ts (parity-tested against it)."""
import re
from datetime import datetime, timezone
from typing import Any

from .actions import ActionError
from .agent import AGENT, add_feed, is_locked, log_audit, notify, run_agent
from .fmt import DAY, fmt_money, js_round, round2

Dict = dict[str, Any]
NEW_VENDOR = "__new__"
DOC_TYPE_LABEL = {"invoice": "Invoice", "po": "Purchase order", "grn": "Goods receipt"}
DOC_NUMBER_LABEL = {"invoice": "Invoice number", "po": "PO number", "grn": "GRN number"}


def _norm_po(p: str) -> str:
    return p.strip().upper()


def _norm(x: str) -> str:
    return x.strip().lower()


def parse_day(d: str, now: float) -> float:
    if not d:
        return now
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
        raise ActionError(422, f"'{d}' is not a valid date (use yyyy-mm-dd)")
    try:
        return datetime.fromisoformat(f"{d}T12:00:00+00:00").astimezone(timezone.utc).timestamp() * 1000
    except ValueError:
        raise ActionError(422, f"'{d}' is not a valid date")


def net_days(terms: str) -> int:
    m = re.search(r"Net (\d+)", terms)
    return int(m[1]) if m else 30


def form_totals(form: Dict) -> Dict:
    subtotal = js_round(sum((l["qty"] or 0) * (l["unitPrice"] or 0) for l in form["lines"]) * 100) / 100
    rate = form["taxRate"]
    tax = js_round(subtotal * rate) / 100
    return {"subtotal": subtotal, "tax": tax, "total": js_round((subtotal + tax) * 100) / 100}


def check_form(s: Dict, doc: Dict, form: Dict, now: float) -> list[Dict]:
    out: list[Dict] = []
    err = lambda t: out.append({"tone": "error", "text": t})
    warn = lambda t: out.append({"tone": "warning", "text": t})
    ok = lambda t: out.append({"tone": "ok", "text": t})
    typ = form["type"]
    po = s["pos"].get(_norm_po(form["poNo"])) if typ != "po" and form["poNo"].strip() else None
    number = form["number"].strip()
    if not number:
        err(f"Enter the {DOC_NUMBER_LABEL[typ].lower()}.")
    if form["vendorId"] == NEW_VENDOR:
        if not form["newVendor"]["name"].strip():
            err("Enter the new supplier name.")
    elif not form["vendorId"] and typ != "grn" and not po:
        err("Choose the supplier.")
    if typ == "po":
        if number and _norm_po(number) in s["pos"]:
            err(f"{_norm_po(number)} already exists.")
        if not form["requester"]:
            err("Choose the requester.")
    if typ == "grn" and not form["poNo"].strip():
        err("Enter the PO number so the receipt can be linked.")
    lines = form["lines"]
    if not lines or all(not l["description"].strip() for l in lines):
        err("Add at least one line item.")
    for i, l in enumerate(lines):
        if not l["description"].strip() and len(lines) > 1:
            err(f"Line {i + 1} has no description.")
        if not (l["qty"] > 0):
            err(f"Line {i + 1}: quantity must be above zero.")
        if typ != "grn" and not (l["unitPrice"] >= 0):
            err(f"Line {i + 1}: enter the unit price.")

    if not any(c["tone"] == "error" for c in out):
        if typ == "invoice":
            v_id = (form["vendorId"] or (po or {}).get("vendorId")) if form["vendorId"] != NEW_VENDOR else ""
            vendor_name = s["vendors"].get(v_id, {}).get("name") if v_id else None
            if vendor_name and any(i["vendorId"] == v_id and _norm(i["vendorRef"]) == _norm(number) for i in s["invoices"].values()):
                warn(f"{vendor_name} already has an invoice numbered {number}. The agent will check for a duplicate.")
            if form["poNo"].strip() and not po:
                warn(f"{_norm_po(form['poNo'])} is not in the system yet: the invoice will be flagged \"Missing PO\" until it is uploaded.")
            elif po and po["no"] not in s["grns"]:
                warn(f"No goods receipt for {po['no']} yet: the invoice will be flagged \"Missing GRN\".")
            if not form["poNo"].strip():
                warn('No PO number: the invoice will be flagged "Missing PO".')
            if po and v_id and po["vendorId"] != v_id:
                warn(f"{po['no']} belongs to {s['vendors'].get(po['vendorId'], {}).get('name')}, not this supplier.")
            t = form_totals(form)
            said = doc["extraction"]["fields"].get("total")
            if said is not None and abs(said - t["total"]) > 0.01:
                warn(f"Lines add up to {fmt_money(t['total'], form['currency'])} but the document says {fmt_money(said, form['currency'])}.")
        if typ == "grn":
            if _norm_po(form["poNo"]) not in s["pos"]:
                warn(f"{_norm_po(form['poNo'])} is not in the system yet: this receipt will wait and link when the PO is uploaded.")
            else:
                ok(f"Links to {_norm_po(form['poNo'])}.")
        if parse_day(form["date"], now) > now + DAY:
            warn("The date is in the future.")
        if not any(c["tone"] == "warning" for c in out):
            ok("Everything needed is filled in and consistent.")
    return out


def _recheck(s: Dict, po_no: str, reason: str, now: float) -> None:
    for inv in list(s["invoices"].values()):
        if inv.get("poNo") != po_no or is_locked(inv, now):
            continue
        run_agent(s, inv, now, reason=reason)
        add_feed(s, "process", f"Re-checked {inv['id']} after {reason.lower()}", inv["id"], "Agent", now)


def _doc(s: Dict, doc_id: str) -> Dict | None:
    return next((d for d in s["documents"] if d["id"] == doc_id), None)


def confirm_document(ctx: Dict, doc_id: str, form: Dict, now: float) -> Dict:
    from .actions import toast

    s, actor = ctx["s"], ctx["actor"]
    doc = _doc(s, doc_id)
    if not doc:
        raise ActionError(404, f"Document {doc_id} not found")
    if doc["status"] != "needs_review":
        raise ActionError(409, f"{doc_id} is already {doc['status'].replace('_', ' ')}")
    errors = [c["text"] for c in check_form(s, doc, form, now) if c["tone"] == "error"]
    if errors:
        raise ActionError(422, " ".join(errors))
    typ = form["type"]
    number = form["number"].strip()
    po_no = _norm_po(form["poNo"]) if form["poNo"].strip() else None
    date = parse_day(form["date"], now)

    vendor_id = form["vendorId"]
    if vendor_id == NEW_VENDOR:
        name = form["newVendor"]["name"].strip()
        vendor_id = re.sub(r"[^a-z0-9]+", "", name.lower())[:16] or f"v{len(s['vendors']) + 1}"
        while vendor_id in s["vendors"]:
            vendor_id += "2"
        prefix = re.sub(r"[^A-Za-z]", "", name)[:3].upper() or "SUP"
        s["vendors"][vendor_id] = {"id": vendor_id, "name": name, "currency": form["newVendor"]["currency"], "contact": name, "email": form["newVendor"]["email"].strip(), "country": "", "address": "", "refPrefix": f"{prefix}-"}
        s["catalog"]["vendorMeta"][vendor_id] = {"tax": form["taxRate"] / 100, "terms": form["terms"] or "Net 30", "requester": form["requester"]}
    po = s["pos"].get(po_no) if po_no else None
    if not vendor_id and po:
        vendor_id = po["vendorId"]

    doc.update(confirmedBy=actor["name"], confirmedAt=now, source=form["source"], type=typ, number=number, poNo=number.upper() if typ == "po" else po_no)
    if vendor_id:
        doc["vendorId"] = vendor_id
    else:
        doc.pop("vendorId", None)
    ex = doc["extraction"]
    edited = f"; corrected: {', '.join(form['edited'])}" if form["edited"] else ""
    read = f" · read at {ex['confidence']}% confidence" if ex["ok"] else " · entered by hand"
    log_audit(s, doc["id"], actor, f"{DOC_TYPE_LABEL[typ]} reviewed and confirmed", f"{number}{read}{edited}", now)
    first = actor["name"].split(" ")[0]

    if typ == "po":
        no = number.upper()
        s["pos"][no] = {"no": no, "vendorId": vendor_id, "requester": form["requester"], "createdAt": date,
                        "lines": [{"description": l["description"].strip(), "qty": l["qty"], "unitPrice": l["unitPrice"]} for l in form["lines"]]}
        doc.update(status="linked", recordRef=no, poNo=no)
        for d in s["documents"]:
            if d["status"] == "waiting" and d.get("poNo") == no:
                d["status"] = "linked"
                d.pop("note", None)
                log_audit(s, d["id"], AGENT, f"Linked to {no}", f"{no} was uploaded as {doc['id']}", now)
        add_feed(s, "process", f"{first} added {no} ({s['vendors'].get(vendor_id, {}).get('name')})", None, actor["name"], now)
        _recheck(s, no, f"{no} uploaded", now)
        toast(ctx, "success", f"{no} saved", "Linked to any goods receipts and invoices waiting for it")
        return {"ok": True}

    if typ == "grn":
        gl = [{"description": l["description"].strip(), "qtyReceived": l["qty"]} for l in form["lines"]]
        existing = s["grns"].get(po_no)
        if existing:
            existing["no"] = f"{existing['no']} + {number}"
            for l in gl:
                hit = next((x for x in existing["lines"] if _norm(x["description"]) == _norm(l["description"])), None)
                if hit:
                    hit["qtyReceived"] += l["qtyReceived"]
                else:
                    existing["lines"].append(l)
            existing["receivedAt"] = date
        else:
            s["grns"][po_no] = {"no": number, "poNo": po_no, "receivedAt": date, "postedBy": form["receivedBy"].strip() or actor["name"], "lines": gl}
        doc["recordRef"] = number
        if po_no in s["pos"]:
            doc["status"] = "linked"
            _recheck(s, po_no, f"Goods receipt {number} posted", now)
            toast(ctx, "success", f"{number} linked to {po_no}", "Invoices on this PO were re-checked")
        else:
            doc.update(status="waiting", note=f"Waiting for {po_no}")
            toast(ctx, "info", f"{number} saved", f"{po_no} is not in the system yet; it will link when uploaded")
        add_feed(s, "process", f"{first} added goods receipt {number} for {po_no}", None, actor["name"], now)
        return {"ok": True}

    # Invoice
    n = s["counters"]["invoice"]
    s["counters"]["invoice"] = n + 1
    inv_id = f"INV-{n}"
    v = s["vendors"][vendor_id]
    rate = form["taxRate"] / 100
    lines = [{"id": f"{inv_id}-L{i + 1}", "description": l["description"].strip(), "qty": l["qty"], "unitPrice": l["unitPrice"]} for i, l in enumerate(x for x in form["lines"] if x["description"].strip())]
    subtotal = round2(sum(l["qty"] * l["unitPrice"] for l in lines))
    tax = round2(subtotal * rate)
    total = round2(subtotal + tax)
    inv = {
        "id": inv_id, "vendorId": vendor_id, "vendorRef": number, "currency": form["currency"], "invoiceDate": date, "receivedAt": now,
        "dueDate": date + net_days(form["terms"]) * DAY, "terms": form["terms"], "poNo": po_no,
        "requester": form["requester"] or (po or {}).get("requester") or s["catalog"]["vendorMeta"].get(vendor_id, {}).get("requester", ""),
        "lines": lines, "taxRate": rate, "subtotal": subtotal, "tax": tax, "total": total,
        "extractionConfidence": ex["confidence"] if ex["ok"] else 100, "status": "Processing", "approval": None, "exceptionType": None,
        "hadException": False, "escalated": False, "awaitingReply": False, "manualReview": False, "humanLocked": False, "draft": None, "cls": None,
        "milestones": {"received": doc["uploadedAt"]},
    }
    s["invoices"][inv_id] = inv
    doc.update(status="linked", recordRef=inv_id)
    log_audit(s, inv_id, AGENT, "Invoice received", f"Uploaded as {doc['id']} ({doc['fileName']}) by {doc['uploadedBy']}; confirmed by {actor['name']}", now - 1)
    add_feed(s, "receive", f"Received {inv_id} from {v['name']} ({fmt_money(total, inv['currency'])})", inv_id, "Agent", now)
    run_agent(s, inv, now)
    if inv["status"] in ("Exception", "On hold"):
        notify(s, "rules", f"{inv_id}: {inv['exceptionType']}", (inv.get("cls") or {}).get("diagnosis") or "", f"/invoice/{inv_id}", now)
    matched = inv["status"] == "Matched"
    toast(ctx, "success" if matched else "warning", f"{inv_id}: {'matched' if matched else inv['exceptionType']}", (inv.get("cls") or {}).get("diagnosis"))
    return {"ok": True, "invoiceId": inv_id}


def discard_document(ctx: Dict, doc_id: str, reason: str, now: float) -> None:
    from .actions import toast

    doc = _doc(ctx["s"], doc_id)
    if not doc:
        raise ActionError(404, f"Document {doc_id} not found")
    if doc["status"] == "discarded":
        raise ActionError(409, f"{doc_id} is already discarded")
    doc["status"] = "discarded"
    if reason:
        doc["note"] = reason
    else:
        doc.pop("note", None)
    log_audit(ctx["s"], doc_id, ctx["actor"], "Document discarded", reason or "No reason given", now)
    toast(ctx, "info", "Document discarded")


def register_upload(ctx: Dict, doc_id: str, info: Dict, type_: str, extraction: Dict, duplicate_of: str | None, now: float) -> Dict:
    """Add the uploaded file to the workspace's review list (what the browser used to do after upload)."""
    from .actions import toast

    s = ctx["s"]
    rec = {"id": doc_id, "type": type_, "status": "needs_review", "fileName": info["fileName"], "mime": info["mime"], "size": info["size"], "sha256": info["sha256"],
           "uploadedBy": ctx["actor"]["name"], "uploadedAt": now, "extraction": extraction}
    s["documents"].insert(0, rec)
    dup = f" · identical file already uploaded as {duplicate_of}" if duplicate_of else ""
    log_audit(s, doc_id, ctx["actor"], "Document uploaded", f"{info['fileName']}{dup}", now)
    if duplicate_of:
        toast(ctx, "warning", "Duplicate file", f"{info['fileName']} is identical to {duplicate_of}")
    return rec
