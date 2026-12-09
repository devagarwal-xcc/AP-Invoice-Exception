"""AP exception agent rules: deterministic, no LLM, no network. Port of frontend/src/agent/engine.ts
(parity-tested against it). Works on plain dicts shaped like the web app's records.
The agent can only PROPOSE, HOLD or ESCALATE. It never pays."""
import math
import re
from typing import Any

from .fmt import DAY, HOUR, fmt_date, fmt_money, fmt_num, fmt_pct, fmt_unit, round2, to_usd

EPS = 1e-9
Dict = dict[str, Any]

PEOPLE: dict[str, Dict] = {
    "Sophie Martin": {"name": "Sophie Martin", "department": "Operations", "email": "sophie.martin@northwind-mfg.com"},
    "Marcus Lee": {"name": "Marcus Lee", "department": "Facilities", "email": "marcus.lee@northwind-mfg.com"},
    "Elena Rossi": {"name": "Elena Rossi", "department": "Procurement", "email": "elena.rossi@northwind-mfg.com"},
    "James Carter": {"name": "James Carter", "department": "Engineering", "email": "james.carter@northwind-mfg.com"},
}


def three_way_match(invoice: Dict, po: Dict | None, grn: Dict | None, settings: Dict) -> list[Dict]:
    out = []
    for l in invoice["lines"]:
        pl = next((x for x in po["lines"] if x["description"] == l["description"]), None) if po else None
        gl = next((x for x in grn["lines"] if x["description"] == l["description"]), None) if grn else None
        price_po = pl["unitPrice"] if pl else None
        qty_po = pl["qty"] if pl else None
        qty_grn = (gl["qtyReceived"] if gl else 0) if (po and grn) else None

        pct = amt = None
        usd = 0.0
        price_ok = True
        if price_po is not None:
            if price_po:
                pct = (l["unitPrice"] - price_po) / price_po * 100
            else:
                pct = math.inf if l["unitPrice"] > price_po else 0.0
            amt = round2((l["unitPrice"] - price_po) * l["qty"])
            usd = to_usd(abs(amt), invoice["currency"])
            # A line passes if it is within EITHER the % tolerance OR the fixed amount tolerance.
            price_ok = abs(pct) <= settings["priceTolPct"] + EPS or usd <= settings["priceTolAmt"] + EPS

        qty_var = None
        qty_ok = True
        if qty_grn is not None:
            qty_var = l["qty"] - qty_grn
            p = (0 if qty_var == 0 else 100) if qty_grn == 0 else abs(qty_var) / qty_grn * 100
            qty_ok = qty_var == 0 or p <= settings["qtyTolPct"] + EPS
            if qty_po is not None and l["qty"] > qty_po * (1 + settings["qtyTolPct"] / 100) + EPS:
                qty_ok = False

        if not po or not pl:
            status = "no_po"
        elif not grn:
            status = "no_grn"
        elif not price_ok and not qty_ok:
            status = "price_qty"
        elif not price_ok:
            status = "price"
        elif not qty_ok:
            status = "qty"
        else:
            status = "match"
        within = status == "match" and pct is not None and abs(pct) > EPS
        out.append(
            {
                "lineId": l["id"], "description": l["description"], "qtyPO": qty_po, "qtyGRN": qty_grn, "qtyInv": l["qty"],
                "pricePO": price_po, "priceInv": l["unitPrice"], "priceVariancePct": pct, "priceVarianceAmt": amt,
                "priceVarianceUSD": usd, "qtyVariance": qty_var, "priceOk": price_ok, "qtyOk": qty_ok,
                "withinTolerance": within, "status": status,
            }
        )
    return out


