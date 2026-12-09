/**
 * The original TypeScript document reader (it ran in the retired legacy server). Kept as the reference the Python
 * reader is checked against (backend/app/documents/pdf_text.py + fields.py, via npm run parity:export) and for the
 * store-level upload tests. The app itself reads documents in the FastAPI backend.
 *
 *
 * - Text-based PDFs: pulls the text out of the page content streams (inflating FlateDecode streams with
 *   node:zlib), then finds labelled fields ("Invoice No:", "PO Number:", ...) and the line-item table.
 *   Works for the sample documents and for simple text PDFs with a similar layout.
 * - Images (PNG/JPG) and PDFs whose text can't be decoded: returns ok:false so the person types the
 *   fields in on the review screen. A real system would call an OCR / document-AI service here.
 *
 * Everything this returns is a suggestion: a person confirms or corrects it before any record is created.
 */
import { inflateSync } from 'node:zlib';
import type { Currency, DocType, ExtractedFields, ExtractedLine, Extraction } from '../../src/types';

/* ------------------------------ PDF text ------------------------------ */

const WIN_ANSI_EXTRA: Record<number, string> = { 0x80: '€', 0x91: '‘', 0x92: '’', 0x93: '“', 0x94: '”', 0x95: '•', 0x96: '–', 0x97: '—' };
const decodeByte = (b: number) => WIN_ANSI_EXTRA[b] ?? String.fromCharCode(b);

/** Reads a PDF literal string starting at s[i] === '('. Returns the decoded text and the index after ')'. */
function readLiteral(s: string, i: number): [string, number] {
  let depth = 1;
  let out = '';
  i++;
  while (i < s.length && depth > 0) {
    const c = s[i];
    if (c === '\\') {
      const n = s[i + 1];
      const map: Record<string, string> = { n: '\n', r: '\r', t: '\t', b: '\b', f: '\f', '(': '(', ')': ')', '\\': '\\' };
      if (n in map) {
        out += map[n];
        i += 2;
      } else if (/[0-7]/.test(n)) {
        const m = /^[0-7]{1,3}/.exec(s.slice(i + 1))![0];
        out += decodeByte(parseInt(m, 8));
        i += 1 + m.length;
      } else if (n === '\r' || n === '\n') {
        i += n === '\r' && s[i + 2] === '\n' ? 3 : 2;
      } else {
        i += 1;
      }
      continue;
    }
    if (c === '(') depth++;
    if (c === ')') {
      depth--;
      if (depth === 0) break;
    }
    out += decodeByte(c.charCodeAt(0));
    i++;
  }
  return [out, i + 1];
}

/** Text of one content stream: one output line per text block / positioning operator. */
function contentText(cs: string): string {
  const out: string[] = [];
  let line = '';
  const flush = () => {
    if (line.trim()) out.push(line.replace(/\s+$/, ''));
    line = '';
  };
  let i = 0;
  while (i < cs.length) {
    const c = cs[i];
    if (c === '(') {
      const [t, j] = readLiteral(cs, i);
      line += t;
      i = j;
      continue;
    }
    if (c === '<' && cs[i + 1] !== '<') {
      const end = cs.indexOf('>', i);
      const hex = cs.slice(i + 1, end).replace(/\s/g, '');
      // Single-byte hex strings only; two-byte (CID) fonts can't be decoded without the font's cmap.
      if (hex.length % 2 === 0) for (let k = 0; k < hex.length; k += 2) line += decodeByte(parseInt(hex.slice(k, k + 2), 16));
      i = end + 1;
      continue;
    }
    // Operators that start a new line of text
    const op = /^(BT|ET|Td|TD|T\*|Tm|')(?![A-Za-z])/.exec(cs.slice(i, i + 3));
    if (op && /[\s\]>)]/.test(cs[i - 1] ?? ' ')) {
      flush();
      i += op[1].length;
      continue;
    }
    i++;
  }
  flush();
  return out.join('\n');
}

export function pdfText(buf: Buffer): string {
  const raw = buf.toString('latin1');
  const parts: string[] = [];
  const re = /stream\r?\n/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(raw))) {
    const start = m.index + m[0].length;
    const end = raw.indexOf('endstream', start);
    if (end < 0) break;
    const dictStart = raw.lastIndexOf('<<', m.index);
    const dict = raw.slice(dictStart, m.index);
    // Skip images and fonts
    if (/\/Subtype\s*\/(Image|Type1C|CIDFontType0C|OpenType)|\/Length1|\/Length2/.test(dict)) continue;
    let data = buf.subarray(start, end);
    if (/\/FlateDecode/.test(dict)) {
      try {
        data = inflateSync(data);
      } catch {
        try {
          data = inflateSync(buf.subarray(start, end - 1));
        } catch {
          continue;
        }
      }
    }
    const cs = data.toString('latin1');
    if (/\b(Tj|TJ)\b/.test(cs)) parts.push(contentText(cs));
  }
  return parts.join('\n');
}

