import io, random, statistics
from PIL import Image, ImageFilter, ImageOps
from tools.ocr_eval import *
from app.extraction import read_document
from app.ocr import RapidOcrEngine

def v_none(img): return img
def v_autocontrast(img): return ImageOps.autocontrast(img, cutoff=1)
def v_up2(img): return img.resize((img.width * 2, img.height * 2), Image.LANCZOS)
def v_median(img): return ImageOps.autocontrast(img.filter(ImageFilter.MedianFilter(3)), cutoff=1)
def v_up_median(img): return ImageOps.autocontrast(img.resize((img.width * 2, img.height * 2), Image.LANCZOS).filter(ImageFilter.MedianFilter(3)), cutoff=1)
def v_up_auto(img): return ImageOps.autocontrast(img.resize((img.width * 2, img.height * 2), Image.LANCZOS), cutoff=1)
VARIANTS = {"none": v_none, "autocontrast": v_autocontrast, "upscale x2": v_up2, "median+contrast": v_median, "upscale+median+contrast": v_up_median, "upscale+contrast": v_up_auto}

class Prep:
    def __init__(self, fn): self.eng, self.fn = RapidOcrEngine(), fn
    def read(self, png):
        img = Image.open(io.BytesIO(png)).convert("L")
        buf = io.BytesIO(); self.fn(img).save(buf, "PNG")
        return self.eng.read(buf.getvalue())

rng = random.Random(21); docs = []
for layout in LAYOUTS:
    for cond in ("scan_heavy", "fax", "scan_light"):
        for i in range(3):
            t = make_truth(rng, layout); t.condition = cond
            data, ext = render(t, cond, rng, None, i); docs.append((t, data, ext, cond))
print(f"{len(docs)} documents (scan_light kept as a control: it must not get worse)\n")
print(f"{'variant':26s} {'heavy+fax':>10s} {'light':>8s}   (mean of number, date, total, po, lines_read)")
for name, fn in VARIANTS.items():
    eng = Prep(fn); res = {"hard": [], "light": []}
    for t, data, ext, cond in docs:
        e = read_document(data, ext, VENDORS, None, eng, None, VENDOR_CCY); s = score(e, t)
        res["light" if cond == "scan_light" else "hard"].append(statistics.mean(float(s[k]) for k in ("number", "date", "total", "po", "lines_read")))
    print(f"{name:26s} {100*statistics.mean(res['hard']):9.0f}% {100*statistics.mean(res['light']):7.0f}%")