def detect_duplicate(invoice: Dict, all_invoices: list[Dict], settings: Dict) -> Dict:
    cands = [
        o for o in all_invoices
        if o["id"] != invoice["id"] and o["vendorId"] == invoice["vendorId"] and o["receivedAt"] < invoice["receivedAt"]
        and o["status"] not in ("Rejected", "Processing")
    ]
    same_ref = next((o for o in cands if o["vendorRef"] == invoice["vendorRef"]), None)
    amount_eq = lambda o: abs(o["total"] - invoice["total"]) < 0.005
    days_apart = lambda o: abs(o["invoiceDate"] - invoice["invoiceDate"]) / DAY
    sens = settings["dupSensitivity"]
    if same_ref:
        return {"isDuplicate": True, "matchOf": same_ref["id"], "confidence": 95, "basis": f"same vendor and same supplier invoice number ({invoice['vendorRef']})"}
    if sens in ("Medium", "High"):
        m = next((o for o in cands if amount_eq(o) and days_apart(o) <= 3 + EPS), None)
        if m:
            d = days_apart(m)
            when = "same invoice date" if d < 0.5 else f"invoice dates {js_round_int(d)} day(s) apart"
            return {"isDuplicate": True, "matchOf": m["id"], "confidence": 78, "basis": f"same vendor, same amount {fmt_money(invoice['total'], invoice['currency'])}, {when}"}
    if sens == "High":
        m = next((o for o in cands if abs(o["total"] - invoice["total"]) / o["total"] <= 0.01 + EPS and days_apart(o) <= 7 + EPS), None)
        if m:
            diff = (invoice["total"] - m["total"]) / m["total"] * 100
            return {"isDuplicate": True, "matchOf": m["id"], "confidence": 52, "basis": f"fuzzy match: same vendor, amount within 1% ({fmt_pct(diff, 2)}), invoice dates {js_round_int(days_apart(m))} days apart"}
    return {"isDuplicate": False, "confidence": 0}


def js_round_int(x: float) -> int:
    return math.floor(x + 0.5)


def render_template(text: str, fields: dict[str, str]) -> str:
    return re.sub(r"\{\{\s*([a-z_]+)\s*\}\}", lambda m: fields[m[1]] if m[1] in fields else m[0], text)


def merge_fields(invoice: Dict, vendor: Dict, lines: list[Dict], extra: dict[str, str] | None = None) -> dict[str, str]:
    focus = next((l for l in lines if l["status"] in ("price", "price_qty")), None) or next((l for l in lines if l["status"] == "qty"), None) or (lines[0] if lines else None)
    qty_focus = next((l for l in lines if not l["qtyOk"]), None) or focus
    req = PEOPLE.get(invoice["requester"])
    cur = invoice["currency"]
    if focus and focus["priceVarianceAmt"] is not None:
        total = abs(sum((l["priceVarianceAmt"] or 0) for l in lines if not l["priceOk"])) or abs(focus["priceVarianceAmt"])
        variance_amount = fmt_money(total, cur)
    else:
        variance_amount = "n/a"
    fields = {
        "vendor": vendor["name"], "vendor_contact": vendor["contact"], "invoice_no": invoice["id"], "vendor_ref": invoice["vendorRef"],
        "po_no": invoice["poNo"] or "(no PO)",
        "line_item": focus["description"] if focus else "",
        "invoice_price": fmt_unit(focus["priceInv"], cur) if focus else "",
        "po_price": fmt_unit(focus["pricePO"], cur) if focus and focus["pricePO"] is not None else "n/a",
        "variance_pct": fmt_pct(focus["priceVariancePct"]) if focus and focus["priceVariancePct"] is not None else "n/a",
        "variance_amount": variance_amount,
        "qty_invoiced": fmt_num(qty_focus["qtyInv"]) if qty_focus else "",
        "qty_received": fmt_num(qty_focus["qtyGRN"]) if qty_focus and qty_focus["qtyGRN"] is not None else "n/a",
        "qty_short": fmt_num(abs(qty_focus["qtyVariance"])) if qty_focus and qty_focus["qtyVariance"] is not None else "n/a",
        "amount": fmt_money(invoice["total"], cur),
        "requester": invoice["requester"],
        "requester_first": (req["name"] if req else invoice["requester"]).split(" ")[0],
        "duplicate_of": "",
        "invoice_date": fmt_date(invoice["invoiceDate"]),
    }
    fields.update(extra or {})
    return fields


