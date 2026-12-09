"""PaddleOCR worker: OCR image files and print one JSON line with the result.

Standalone on purpose (standard library + paddleocr only), so it can run in a separate Python 3.12/3.13 venv that
has requirements-ocr.txt installed, while the backend runs on a newer Python:

    <ocr-venv>/python app/documents/ocr_worker.py --lang en page-1.png page-2.png

Output: ``[[{"text": ..., "score": 0.97, "box": [x0, y0, x1, y1]}, ...], ...]`` (one list per image).
Supports the PaddleOCR 3.x API (``predict``) and the 2.x API (``ocr``).
"""

import json
import sys

_engines: dict = {}


def _engine(lang: str):
    if lang not in _engines:
        from paddleocr import PaddleOCR

        try:  # PaddleOCR 3.x
            _engines[lang] = PaddleOCR(
                lang=lang,
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=True,
            )
        except TypeError:  # PaddleOCR 2.x
            _engines[lang] = PaddleOCR(lang=lang, use_angle_cls=True, show_log=False)
    return _engines[lang]


def _box(points) -> list[float]:
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    return [min(xs), min(ys), max(xs), max(ys)]


def _read_one(engine, path: str) -> list[dict]:
    if hasattr(engine, "predict"):
        out = []
        for res in engine.predict(path):
            data = res.json.get("res", res.json) if hasattr(res, "json") else res
            texts, scores = data.get("rec_texts", []), data.get("rec_scores", [])
            boxes = data.get("rec_boxes")
            polys = data.get("rec_polys", data.get("dt_polys", []))
            for k, text in enumerate(texts):
                box = [float(v) for v in boxes[k]] if boxes is not None and len(boxes) > k else _box(polys[k])
                out.append({"text": text, "score": float(scores[k]), "box": box})
        return out
    result = engine.ocr(path, cls=True) or []
    page = result[0] if result and isinstance(result[0], list) else result
    return [{"text": t, "score": float(s), "box": _box(pts)} for pts, (t, s) in (page or [])]


def run(paths: list[str], lang: str = "en") -> list[list[dict]]:
    engine = _engine(lang)
    return [_read_one(engine, p) for p in paths]


def main(argv: list[str]) -> int:
    lang = "en"
    if argv[:1] == ["--lang"]:
        lang, argv = argv[1], argv[2:]
    print(json.dumps(run(argv, lang)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
