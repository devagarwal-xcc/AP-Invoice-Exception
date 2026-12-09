"""Classification: the agent's decision for one invoice.

Checks run in a fixed order: duplicate, missing PO, missing GRN, variances, matched. The result carries the
diagnosis, a confidence, the recommended action, the reasoning shown as "Why?", and a draft email when one is needed.
The agent can only propose, hold or escalate. It never pays.
"""

from dataclasses import dataclass, field
from typing import Any

from app.engine.defaults import PEOPLE
from app.engine.duplicate import detect_duplicate
from app.engine.format import fmt_money, fmt_num, fmt_pct, fmt_unit, to_usd
from app.engine.match import three_way_match
from app.engine.models import (
    Classification,
    GoodsReceipt,
    Invoice,
    MatchLine,
    Person,
    PurchaseOrder,
    Settings,
    Vendor,
)
from app.engine.numbers import EPS, js_str
from app.engine.templates import build_draft


@dataclass
class AgentContext:
    po: PurchaseOrder | None
    grn: GoodsReceipt | None
    vendor: Vendor
    all_invoices: list[Invoice]
    people: dict[str, Person] = field(default_factory=lambda: PEOPLE)


def confidence_level(c: float) -> str:
    return "High" if c >= 85 else "Med" if c >= 60 else "Low"


def tolerance_note(settings: Settings) -> str:
    return (
        f"Price tolerance ±{js_str(settings.price_tol_pct)}% or {fmt_money(settings.price_tol_amt, 'USD', True)}"
        f" · Qty tolerance {js_str(settings.qty_tol_pct)}%"
    )


def _plural(n: float) -> str:
    return "" if n == 1 else "s"