def build_draft(template: str, invoice: Dict, vendor: Dict, lines: list[Dict], settings: Dict, extra: dict[str, str] | None = None) -> Dict:
    t = settings["templates"][template]
    fields = merge_fields(invoice, vendor, lines, extra)
    to_requester = template in ("grn", "po")
    person = PEOPLE.get(invoice["requester"])
    return {
        "template": template,
        "recipientType": "requester" if to_requester else "supplier",
        "toName": invoice["requester"] if to_requester else vendor["contact"],
        "to": (person["email"] if person else "") if to_requester else vendor["email"],
        "cc": "" if to_requester else (person["email"] if person else ""),
        "subject": render_template(t["subject"], fields),
        "body": render_template(t["body"], fields),
        "edited": False,
    }


def confidence_level(c: float) -> str:
    return "High" if c >= 85 else ("Med" if c >= 60 else "Low")


def tolerance_note(settings: Dict) -> str:
    return f"Price tolerance ±{js_num(settings['priceTolPct'])}% or {fmt_money(settings['priceTolAmt'], 'USD', no_cents=True)} · Qty tolerance {js_num(settings['qtyTolPct'])}%"


def js_num(x: float) -> str:
    """How JavaScript prints a number inside a template string (1 -> '1', 1.5 -> '1.5')."""
    return str(int(x)) if float(x).is_integer() else repr(float(x))


