"""OCR evaluation on synthetic documents: generate invoices with KNOWN contents in several layouts, damage them like real scans,
read them with the real extraction pipeline, and report field-level accuracy per layout and per kind of damage.

    cd backend && python -m tools.ocr_eval --n 3                 # 4 layouts x 5 conditions x 3 documents = 60 documents
    python -m tools.ocr_eval --n 1 --only table --save data/ocr_eval   # keep the generated images to look at them

What this can and cannot tell you: it finds bugs in how text is turned into fields (number formats, table rows) and gives a
baseline that guards against regressions. It cannot tell you how well real suppliers' documents will read (logos, stamps,
handwriting, unusual layouts). Do not tune only to this generator."""
import argparse
import io
import json
import random
import statistics
import sys
import time
from collections import defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

import pymupdf
from PIL import Image, ImageEnhance, ImageFilter

VENDOR_CCY = {"Brightline Packaging": "USD", "Meridian Chemicals BV": "EUR", "Kestrel IT Services": "GBP", "Atlas Industrial Supply": "USD", "Nordic Office Supplies AB": "EUR", "Vertex Components GmbH": "EUR"}
VENDORS = list(VENDOR_CCY)
DESCRIPTIONS = ["Corrugated shipping boxes 18x12x10", "Packing tape 48mm", "Hydraulic pump seal kit", "Ethernet patch cable 2m", "Safety gloves size L", "Industrial solvent 20L drum",
                "Laser printer toner black", "Stainless steel bolts M8", "Pallet wrap film 500mm", "LED panel light 60x60", "Ergonomic office chair", "Whiteboard markers assorted"]
CURRENCIES = {"USD": "$", "EUR": "€", "GBP": "£"}
LAYOUTS = ["list", "table", "twocol", "eu"]
CONDITIONS = ["clean", "scan_light", "scan_heavy", "photo", "fax"]


@dataclass
class Truth:
    supplier: str
    number: str
    date: str  # ISO
    po: str
    currency: str
    lines: list[tuple[str, int, float]]
    tax_pct: int
    total: float = 0.0
    layout: str = ""
    condition: str = ""

    def __post_init__(self):
        sub = round(sum(q * u for _, q, u in self.lines), 2)
        self.total = round(sub * (1 + self.tax_pct / 100), 2)


def make_truth(rng: random.Random, layout: str) -> Truth:
    n = rng.randint(1, 4)
    desc = rng.sample(DESCRIPTIONS, n)
    supplier = rng.choice([v for v in VENDORS if VENDOR_CCY[v] == "EUR"] if layout == "eu" else VENDORS)
    return Truth(
        supplier=supplier, number=f"{rng.choice(['INV', 'AF', 'KIT', 'RE'])}-{rng.randint(10000, 99999)}",
        date=f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}", po=f"PO-{rng.randint(7000, 7999)}",
        currency=VENDOR_CCY[supplier],
        lines=[(d, rng.choice([1, 2, 5, 10, 24, 100, 240, 500, 2000]), round(rng.choice([0.45, 1.2, 3.1, 4.2, 12.5, 18.9, 49.0, 129.99, 899.0]), 2)) for d in desc],
        tax_pct=rng.choice([0, 7, 19, 20]), layout=layout)


# ---- number / date formats ------------------------------------------------------------------------------------------

def money(x: float, eu: bool) -> str:
    s = f"{x:,.2f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".") if eu else s


def date_text(iso: str, eu: bool) -> str:
    y, m, d = iso.split("-")
    return f"{d}.{m}.{y}" if eu else iso


# ---- layouts (each draws one A4 page) --------------------------------------------------------------------------------

def _table(page, t: Truth, font: str, top: float, eu: bool, cols=(60, 330, 390, 455), right=535, ruled: bool = True):
    sym = CURRENCIES[t.currency]
    heads = ["Description", "Qty", "Unit price", "Amount"]
    if ruled:
        page.draw_rect(pymupdf.Rect(55, top - 14, right + 5, top + 6), color=(0, 0, 0), fill=(0.9, 0.9, 0.9))
    for x, h in zip(cols, heads):
        page.insert_text((x, top), h, fontsize=10, fontname=font)
    y = top + 22
    for d, q, u in t.lines:
        for x, cell in zip(cols, [d, str(q), money(u, eu), money(q * u, eu)]):
            page.insert_text((x, y), cell, fontsize=10, fontname=font)
        if ruled:
            page.draw_line((55, y + 6), (right + 5, y + 6), color=(0.6, 0.6, 0.6), width=0.5)
        y += 20
    sub = round(sum(q * u for _, q, u in t.lines), 2)
    y += 10
    rows = [("Subtotal", f"{sym}{money(sub, eu)}")]
    if t.tax_pct:
        rows.append((f"VAT {t.tax_pct}%", f"{sym}{money(round(sub * t.tax_pct / 100, 2), eu)}"))
    rows.append(("Total Due", f"{sym}{money(t.total, eu)}"))
    for label, val in rows:
        page.insert_text((360, y), label, fontsize=11, fontname=font)
        page.insert_text((455, y), val, fontsize=11, fontname=font)
        y += 18


