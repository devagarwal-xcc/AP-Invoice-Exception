/**
 * Reads what it can from an uploaded file. Deterministic and conservative (design doc: never invent a
 * field; a missing value stays missing and is shown to the reviewer as "not found").
 *
 * - Text PDFs: text layer via unpdf (PDF.js), then labelled-field patterns.
 * - Images / scanned PDFs: no OCR in this prototype (the doc plans PaddleOCR / a vision LLM), so the
 *   result is ok:false and the reviewer types the fields by hand.
 */
import { extractText, getDocumentProxy } from 'unpdf';
import type { Currency, DocType, ExtractedLine, Extraction } from '../src/types';

const num = (x: string) => parseFloat(x.replace(/,/g, ''));
const CUR: Record<string, Currency> = { $: 'USD', '€': 'EUR', '£': 'GBP', USD: 'USD', EUR: 'EUR', GBP: 'GBP' };
const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];

function toIso(raw: string): string | undefined {
  let m = raw.match(/(\d{4})-(\d{2})-(\d{2})/);
  if (m) return m[0];
  m = raw.match(/(\d{1,2})[./-](\d{1,2})[./-](\d{4})/);
  if (m) return `${m[3]}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}`; // day first (EU style)
  m = raw.match(/(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?,?\s+(\d{4})/);
  if (m && MONTHS.includes(m[2].toLowerCase())) return `${m[3]}-${String(MONTHS.indexOf(m[2].toLowerCase()) + 1).padStart(2, '0')}-${m[1].padStart(2, '0')}`;
  return undefined;
}

export function detectType(text: string): DocType | undefined {
  const score: Record<DocType, number> = {
    invoice: (text.match(/\binvoice\b/gi)?.length ?? 0) + (/tax invoice|invoice (no|number|#)/i.test(text) ? 3 : 0),
    po: (text.match(/purchase order/gi)?.length ?? 0) * 2 + (/\bPO (no|number|#)/i.test(text) ? 3 : 0),
    grn: (text.match(/goods receipt|delivery note|received note/gi)?.length ?? 0) * 2 + (/\bGRN\b/.test(text) ? 3 : 0),
  };
  const best = (Object.keys(score) as DocType[]).sort((a, b) => score[b] - score[a])[0];
  return score[best] > 0 ? best : undefined;
}

export async function pdfText(buf: Buffer): Promise<string> {
  const pdf = await getDocumentProxy(new Uint8Array(buf));
  const { text } = await extractText(pdf, { mergePages: true });
  return text;
}

export function parseFields(text: string, vendorNames: string[], hint?: DocType): Extraction {
  const t = text.replace(/\r/g, '');
  const detectedType = hint ?? detectType(t);
  const fields: Extraction['fields'] = {};
  const conf: Record<string, number> = {};
  const set = <K extends keyof Extraction['fields']>(k: K, v: Extraction['fields'][K], c: number) => {
    fields[k] = v;
    conf[k] = c;
  };

  const lower = t.toLowerCase();
  const sup = vendorNames.find((n) => lower.includes(n.toLowerCase()));
  if (sup) set('supplier', sup, 95);

  let m: RegExpMatchArray | null;
  const po = t.match(/\bPO[-\s]?(\d{3,})\b/i);
  if (po) set('poNo', `PO-${po[1]}`, 95);

  if (detectedType === 'po') m = t.match(/(?:PO|purchase order)\s*(?:no\.?|number|#)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]{2,})/i);
  else if (detectedType === 'grn') m = t.match(/\b(GRN[-\s]?\d+)\b/i) ?? t.match(/(?:GRN|receipt|delivery note)\s*(?:no\.?|number|#)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]{2,})/i);
  else m = t.match(/invoice\s*(?:no\.?|number|#)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]{2,})/i);
  if (m) set('number', m[1].replace(/\s+/g, '-').toUpperCase(), 95);

  m = t.match(/(?:invoice date|date of issue|po date|order date|received(?: date)?|delivery date|date)\s*[:\-]?\s*([0-9A-Za-z ,./-]{6,20})/i);
  const d = m ? toIso(m[1]) : toIso(t);
  if (d) set('date', d, m ? 90 : 60);

  const totals = [...t.matchAll(/total(?:\s+(?:due|amount|payable))?\s*[:\-]?\s*([$€£]|USD|EUR|GBP)?\s*([\d,]+\.\d{2})/gi)].filter((x) => !/sub\s*$/i.test(t.slice(Math.max(0, x.index! - 4), x.index!)));
  if (totals.length) {
    const last = totals[totals.length - 1];
    set('total', num(last[2]), 90);
    if (last[1]) set('currency', CUR[last[1].toUpperCase()] ?? CUR[last[1]], 95);
  }
  if (!fields.currency) {
    const c = t.match(/([$€£])\s?\d/) ?? t.match(/\b(USD|EUR|GBP)\b/);
    if (c) set('currency', CUR[c[1]], 75);
  }
  m = t.match(/\b(\d+\s*\/\s*\d+\s*net\s*\d+|net\s*\d+)\b/i);
  if (m) set('terms', m[1].replace(/\s+/g, ' ').replace(/net/i, 'Net').replace(/\s*\/\s*/g, '/'), 90);
  m = t.match(/(?:vat|tax|gst)[^\d%\n]{0,20}(\d+(?:\.\d+)?)\s*%/i);
  if (m) set('taxRate', parseFloat(m[1]), 90);
  m = t.match(/(?:requester|requested by|buyer|ordered by)\s*[:\-]?\s*([A-Z][a-z]+(?: [A-Z][a-z]+)+)/);
  if (m) set('requester', m[1], 85);
  m = t.match(/received by\s*[:\-]?\s*([^\n]{3,40})/i);
  if (m) set('receivedBy', m[1].trim(), 80);

  // Line items: "description qty unit amount" (invoice/PO) or "description qty" under a Qty header (GRN).
  const lines: ExtractedLine[] = [];
  let checked = 0;
  for (const raw of t.split('\n')) {
    const ln = raw.trim();
    const full = ln.match(/^(.{3,}?)\s+(\d+(?:\.\d+)?)\s+[$€£]?\s?([\d,]+\.\d{2})\s+[$€£]?\s?([\d,]+\.\d{2})$/);
    if (full && detectedType !== 'grn') {
      const qty = parseFloat(full[2]);
      const unit = num(full[3]);
      lines.push({ description: full[1].trim(), qty, unitPrice: unit });
      if (Math.abs(qty * unit - num(full[4])) < 0.02) checked++;
    } else if (detectedType === 'grn') {
      const g = ln.match(/^(.{3,}?)\s+(?:\d+(?:\.\d+)?\s+)?(\d+(?:\.\d+)?)$/);
      if (g && /[A-Za-z]{3}/.test(g[1]) && !g[1].includes(':') && !/^(page|total|qty|date|received|goods|grn|po|supplier)/i.test(g[1])) lines.push({ description: g[1].trim(), qty: parseFloat(g[2]), unitPrice: 0 });
    }
  }
  if (lines.length) conf.lines = detectedType === 'grn' ? 70 : checked === lines.length ? 95 : 70;

  const keys = ['number', 'date', 'supplier', 'poNo', 'lines'];
  const found = keys.filter((k) => conf[k] !== undefined);
  const confidence = Math.round(found.reduce((a, k) => a + conf[k], 0) / Math.max(1, found.length));
  const ok = t.trim().length > 30 && !!(fields.number || fields.total || lines.length);
  return {
    ok,
    confidence: ok ? confidence : 0,
    detectedType,
    fields,
    lines: lines.length ? lines : undefined,
    fieldConfidence: conf,
    message: ok ? `Found ${found.length} of ${keys.length} key fields${lines.length ? ` and ${lines.length} line item${lines.length === 1 ? '' : 's'}` : ''}.` : 'The text could not be read reliably.',
  };
}

export const manualOnly = (why: string): Extraction => ({ ok: false, confidence: 0, message: why, fields: {}, fieldConfidence: {} });