def classify(invoice: Dict, ctx: Dict, settings: Dict) -> Dict:
    po, grn, vendor = ctx["po"], ctx["grn"], ctx["vendor"]
    cur = invoice["currency"]
    amount_usd = to_usd(invoice["total"], cur)
    tol_text = f"{js_num(settings['priceTolPct'])}% / {fmt_money(settings['priceTolAmt'], 'USD', no_cents=True)} tolerance"
    n = len(invoice["lines"])
    steps = [
        f"Read invoice {invoice['vendorRef']} from {vendor['name']} and extracted {n} line item{'s' if n > 1 else ''} "
        f"(total {fmt_money(invoice['total'], cur)}, OCR confidence {js_num(invoice['extractionConfidence'])}%)"
    ]
    base = {"toleranceNote": tolerance_note(settings), "amountUSD": amount_usd, "maxVariancePct": 0}

    def finish(c: Dict) -> Dict:
        confidence = c["confidence"]
        reasoning = list(c["reasoningSteps"])
        action, kind = c["recommendedAction"], c["actionKind"]
        if invoice["extractionConfidence"] < 70:
            confidence = min(confidence, 55)
            reasoning.insert(1, f"Low OCR confidence ({js_num(invoice['extractionConfidence'])}%): scanned document, some fields may be misread")
        level = confidence_level(confidence)
        is_dup = c["status"] == "Duplicate"
        requires_manager = (not is_dup) and amount_usd > settings["managerThreshold"] + EPS
        if is_dup and level == "Low":
            action = "Review side by side, then confirm duplicate (fuzzy match, low confidence)"
            reasoning.append(f"Fuzzy match only (confidence {js_num(confidence)}%): a human should compare both invoices before confirming")
        elif requires_manager:
            action, kind = "Escalate to manager", "escalate"
            reasoning.append(f"Invoice value {fmt_money(amount_usd, 'USD')} is above the {fmt_money(settings['managerThreshold'], 'USD', no_cents=True)} manager threshold: escalate to AP Manager for approval")
        elif level == "Low":
            action, kind = "Escalate to manager for review (low confidence)", "escalate"
            reasoning.append(f"Confidence {js_num(confidence)}% is low: recommend a human manager reviews this before any action")
        else:
            reasoning.append(f"Recommend: {action}")
        low_risk = level == "High" and amount_usd < settings["managerThreshold"] and not is_dup
        return {**c, "confidence": confidence, "confidenceLevel": level, "reasoningSteps": reasoning, "recommendedAction": action, "actionKind": kind,
                "requiresManager": requires_manager, "isLowRisk": low_risk, "amountUSD": amount_usd, "toleranceNote": base["toleranceNote"]}

    # 1. Duplicate check
    if not invoice.get("notDuplicate"):
        dup = detect_duplicate(invoice, ctx["allInvoices"], settings)
        if dup["isDuplicate"] and dup.get("matchOf"):
            orig = next(i for i in ctx["allInvoices"] if i["id"] == dup["matchOf"])
            steps.append(f"Checked for duplicates (sensitivity: {settings['dupSensitivity']}): matched {dup['matchOf']} ({dup['basis']})")
            steps.append("Placed invoice on hold so it cannot be released for payment twice")
            lines = three_way_match(invoice, po, grn, settings) if po else []
            return finish({**base, "status": "Duplicate", "exceptionType": "Duplicate", "diagnosis": f"Likely duplicate of {dup['matchOf']}: {dup['basis']}",
                           "confidence": dup["confidence"], "recommendedAction": "Confirm duplicate and notify supplier", "actionKind": "confirm_duplicate",
                           "reasoningSteps": steps, "draftEmail": build_draft("duplicate", invoice, vendor, lines, settings, {"duplicate_of": f"{orig['vendorRef']} / {orig['id']}"}),
                           "matchLines": lines, "duplicateOf": dup["matchOf"], "duplicateBasis": dup["basis"]})
    steps.append(f"Checked for duplicates (sensitivity: {settings['dupSensitivity']}): none found")

    # 2. Missing PO
    if not po:
        steps.append(f"No purchase order referenced on the invoice or found for {vendor['name']} with a matching amount")
        steps.append(f"Requester on the invoice: {invoice['requester']}")
        return finish({**base, "status": "Exception", "exceptionType": "Missing PO",
                       "diagnosis": f"No purchase order found for {fmt_money(invoice['total'], cur)} invoice; requester {invoice['requester']}",
                       "confidence": 72, "recommendedAction": f"Request PO from buyer ({invoice['requester']})", "actionKind": "send_email",
                       "reasoningSteps": steps, "draftEmail": build_draft("po", invoice, vendor, [], settings), "matchLines": three_way_match(invoice, None, None, settings)})
    pn = len(po["lines"])
    steps.append(f"Found {po['no']} ({pn} line{'s' if pn > 1 else ''}, requester {po['requester']})")

    # 3. Missing GRN
    if not grn:
        lines = three_way_match(invoice, po, None, settings)
        steps.append(f"No goods receipt (GRN) posted against {po['no']}: delivery not yet confirmed")
        return finish({**base, "status": "Exception", "exceptionType": "Missing GRN",
                       "diagnosis": f"No goods receipt found for {po['no']}; delivery not yet confirmed by {invoice['requester']}",
                       "confidence": 88, "recommendedAction": f"Ask requester ({invoice['requester']}) to confirm delivery", "actionKind": "send_email",
                       "reasoningSteps": steps, "draftEmail": build_draft("grn", invoice, vendor, lines, settings), "matchLines": lines})

    lines = three_way_match(invoice, po, grn, settings)
    qty_issues = [l for l in lines if not l["qtyOk"]]
    price_issues = [l for l in lines if not l["priceOk"]]
    base["maxVariancePct"] = max([0.0] + [abs(l["priceVariancePct"] or 0) for l in lines])
    if not qty_issues:
        steps.append(f"Found {grn['no']}: received quantities match the invoice")
    else:
        steps.append(f"Found {grn['no']}: " + "; ".join(f"\"{l['description']}\" billed {fmt_num(l['qtyInv'])}, received {fmt_num(l['qtyGRN'] or 0)}" for l in qty_issues))
    for i, l in enumerate(lines):
        if l["pricePO"] is not None and abs(l["priceVariancePct"] or 0) > EPS:
            steps.append(f"Unit price on line {i + 1} (\"{l['description']}\") is {fmt_pct(l['priceVariancePct'])} vs PO ({fmt_money(l['priceVarianceAmt'] or 0, cur)} in total): "
                         + (f"within {tol_text}" if l["priceOk"] else f"outside {tol_text}"))

    if qty_issues or price_issues:
        limit = settings["autoApproveUnder"]
        if amount_usd < limit - EPS:
            steps.append(f"Invoice value {fmt_money(amount_usd, 'USD')} is under the {fmt_money(limit, 'USD', no_cents=True)} auto-approve limit: variance accepted as low-risk")
            return finish({**base, "status": "Matched", "exceptionType": None,
                           "diagnosis": f"Minor {'quantity' if qty_issues else 'price'} variance accepted: invoice is under the {fmt_money(limit, 'USD', no_cents=True)} auto-approve limit",
                           "confidence": 86, "recommendedAction": "Approve for payment release", "actionKind": "approve_release",
                           "reasoningSteps": steps, "draftEmail": None, "matchLines": lines})
        if qty_issues and price_issues:
            q, p = qty_issues[0], price_issues[0]
            return finish({**base, "status": "Exception", "exceptionType": "Qty mismatch",
                           "diagnosis": f"Multiple issues: \"{q['description']}\" billed {fmt_num(q['qtyInv'])} vs {fmt_num(q['qtyGRN'] or 0)} received, and unit price {fmt_pct(p['priceVariancePct'] or 0)} vs PO",
                           "confidence": 66, "recommendedAction": "Query supplier on quantity and price (request partial credit)", "actionKind": "send_email",
                           "reasoningSteps": steps, "draftEmail": build_draft("qty", invoice, vendor, lines, settings), "matchLines": lines})
        if qty_issues:
            q = qty_issues[0]
            short = abs(q["qtyVariance"] or 0)
            plural = "" if short == 1 else "s"
            diag = (f"Billed {fmt_num(q['qtyInv'])} × \"{q['description']}\" but only {fmt_num(q['qtyGRN'] or 0)} received ({grn['no']}): {fmt_num(short)} unit{plural} short"
                    if len(qty_issues) == 1 else f"{len(qty_issues)} lines billed above received quantity ({grn['no']})")
            return finish({**base, "status": "Exception", "exceptionType": "Qty mismatch", "diagnosis": diag,
                           "confidence": 89 if len(qty_issues) == 1 else 74,
                           "recommendedAction": f"Query supplier: confirm back-order or request partial credit for {fmt_num(short)} unit{plural}",
                           "actionKind": "send_email", "reasoningSteps": steps, "draftEmail": build_draft("qty", invoice, vendor, lines, settings), "matchLines": lines})
        p = price_issues[0]
        pct = p["priceVariancePct"] or 0
        borderline = abs(pct) <= settings["priceTolPct"] * 1.5
        conf = 76 if len(price_issues) > 1 else (80 if borderline else 92)
        if len(price_issues) == 1:
            diag = f"Unit price {fmt_unit(p['priceInv'], cur)} vs PO {fmt_unit(p['pricePO'] or 0, cur)} ({fmt_pct(pct)}) on \"{p['description']}\", over {js_num(settings['priceTolPct'])}% tolerance"
        else:
            diag = f"{len(price_issues)} lines priced above PO (up to {fmt_pct(max(l['priceVariancePct'] or 0 for l in price_issues))}), over {js_num(settings['priceTolPct'])}% tolerance"
        return finish({**base, "status": "Exception", "exceptionType": "Price variance", "diagnosis": diag, "confidence": conf,
                       "recommendedAction": "Query supplier for credit note", "actionKind": "send_email",
                       "reasoningSteps": steps + ["Variance is borderline (within 1.5× tolerance): confidence reduced"] if borderline and len(price_issues) == 1 else steps,
                       "draftEmail": build_draft("price", invoice, vendor, lines, settings), "matchLines": lines})

    within = [l for l in lines if l["withinTolerance"]]
    if within:
        diag = f"{fmt_pct(within[0]['priceVariancePct'] or 0)} price variance on \"{within[0]['description']}\", within {js_num(settings['priceTolPct'])}% tolerance"
    else:
        diag = "The invoice line matches PO and GRN exactly" if len(lines) == 1 else f"All {len(lines)} lines match PO and GRN exactly"
    return finish({**base, "status": "Matched", "exceptionType": None, "diagnosis": diag, "confidence": 93 if within else 97,
                   "recommendedAction": "Approve for payment release", "actionKind": "approve_release",
                   "reasoningSteps": steps, "draftEmail": None, "matchLines": lines})