def draw_list(page, t: Truth, font: str):
    """A plain invoice: stacked header lines and a borderless table (no ruling lines), as many small suppliers produce."""
    y = 70
    for text, size in [("Tax Invoice", 18), (t.supplier, 13), (f"Invoice No: {t.number}", 11), (f"Invoice Date: {date_text(t.date, False)}", 11), (t.po, 11)]:
        page.insert_text((60, y), text, fontsize=size, fontname=font)
        y += size * 1.7
    _table(page, t, font, y + 40, eu=False, cols=(60, 320, 380, 450), ruled=False)


def draw_table(page, t: Truth, font: str):
    page.insert_text((60, 70), "Tax Invoice", fontsize=18, fontname=font)
    page.insert_text((60, 95), t.supplier, fontsize=13, fontname=font)
    page.insert_text((60, 125), f"Invoice No: {t.number}", fontsize=11, fontname=font)
    page.insert_text((60, 142), f"Invoice Date: {date_text(t.date, False)}", fontsize=11, fontname=font)
    page.insert_text((60, 159), t.po, fontsize=11, fontname=font)
    _table(page, t, font, 215, eu=False)


def draw_twocol(page, t: Truth, font: str):
    page.insert_text((60, 70), t.supplier, fontsize=20, fontname="hebo")
    page.draw_rect(pymupdf.Rect(60, 80, 150, 110), color=(0.3, 0.3, 0.8), width=1.5)  # a "logo" box
    page.insert_text((400, 70), "INVOICE", fontsize=22, fontname="hebo")
    meta = [("Invoice No:", t.number), ("Invoice Date:", date_text(t.date, False)), ("Your reference:", t.po)]
    for i, (k, v) in enumerate(meta):  # labels and values in separate columns: OCR sees separate text boxes
        page.insert_text((360, 105 + i * 18), k, fontsize=10, fontname=font)
        page.insert_text((455, 105 + i * 18), v, fontsize=10, fontname=font)
    page.insert_text((60, 150), "Bill to:", fontsize=10, fontname=font)
    page.insert_text((60, 165), "Northwind Manufacturing", fontsize=10, fontname=font)
    page.insert_text((60, 178), "100 Industrial Way", fontsize=10, fontname=font)
    _table(page, t, font, 235, eu=False)


def draw_eu(page, t: Truth, font: str):
    page.insert_text((60, 70), "Tax Invoice", fontsize=18, fontname=font)
    page.insert_text((60, 95), t.supplier, fontsize=13, fontname=font)
    page.insert_text((60, 125), f"Invoice No: {t.number}", fontsize=11, fontname=font)
    page.insert_text((60, 142), f"Invoice Date: {date_text(t.date, True)}", fontsize=11, fontname=font)
    page.insert_text((60, 159), t.po, fontsize=11, fontname=font)
    _table(page, t, font, 215, eu=True)


DRAW = {"list": draw_list, "table": draw_table, "twocol": draw_twocol, "eu": draw_eu}


# ---- damage -------------------------------------------------------------------------------------------------------------

def _noise(img: Image.Image, rng: random.Random, density: int) -> None:
    px = img.load()
    for _ in range(img.width * img.height // density):
        px[rng.randrange(img.width), rng.randrange(img.height)] = rng.choice((0, 255))


def _perspective(img: Image.Image, rng: random.Random, k: float) -> Image.Image:
    w, h = img.size
    dx = lambda: rng.uniform(-k, k) * w
    dy = lambda: rng.uniform(-k, k) * h
    src = [(0, 0), (w, 0), (w, h), (0, h)]
    dst = [(dx(), dy()), (w + dx(), dy()), (w + dx(), h + dy()), (dx(), h + dy())]
    a = []
    for (x, y), (u, v) in zip(dst, src):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y]); a.append([0, 0, 0, x, y, 1, -v * x, -v * y])
    import numpy as np
    coeffs = np.linalg.solve(np.array(a, dtype=float), np.array([c for p in src for c in p], dtype=float))
    return img.transform((w, h), Image.PERSPECTIVE, tuple(coeffs), Image.BICUBIC, fillcolor=255)


def damage(png: bytes, condition: str, rng: random.Random, fmt_out: list[str]) -> bytes:
    img = Image.open(io.BytesIO(png)).convert("L")
    q = 90
    if condition == "scan_light":
        img = img.rotate(rng.uniform(-1, 1), expand=True, fillcolor=255).filter(ImageFilter.GaussianBlur(0.6)); _noise(img, rng, 100); q = 80
    elif condition == "scan_heavy":
        img = img.rotate(rng.uniform(-2.5, 2.5), expand=True, fillcolor=255)
        img = img.resize((int(img.width * 0.75), int(img.height * 0.75)), Image.BILINEAR).filter(ImageFilter.GaussianBlur(1.0))
        img = ImageEnhance.Contrast(img).enhance(0.7); _noise(img, rng, 40); q = 45
    elif condition == "photo":
        import numpy as np

        img = _perspective(img, rng, 0.015).filter(ImageFilter.GaussianBlur(1.0))
        shade = np.linspace(1.0, 0.65, img.height)[:, None] * np.ones((1, img.width))  # a shadow falling down the page
        img = Image.fromarray((np.asarray(img, dtype=float) * shade).astype("uint8"))
        q = 60
    elif condition == "fax":
        img = img.resize((int(img.width * 0.5), int(img.height * 0.5)), Image.BILINEAR).point(lambda v: 255 if v > 150 else 0)
        _noise(img, rng, 300)
        fmt_out[0] = "png"
    buf = io.BytesIO()
    if fmt_out[0] == "png":
        img.convert("RGB").save(buf, "PNG")
    else:
        img.convert("RGB").save(buf, "JPEG", quality=q)
    return buf.getvalue()