/* ------------------------------ field parsing ------------------------------ */

const num = (s: string): number | undefined => {
  const t = s.replace(/[€£$]|USD|EUR|GBP/g, '').replace(/,/g, '').trim();
  return /^-?\d+(\.\d+)?$/.test(t) ? parseFloat(t) : undefined;
};

const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
function isoDate(s: string): string | undefined {
  let m = /(\d{4})-(\d{2})-(\d{2})/.exec(s);
  if (m) return `${m[1]}-${m[2]}-${m[3]}`;
  m = /(\d{1,2})[ -]([A-Za-z]{3})[a-z]*[ -,]+(\d{4})/.exec(s);
  if (m && MONTHS.includes(m[2].toLowerCase())) return `${m[3]}-${String(MONTHS.indexOf(m[2].toLowerCase()) + 1).padStart(2, '0')}-${m[1].padStart(2, '0')}`;
  m = /(\d{1,2})\/(\d{1,2})\/(\d{4})/.exec(s);
  if (m) return `${m[3]}-${m[1].padStart(2, '0')}-${m[2].padStart(2, '0')}`;
  return undefined;
}

function detectType(text: string): DocType | null {
  // 1. A title line ("INVOICE", "PURCHASE ORDER", "GOODS RECEIPT NOTE") is the strongest signal.
  for (const l of text.split('\n').map((x) => x.trim().toLowerCase())) {
    if (/^(goods receipt( note)?|goods received note|delivery note|grn)$/.test(l)) return 'grn';
    if (/^purchase order$/.test(l)) return 'po';
    if (/^(tax )?invoice$/.test(l)) return 'invoice';
  }
  // 2. Otherwise keywords anywhere in the text.
  const t = text.toLowerCase();
  if (/goods receipt|delivery note|grn no/.test(t)) return 'grn';
  if (/purchase order/.test(t)) return 'po';
  if (/invoice/.test(t)) return 'invoice';
  return null;
}

