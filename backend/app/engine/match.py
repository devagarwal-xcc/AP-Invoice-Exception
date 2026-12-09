"""3-way match: invoice lines against purchase order and goods receipt lines, paired by exact description."""

from app.engine.format import to_usd
from app.engine.models import GoodsReceipt, Invoice, MatchLine, PurchaseOrder, Settings
from app.engine.numbers import EPS, js_div, round2


def three_way_match(
    invoice: Invoice, po: PurchaseOrder | None, grn: GoodsReceipt | None, settings: Settings
) -> list[MatchLine]:
    result: list[MatchLine] = []
    for line in invoice.lines:
        pl = next((x for x in po.lines if x.description == line.description), None) if po else None
        gl = next((x for x in grn.lines if x.description == line.description), None) if grn else None
        price_po = pl.unit_price if pl else None
        qty_po = pl.qty if pl else None
        qty_grn = (gl.qty_received if gl else 0) if po and grn else None

        price_variance_pct: float | None = None
        price_variance_amt: float | None = None
        price_variance_usd = 0.0
        price_ok = True
        if price_po is not None:
            price_variance_pct = js_div(line.unit_price - price_po, price_po) * 100
            price_variance_amt = round2((line.unit_price - price_po) * line.qty)
            price_variance_usd = to_usd(abs(price_variance_amt), invoice.currency)
            # A line passes if it is within EITHER the % tolerance OR the fixed amount tolerance.
            price_ok = (
                abs(price_variance_pct) <= settings.price_tol_pct + EPS
                or price_variance_usd <= settings.price_tol_amt + EPS
            )

        qty_variance: float | None = None
        qty_ok = True
        if qty_grn is not None:
            qty_variance = line.qty - qty_grn
            # Nothing received: any invoiced quantity counts as a 100% variance.
            pct = abs(qty_variance) / qty_grn * 100 if qty_grn else (0 if qty_variance == 0 else 100)
            qty_ok = qty_variance == 0 or pct <= settings.qty_tol_pct + EPS
            if qty_po is not None and line.qty > qty_po * (1 + settings.qty_tol_pct / 100) + EPS:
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

        within_tolerance = status == "match" and price_variance_pct is not None and abs(price_variance_pct) > EPS

        result.append(
            MatchLine(
                line_id=line.id,
                description=line.description,
                qty_po=qty_po,
                qty_grn=qty_grn,
                qty_inv=line.qty,
                price_po=price_po,
                price_inv=line.unit_price,
                price_variance_pct=price_variance_pct,
                price_variance_amt=price_variance_amt,
                price_variance_usd=price_variance_usd,
                qty_variance=qty_variance,
                price_ok=price_ok,
                qty_ok=qty_ok,
                within_tolerance=within_tolerance,
                status=status,
            )
        )
    return result