def render(t: Truth, condition: str, rng: random.Random, save: Path | None = None, idx: int = 0) -> tuple[bytes, str]:
    doc = pymupdf.open()
    page = doc.new_page()
    font = rng.choice(["helv", "tiro"])
    DRAW[t.layout](page, t, font)
    png = page.get_pixmap(dpi=200).tobytes("png")
    fmt = ["jpg"]
    data = damage(png, condition, rng, fmt)
    if save:
        save.mkdir(parents=True, exist_ok=True)
        (save / f"{t.layout}_{condition}_{idx}.{fmt[0]}").write_bytes(data)
        (save / f"{t.layout}_{condition}_{idx}.json").write_text(json.dumps(t.__dict__, default=list, indent=1))
    return data, fmt[0]


# ---- scoring ----------------------------------------------------------------------------------------------------------------

def line_matches(got: list[dict], want: list[tuple[str, int, float]]) -> tuple[int, int]:
    """(lines read correctly, lines expected): a line counts when its description is close and qty and unit price are exact."""
    left = list(got or [])
    ok = 0
    for d, q, u in want:
        best = next((g for g in left if SequenceMatcher(None, d.lower(), g["description"].lower()).ratio() >= 0.85 and abs(g["qty"] - q) < 1e-6 and abs(g["unitPrice"] - u) < 0.011), None)
        if best:
            ok += 1
            left.remove(best)
    return ok, len(want)


def score(e: dict, t: Truth) -> dict[str, bool | float]:
    f = e["fields"]
    ok, n = line_matches(e.get("lines") or [], t.lines)
    return {"number": f.get("number") == t.number, "date": f.get("date") == t.date, "total": abs((f.get("total") or -1) - t.total) < 0.011, "currency": f.get("currency") == t.currency,
            "po": f.get("poNo") == t.po, "supplier": f.get("supplier") == t.supplier, "lines_read": ok / n, "all_lines": ok == n}


FIELDS = ["number", "date", "total", "currency", "po", "supplier", "lines_read", "all_lines"]


@dataclass
class Report:
    rows: list[dict] = field(default_factory=list)

    def add(self, layout, condition, s, secs):
        self.rows.append({"layout": layout, "condition": condition, **s, "secs": secs})

    def table(self, by: str) -> str:
        groups = defaultdict(list)
        for r in self.rows:
            groups[r[by]].append(r)
        out = [f"{by:12s} " + " ".join(f"{f:>10s}" for f in FIELDS) + "      docs"]
        for k in (LAYOUTS if by == "layout" else CONDITIONS):
            if k in groups:
                g = groups[k]
                out.append(f"{k:12s} " + " ".join(f"{100 * statistics.mean(float(r[f]) for r in g):9.0f}%" for f in FIELDS) + f"  {len(g):7d}")
        return "\n".join(out)

    def overall(self) -> str:
        return "overall      " + " ".join(f"{100 * statistics.mean(float(r[f]) for r in self.rows):9.0f}%" for f in FIELDS) + f"  {len(self.rows):7d}   avg {statistics.mean(r['secs'] for r in self.rows):.1f}s/doc"


def run(n: int, only: str | None, seed: int, save: Path | None, quiet: bool = False) -> Report:
    from app.extraction import read_document
    from app.ocr import RapidOcrEngine

    engine = RapidOcrEngine()
    rep = Report()
    rng = random.Random(seed)
    for layout in ([only] if only else LAYOUTS):
        for cond in CONDITIONS:
            for i in range(n):
                t = make_truth(rng, layout)
                t.condition = cond
                data, ext = render(t, cond, rng, save, i)
                t0 = time.time()
                e = read_document(data, ext, VENDORS, None, engine, None, VENDOR_CCY)
                rep.add(layout, cond, score(e, t), time.time() - t0)
        if not quiet:
            print(f"  {layout} done", file=sys.stderr)
    return rep


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--n", type=int, default=3, help="documents per layout and condition")
    ap.add_argument("--only", choices=LAYOUTS, help="one layout only")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--save", type=Path, help="keep the generated images and their ground truth here")
    ap.add_argument("--json", type=Path, help="write the raw per-document scores here")
    a = ap.parse_args()
    r = run(a.n, a.only, a.seed, a.save)
    print("\nBy layout:\n" + r.table("layout") + "\n\nBy condition:\n" + r.table("condition") + "\n\n" + r.overall())
    if a.json:
        a.json.write_text(json.dumps(r.rows, indent=1))