export function parseFields(text: string): Omit<Extraction, 'ok' | 'message'> {
  const lines = text.split('\n').map((l) => l.trim()).filter(Boolean);
  const detectedType = detectType(text);
  const fields: ExtractedFields = {};
  const conf: Record<string, number> = {};

  const label = (labels: string[]): string | undefined => {
    const re = new RegExp(`^(?:${labels.map((l) => l.replace(/[.*+?^${}()|[\]\\#]/g, '\\$&')).join('|')})\\s*:\\s*(.+)$`, 'i');
    for (const l of lines) {
      const m = re.exec(l);
      if (m && m[1].trim()) return m[1].trim();
    }
    return undefined;
  };
  const set = <K extends keyof ExtractedFields>(k: K, v: ExtractedFields[K] | undefined, c = 97) => {
    if (v === undefined || v === '') return;
    fields[k] = v;
    conf[k] = c;
  };

  const poNo = label(['PO Number', 'PO No', 'PO #', 'Purchase Order No', 'Purchase Order Number', 'Order No']);
  if (detectedType === 'po') set('number', poNo);
  else {
    set('poNo', poNo?.toUpperCase());
    set('number', detectedType === 'grn' ? label(['GRN No', 'GRN Number', 'Goods Receipt No', 'Delivery Note No']) : label(['Invoice No', 'Invoice Number', 'Invoice #']));
  }

  const dateRaw = detectedType === 'po' ? label(['PO Date', 'Order Date', 'Date']) : detectedType === 'grn' ? label(['Received Date', 'Receipt Date', 'Delivery Date', 'Date']) : label(['Invoice Date', 'Date']);
  set('date', dateRaw ? isoDate(dateRaw) : undefined);

  const supplier = label(['Supplier', 'Vendor', 'From']);
  if (supplier) set('supplier', supplier);
  else if (detectedType === 'invoice' && lines[0] && !/invoice/i.test(lines[0])) set('supplier', lines[0], 90);

  const cur = label(['Currency']);
  const curMatch = /\b(USD|EUR|GBP)\b/.exec(cur ?? '');
  if (curMatch) set('currency', curMatch[1] as Currency);
  else {
    const guess = /\b(EUR|GBP|USD)\b/.exec(text)?.[1] ?? (text.includes('€') ? 'EUR' : text.includes('£') ? 'GBP' : text.includes('$') ? 'USD' : undefined);
    set('currency', guess as Currency | undefined, 80);
  }

  set('terms', label(['Payment Terms', 'Terms']));
  const taxRate = label(['Tax Rate', 'VAT Rate']);
  set('taxRate', taxRate ? num(taxRate.replace('%', '')) : undefined);
  set('requester', label(['Requester', 'Requested By']));
  set('receivedBy', label(['Received By']));

  for (const l of lines) {
    let m = /^Subtotal\s*:?\s*(.+)$/i.exec(l);
    if (m) set('subtotal', num(m[1]));
    m = /^(?:Tax|VAT)(?:\s*\([^)]*\))?\s*:\s*(.+)$/i.exec(l);
    if (m) set('tax', num(m[1]));
    m = /^(?:Total|Total Due|Amount Due|Invoice Total)\s*:\s*(.+)$/i.exec(l);
    if (m) set('total', num(m[1]));
  }

  // Line items: the table under a header that mentions Description and Qty
  const items: ExtractedLine[] = [];
  const h = lines.findIndex((l) => /description/i.test(l) && /(qty|quantity)/i.test(l));
  let consistent = true;
  if (h >= 0) {
    const grnTable = /received/i.test(lines[h]);
    for (let i = h + 1; i < lines.length; i++) {
      const l = lines[i];
      if (/^(subtotal|total|tax|vat|note|notes|please|checked|approved|questions)\b/i.test(l)) break;
      const cells = l.split(/\s{2,}/).map((c) => c.trim()).filter(Boolean);
      const nums: number[] = [];
      while (cells.length > 1 && num(cells[cells.length - 1]) !== undefined) nums.unshift(num(cells.pop()!)!);
      if (!nums.length || !cells.length) continue;
      const description = cells.join(' ');
      if (grnTable) items.push({ description, qty: nums[nums.length - 1] });
      else {
        const [q, unit, amount] = nums;
        if (unit !== undefined && amount !== undefined && Math.abs(q * unit - amount) > 0.011) consistent = false;
        items.push({ description, qty: q, unitPrice: unit });
      }
    }
  }
  if (items.length) {
    conf.lines = consistent ? 95 : 72;
    if (fields.subtotal !== undefined) {
      const sum = items.reduce((s, x) => s + x.qty * (x.unitPrice ?? 0), 0);
      if (Math.abs(sum - fields.subtotal) > 0.011) conf.lines = Math.min(conf.lines, 70);
    }
  }

  // Overall confidence over the fields this type needs
  const need: string[] =
    detectedType === 'invoice' ? ['supplier', 'number', 'date', 'currency', 'lines', 'total'] : detectedType === 'po' ? ['supplier', 'number', 'date', 'lines'] : detectedType === 'grn' ? ['supplier', 'number', 'poNo', 'date', 'lines'] : ['number', 'lines'];
  if (detectedType === 'invoice' && fields.poNo) need.push('poNo');
  const confidence = Math.round(need.reduce((s, k) => s + (conf[k] ?? 0), 0) / need.length);

  return { detectedType, confidence, fields, fieldConfidence: conf, lines: items };
}

/* ------------------------------ entry point ------------------------------ */

const EMPTY: Omit<Extraction, 'message'> = { ok: false, detectedType: null, confidence: 0, fields: {}, fieldConfidence: {}, lines: [] };

export function extractDocument(buf: Buffer, mime: string, fileName: string): Extraction {
  const isPdf = mime === 'application/pdf' || /\.pdf$/i.test(fileName) || buf.subarray(0, 5).toString('latin1') === '%PDF-';
  if (!isPdf) {
    return { ...EMPTY, message: 'This is an image (scan or photo). The prototype has no OCR service, so it cannot read images: enter the fields by hand. The file stays attached.' };
  }
  let text = '';
  try {
    text = pdfText(buf);
  } catch {
    text = '';
  }
  const letters = (text.match(/[A-Za-z]/g) ?? []).length;
  if (letters < 20) {
    return { ...EMPTY, message: 'No readable text found in this PDF (it may be a scanned image, or use fonts the prototype cannot decode). Enter the fields by hand.' };
  }
  const parsed = parseFields(text);
  const found = Object.keys(parsed.fields).length;
  if (!parsed.detectedType && found < 2) {
    return { ...EMPTY, ...parsed, ok: false, message: 'The PDF has text, but it does not look like an invoice, purchase order or goods receipt. Check the type and enter the fields by hand.' };
  }
  return {
    ...parsed,
    ok: true,
    message: `Read ${found} field${found === 1 ? '' : 's'} and ${parsed.lines.length} line item${parsed.lines.length === 1 ? '' : 's'} from the PDF.`,
  };
}