def is_closed(inv: Dict) -> bool:
    return inv["status"] in ("Resolved", "Rejected") or (inv["status"] == "Matched" and inv.get("approval") is not None)


def is_open(inv: Dict) -> bool:
    return inv["status"] != "Processing" and not is_closed(inv)


def primary_action(inv: Dict, role: str) -> Dict:
    """What the main button does for this invoice and role (port of primaryAction)."""
    cls = inv.get("cls")
    if not cls or inv["status"] == "Processing":
        return {"kind": "none", "label": "Processing", "disabled": True}
    if is_closed(inv):
        return {"kind": "none", "label": "Closed", "disabled": True}
    if inv.get("awaitingReply"):
        return {"kind": "none", "label": "Awaiting reply", "disabled": True, "tooltip": "Waiting for a reply. See Communications"}
    if inv.get("manualReview"):
        return {"kind": "manual", "label": "Manual review", "disabled": False, "tooltip": "Agent recommendation rejected; resolve manually"}
    if inv["status"] == "On hold" and inv.get("heldBy") != "Agent":
        return {"kind": "none", "label": "On hold", "disabled": True, "tooltip": inv.get("holdReason")}
    if cls["actionKind"] == "confirm_duplicate":
        return {"kind": "confirm_duplicate", "label": "Approve", "disabled": False}
    if inv.get("escalated") or cls["requiresManager"]:
        if role == "manager":
            return {"kind": "manager_approve", "label": "Approve", "disabled": False, "tooltip": "Approve for payment release as AP Manager"}
        return {"kind": "none", "label": "Requires manager approval", "disabled": True,
                "tooltip": "Over the manager threshold: only the AP Manager can approve. You can escalate." if cls["requiresManager"] else "Escalated to the AP Manager"}
    if cls["actionKind"] == "escalate" and role == "manager":
        return {"kind": "manager_approve", "label": "Approve", "disabled": False}
    return {"kind": cls["actionKind"], "label": "Approve", "disabled": False}