def classify(invoice: Invoice, ctx: AgentContext, settings: Settings) -> Classification:
    po, grn, vendor, people = ctx.po, ctx.grn, ctx.vendor, ctx.people
    cur = invoice.currency
    amount_usd = to_usd(invoice.total, cur)
    tol_amt = fmt_money(settings.price_tol_amt, "USD", True)
    tol_text = f"{js_str(settings.price_tol_pct)}% / {tol_amt} tolerance"
    tol_pct = js_str(settings.price_tol_pct)
    n_lines = len(invoice.lines)
    steps: list[str] = [
        f"Read invoice {invoice.vendor_ref} from {vendor.name} and extracted {n_lines} line item"
        f"{'s' if n_lines > 1 else ''} (total {fmt_money(invoice.total, cur)}, "
        f"OCR confidence {js_str(invoice.extraction_confidence)}%)"
    ]
    max_variance_pct = 0.0

    def draft(template: str, lines: list[MatchLine], extra: dict[str, str] | None = None):
        return build_draft(template, invoice, vendor, lines, settings, people, extra)

    def finish(**c: Any) -> Classification:
        confidence = c["confidence"]
        reasoning = list(c["reasoning_steps"])
        recommended_action = c["recommended_action"]
        action_kind = c["action_kind"]

        if invoice.extraction_confidence < 70:
            confidence = min(confidence, 55)
            reasoning.insert(
                1,
                f"Low OCR confidence ({js_str(invoice.extraction_confidence)}%): scanned document, "
                "some fields may be misread",
            )
        level = confidence_level(confidence)
        is_duplicate = c["status"] == "Duplicate"
        # Every non-duplicate outcome needs a human action (send a query, or approve), so value alone decides.
        requires_manager = not is_duplicate and amount_usd > settings.manager_threshold + EPS

        if is_duplicate and level == "Low":
            recommended_action = "Review side by side, then confirm duplicate (fuzzy match, low confidence)"
            reasoning.append(
                f"Fuzzy match only (confidence {confidence}%): a human should compare both invoices before confirming"
            )
        elif requires_manager:
            recommended_action = "Escalate to manager"
            action_kind = "escalate"
            reasoning.append(
                f"Invoice value {fmt_money(amount_usd, 'USD')} is above the "
                f"{fmt_money(settings.manager_threshold, 'USD', True)} manager threshold: "
                "escalate to AP Manager for approval"
            )
        elif level == "Low":
            recommended_action = "Escalate to manager for review (low confidence)"
            action_kind = "escalate"
            reasoning.append(
                f"Confidence {confidence}% is low: recommend a human manager reviews this before any action"
            )
        else:
            reasoning.append(f"Recommend: {recommended_action}")

        is_low_risk = level == "High" and amount_usd < settings.manager_threshold and not is_duplicate
        return Classification(
            status=c["status"],
            exception_type=c["exception_type"],
            diagnosis=c["diagnosis"],
            confidence=confidence,
            confidence_level=level,
            recommended_action=recommended_action,
            action_kind=action_kind,
            reasoning_steps=reasoning,
            requires_manager=requires_manager,
            is_low_risk=is_low_risk,
            draft_email=c["draft_email"],
            match_lines=c["match_lines"],
            tolerance_note=tolerance_note(settings),
            duplicate_of=c.get("duplicate_of"),
            duplicate_basis=c.get("duplicate_basis"),
            amount_usd=amount_usd,
            max_variance_pct=max_variance_pct,
        )

    # 1. Duplicate check
    if not invoice.not_duplicate:
        dup = detect_duplicate(invoice, ctx.all_invoices, settings)
        if dup.is_duplicate and dup.match_of:
            orig = next(i for i in ctx.all_invoices if i.id == dup.match_of)
            steps.append(
                f"Checked for duplicates (sensitivity: {settings.dup_sensitivity}): "
                f"matched {dup.match_of} ({dup.basis})"
            )
            steps.append("Placed invoice on hold so it cannot be released for payment twice")
            lines = three_way_match(invoice, po, grn, settings) if po else []
            return finish(
                status="Duplicate",
                exception_type="Duplicate",
                diagnosis=f"Likely duplicate of {dup.match_of}: {dup.basis}",
                confidence=dup.confidence,
                recommended_action="Confirm duplicate and notify supplier",
                action_kind="confirm_duplicate",
                reasoning_steps=steps,
                draft_email=draft("duplicate", lines, {"duplicate_of": f"{orig.vendor_ref} / {orig.id}"}),
                match_lines=lines,
                duplicate_of=dup.match_of,
                duplicate_basis=dup.basis,
            )
    steps.append(f"Checked for duplicates (sensitivity: {settings.dup_sensitivity}): none found")

    # 2. Missing PO
    if not po:
        steps.append(f"No purchase order referenced on the invoice or found for {vendor.name} with a matching amount")
        steps.append(f"Requester on the invoice: {invoice.requester}")
        return finish(
            status="Exception",
            exception_type="Missing PO",
            diagnosis=f"No purchase order found for {fmt_money(invoice.total, cur)} invoice; "
            f"requester {invoice.requester}",
            confidence=72,
            recommended_action=f"Request PO from buyer ({invoice.requester})",
            action_kind="send_email",
            reasoning_steps=steps,
            draft_email=draft("po", []),
            match_lines=three_way_match(invoice, None, None, settings),
        )
    n_po = len(po.lines)
    steps.append(f"Found {po.no} ({n_po} line{'s' if n_po > 1 else ''}, requester {po.requester})")

    # 3. Missing GRN
    if not grn:
        lines = three_way_match(invoice, po, None, settings)
        steps.append(f"No goods receipt (GRN) posted against {po.no}: delivery not yet confirmed")
        return finish(
            status="Exception",
            exception_type="Missing GRN",
            diagnosis=f"No goods receipt found for {po.no}; delivery not yet confirmed by {invoice.requester}",
            confidence=88,
            recommended_action=f"Ask requester ({invoice.requester}) to confirm delivery",
            action_kind="send_email",
            reasoning_steps=steps,
            draft_email=draft("grn", lines),
            match_lines=lines,
        )

    lines = three_way_match(invoice, po, grn, settings)
    qty_issues = [x for x in lines if not x.qty_ok]
    price_issues = [x for x in lines if not x.price_ok]
    max_variance_pct = max([abs(x.price_variance_pct or 0) for x in lines], default=0)
    max_variance_pct = max(0, max_variance_pct)

    if not qty_issues:
        steps.append(f"Found {grn.no}: received quantities match the invoice")
    else:
        detail = "; ".join(
            f'"{x.description}" billed {fmt_num(x.qty_inv)}, received {fmt_num(x.qty_grn or 0)}' for x in qty_issues
        )
        steps.append(f"Found {grn.no}: {detail}")
    for i, x in enumerate(lines):
        if x.price_po is not None and abs(x.price_variance_pct or 0) > EPS:
            verdict = f"within {tol_text}" if x.price_ok else f"outside {tol_text}"
            steps.append(
                f'Unit price on line {i + 1} ("{x.description}") is {fmt_pct(x.price_variance_pct)} vs PO '
                f"({fmt_money(x.price_variance_amt or 0, cur)} in total): {verdict}"
            )

    if qty_issues or price_issues:
        # Small-value invoices: variance accepted under the auto-approve limit.
        if amount_usd < settings.auto_approve_under - EPS:
            limit = fmt_money(settings.auto_approve_under, "USD", True)
            steps.append(
                f"Invoice value {fmt_money(amount_usd, 'USD')} is under the {limit} auto-approve limit: "
                "variance accepted as low-risk"
            )
            return finish(
                status="Matched",
                exception_type=None,
                diagnosis=f"Minor {'quantity' if qty_issues else 'price'} variance accepted: invoice is under the "
                f"{limit} auto-approve limit",
                confidence=86,
                recommended_action="Approve for payment release",
                action_kind="approve_release",
                reasoning_steps=steps,
                draft_email=None,
                match_lines=lines,
            )

        if qty_issues and price_issues:
            q, p = qty_issues[0], price_issues[0]
            return finish(
                status="Exception",
                exception_type="Qty mismatch",
                diagnosis=f'Multiple issues: "{q.description}" billed {fmt_num(q.qty_inv)} vs '
                f"{fmt_num(q.qty_grn or 0)} received, and unit price {fmt_pct(p.price_variance_pct or 0)} vs PO",
                confidence=66,
                recommended_action="Query supplier on quantity and price (request partial credit)",
                action_kind="send_email",
                reasoning_steps=steps,
                draft_email=draft("qty", lines),
                match_lines=lines,
            )

        if qty_issues:
            q = qty_issues[0]
            short = abs(q.qty_variance or 0)
            if len(qty_issues) == 1:
                diagnosis = (
                    f'Billed {fmt_num(q.qty_inv)} × "{q.description}" but only {fmt_num(q.qty_grn or 0)} received '
                    f"({grn.no}): {fmt_num(short)} unit{_plural(short)} short"
                )
            else:
                diagnosis = f"{len(qty_issues)} lines billed above received quantity ({grn.no})"
            return finish(
                status="Exception",
                exception_type="Qty mismatch",
                diagnosis=diagnosis,
                confidence=89 if len(qty_issues) == 1 else 74,
                recommended_action="Query supplier: confirm back-order or request partial credit for "
                f"{fmt_num(short)} unit{_plural(short)}",
                action_kind="send_email",
                reasoning_steps=steps,
                draft_email=draft("qty", lines),
                match_lines=lines,
            )

        p = price_issues[0]
        pct = p.price_variance_pct or 0
        borderline = abs(pct) <= settings.price_tol_pct * 1.5
        conf = 76 if len(price_issues) > 1 else 80 if borderline else 92
        if len(price_issues) == 1:
            diagnosis = (
                f"Unit price {fmt_unit(p.price_inv, cur)} vs PO {fmt_unit(p.price_po or 0, cur)} ({fmt_pct(pct)}) "
                f'on "{p.description}", over {tol_pct}% tolerance'
            )
        else:
            worst = max(x.price_variance_pct or 0 for x in price_issues)
            diagnosis = f"{len(price_issues)} lines priced above PO (up to {fmt_pct(worst)}), over {tol_pct}% tolerance"
        reasoning = (
            [*steps, "Variance is borderline (within 1.5× tolerance): confidence reduced"]
            if borderline and len(price_issues) == 1
            else steps
        )
        return finish(
            status="Exception",
            exception_type="Price variance",
            diagnosis=diagnosis,
            confidence=conf,
            recommended_action="Query supplier for credit note",
            action_kind="send_email",
            reasoning_steps=reasoning,
            draft_email=draft("price", lines),
            match_lines=lines,
        )

    # 6. Matched
    within = [x for x in lines if x.within_tolerance]
    if within:
        diagnosis = (
            f'{fmt_pct(within[0].price_variance_pct or 0)} price variance on "{within[0].description}", '
            f"within {tol_pct}% tolerance"
        )
    elif len(lines) == 1:
        diagnosis = "The invoice line matches PO and GRN exactly"
    else:
        diagnosis = f"All {len(lines)} lines match PO and GRN exactly"
    return finish(
        status="Matched",
        exception_type=None,
        diagnosis=diagnosis,
        confidence=93 if within else 97,
        recommended_action="Approve for payment release",
        action_kind="approve_release",
        reasoning_steps=steps,
        draft_email=None,
        match_lines=lines,
    )
