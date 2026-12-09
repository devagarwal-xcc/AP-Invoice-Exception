"""The text layer of a PDF.

Two readers, tried in order by app/documents/reader.py:

1. ``pdf_text``: a content-stream reader ported from the TS reader (frontend/tests/support/extract.ts; same output,
   proven by tests/test_documents_parity.py). It reads text drawn with simple (single-byte) fonts, inflating FlateDecode
   streams. Fast and predictable; enough for most PDFs produced by ERP and invoicing software.
2. ``pypdf_text``: pypdf's extractor, which understands font encodings and CID fonts the first one cannot decode.

Scanned PDFs have no text layer at all: those go to OCR.
"""

import re
import zlib

# JavaScript's \s (the TypeScript original trims with it); Python's \s also matches \x1c-\x1f.
JS_WS = "\t\n\x0b\x0c\r \xa0  -     　﻿"
_TRAILING_WS = re.compile(f"[{JS_WS}]+$")


def js_trim(s: str) -> str:
    return re.sub(f"^[{JS_WS}]+|[{JS_WS}]+$", "", s)


_WIN_ANSI_EXTRA = {0x80: "€", 0x91: "‘", 0x92: "’", 0x93: "“", 0x94: "”", 0x95: "•", 0x96: "–", 0x97: "—"}


def _decode_byte(b: int) -> str:
    return _WIN_ANSI_EXTRA.get(b, chr(b))


_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "(": "(", ")": ")", "\\": "\\"}
_OCTAL = re.compile(r"[0-7]{1,3}")


def _read_literal(s: str, i: int) -> tuple[str, int]:
    """A PDF literal string starting at s[i] == '('. Returns the text and the index after ')'."""
    depth = 1
    out = []
    i += 1
    while i < len(s) and depth > 0:
        c = s[i]
        if c == "\\":
            n = s[i + 1] if i + 1 < len(s) else ""
            if n in _ESCAPES and n:
                out.append(_ESCAPES[n])
                i += 2
            elif n and n in "01234567":
                m = _OCTAL.match(s, i + 1).group(0)
                out.append(_decode_byte(int(m, 8)))
                i += 1 + len(m)
            elif n in ("\r", "\n") and n:
                i += 3 if n == "\r" and i + 2 < len(s) and s[i + 2] == "\n" else 2
            else:
                i += 1
            continue
        if c == "(":
            depth += 1
        if c == ")":
            depth -= 1
            if depth == 0:
                break
        out.append(_decode_byte(ord(c)))
        i += 1
    return "".join(out), i + 1


_NEW_LINE_OP = re.compile(r"(BT|ET|Td|TD|T\*|Tm|')(?![A-Za-z])")
_BEFORE_OP = re.compile(f"[{JS_WS}\\]>)]")


def _content_text(cs: str) -> str:
    """Text of one content stream: one line per text block or positioning operator."""
    out: list[str] = []
    line: list[str] = []

    def flush() -> None:
        text = "".join(line)
        if js_trim(text):
            out.append(_TRAILING_WS.sub("", text))
        line.clear()

    i = 0
    n = len(cs)
    while i < n:
        c = cs[i]
        if c == "(":
            t, i = _read_literal(cs, i)
            line.append(t)
            continue
        if c == "<" and (i + 1 >= n or cs[i + 1] != "<"):
            end = cs.find(">", i)
            if end < 0:
                break
            hexs = re.sub(r"\s", "", cs[i + 1 : end])
            # Single-byte hex strings only; two-byte (CID) fonts need the font's cmap (pypdf handles those).
            if len(hexs) % 2 == 0:
                for k in range(0, len(hexs), 2):
                    try:
                        line.append(_decode_byte(int(hexs[k : k + 2], 16)))
                    except ValueError:
                        line.append("\x00")
            i = end + 1
            continue
        m = _NEW_LINE_OP.match(cs[i : i + 3])
        if m and _BEFORE_OP.match(cs[i - 1] if i > 0 else " "):
            flush()
            i += len(m.group(1))
            continue
        i += 1
    flush()
    return "\n".join(out)


def _inflate(data: bytes) -> bytes | None:
    d = zlib.decompressobj()
    try:
        out = d.decompress(data)
    except zlib.error:
        return None
    return out if d.eof else None


_STREAM = re.compile(r"stream\r?\n")
_SKIP = re.compile(r"/Subtype\s*/(Image|Type1C|CIDFontType0C|OpenType)|/Length1|/Length2")
_SHOWS_TEXT = re.compile(r"\b(Tj|TJ)\b")


def pdf_text(buf: bytes) -> str:
    """Text drawn in the PDF's content streams (simple fonts only)."""
    raw = buf.decode("latin1")
    parts: list[str] = []
    for m in _STREAM.finditer(raw):
        start = m.end()
        end = raw.find("endstream", start)
        if end < 0:
            break
        dict_start = raw.rfind("<<", 0, m.start())
        header = raw[dict_start : m.start()] if dict_start >= 0 else raw[: m.start()]
        if _SKIP.search(header):  # images and fonts
            continue
        data = buf[start:end]
        if "/FlateDecode" in header:
            inflated = _inflate(data)
            if inflated is None:
                inflated = _inflate(buf[start : end - 1])
            if inflated is None:
                continue
            data = inflated
        cs = data.decode("latin1")
        if _SHOWS_TEXT.search(cs):
            parts.append(_content_text(cs))
    return "\n".join(parts)


def pypdf_text(buf: bytes, max_pages: int = 20) -> str:
    """Text layer read by pypdf (font encodings, CID fonts). Empty when the PDF cannot be read."""
    import io

    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(buf))
        pages = reader.pages[:max_pages]
        # Plain mode keeps the drawing order (title, then label lines, then the table), which is
        # what the field parser expects; layout mode puts side-by-side columns on one line.
        text = "\n".join(page.extract_text() or "" for page in pages)
        if letter_count(text) >= 20:
            return text
        return "\n".join(page.extract_text(extraction_mode="layout") or "" for page in pages)
    except Exception:  # damaged or encrypted PDFs: fall through to OCR / manual entry
        return ""


def letter_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z]", text))