# ---- Priority, SLA, savings (port of the helpers in engine.ts) ----

def age_hours(inv: Dict, now: float) -> float:
    return max(0.1, (now - inv["receivedAt"]) / HOUR)


def amount_usd(inv: Dict) -> float:
    return to_usd(inv["total"], inv["currency"])


def priority(inv: Dict, now: float) -> float:
    return amount_usd(inv) * age_hours(inv, now)


def sla_level(inv: Dict, now: float) -> str:
    h = age_hours(inv, now)
    return "red" if h > 120 else ("amber" if h > 48 else "normal")


def parse_discount(terms: str) -> Dict | None:
    m = re.match(r"^(\d+(?:\.\d+)?)/(\d+)", terms)
    return {"pct": float(m[1]), "days": int(m[2])} if m else None


def discount_captured_usd(inv: Dict) -> float:
    """Early-payment discount captured (USD) if the invoice was approved inside the discount window."""
    d = parse_discount(inv["terms"])
    if not d:
        return 0
    approved_at = inv.get("approvedAt")
    if not approved_at and inv["status"] == "Resolved" and inv.get("resolution") != "Marked as resolved manually":
        approved_at = inv.get("resolvedAt")
    if not approved_at or inv["status"] == "Rejected":
        return 0
    if approved_at - inv["invoiceDate"] > d["days"] * DAY:
        return 0
    return to_usd(inv["total"], inv["currency"]) * (d["pct"] / 100)


def credit_usd(inv: Dict) -> float:
    return to_usd(inv["creditNote"]["amount"], inv["currency"]) if inv.get("creditNote") else 0
