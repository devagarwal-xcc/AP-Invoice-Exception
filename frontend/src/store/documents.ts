/**
 * Uploaded documents: review form, checks, and what happens on confirm.
 *
 * Model: any document can arrive at any time. Documents are linked by PO number:
 *  - a PO becomes a PO record and links any goods receipt that was waiting for it;
 *  - a goods receipt is stored under its PO number (added to an earlier one for a partial delivery);
 *    if the PO is not in the system yet it waits, and links automatically when the PO arrives;
 *  - an invoice becomes an invoice record and the agent runs on it.
 * Whenever a PO or goods receipt arrives, open invoices on that PO are re-checked by the agent.
 * Every document is confirmed by a person first; nothing is created straight from the extraction.
 */
import type { AppData } from './state';
import type { Currency, DocRecord, DocType, Invoice } from '../types';
import { AGENT, addFeed, logAudit, runAgent, type ActorRef } from './ops';
import { buildLines, netDays, totals } from './invoiceMath';
import { isOpen } from '../agent/engine';
import { DAY, fmtMoney, round2 } from '../agent/format';
import { PEOPLE } from '../data/people';

export const DOC_TYPE_LABEL: Record<DocType, string> = { invoice: 'Invoice', po: 'Purchase order', grn: 'Goods receipt' };
export const DOC_NUMBER_LABEL: Record<DocType, string> = { invoice: 'Supplier invoice number', po: 'PO number', grn: 'GRN number' };
export const SOURCES: Record<DocType, string[]> = {
  invoice: ['Supplier email', 'Supplier portal', 'Paper scan'],
  po: ['Procurement', 'ERP export'],
  grn: ['Warehouse', 'Requester confirmation'],
};
export const NEW_VENDOR = '__new';
const CURRENCIES: Currency[] = ['USD', 'EUR', 'GBP'];

export interface FormLine {
  description: string;
  qty: number;
  /** Ignored for goods receipts */
  unitPrice: number;
}

export interface DocForm {
  type: DocType;
  source: string;
  /** Existing vendor id, NEW_VENDOR, or '' (none chosen) */
  vendorId: string;
  newVendor: { name: string; currency: Currency; email: string };
  number: string;
  /** Invoice / GRN: the PO it refers to */
  poNo: string;
  date: string; // yyyy-mm-dd
  currency: Currency;
  terms: string;
  taxRate: number; // percent
  requester: string;
  receivedBy: string;
  lines: FormLine[];
  /** Fields the person changed from what was read (they count as fully confident) */
  edited: string[];
}

export interface Check {
  tone: 'error' | 'warning' | 'ok';
  text: string;
}

/* ------------------------------ helpers ------------------------------ */

const norm = (s: string) =>
  s
    .toLowerCase()
    .replace(/[.,&()]/g, ' ')
    .replace(/\b(inc|ltd|llc|gmbh|bv|sa|ab|co|corp|limited|the)\b/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();

/** Finds an existing supplier for a name read from a document. */
export function matchVendor(s: AppData, name?: string): string {
  if (!name) return '';
  const n = norm(name);
  if (!n) return '';
  const vendors = Object.values(s.vendors);
  return (vendors.find((v) => norm(v.name) === n) ?? vendors.find((v) => norm(v.name).startsWith(n) || n.startsWith(norm(v.name))))?.id ?? '';
}

export const isoToday = (now = Date.now()) => new Date(now).toISOString().slice(0, 10);
const dateTs = (iso: string) => new Date(`${iso}T12:00:00`).getTime();
const validDate = (iso: string) => /^\d{4}-\d{2}-\d{2}$/.test(iso) && !isNaN(dateTs(iso));
const normPo = (po: string) => po.trim().toUpperCase();

/** GRN numbers stored under a PO (several when deliveries were added together). */
export const grnNumbers = (s: AppData, poNo: string) => (s.grns[poNo]?.no ?? '').split(' + ').filter(Boolean);

export function formTotals(form: DocForm) {
  const subtotal = round2(form.lines.reduce((t, l) => t + (Number(l.qty) || 0) * (Number(l.unitPrice) || 0), 0));
  const tax = round2(subtotal * ((Number(form.taxRate) || 0) / 100));
  return { subtotal, tax, total: round2(subtotal + tax) };
}

const usableLines = (form: DocForm) => form.lines.filter((l) => l.description.trim());

/** Pre-fills the review form from what was read, the matched supplier and the PO already in the system. */
export function initialForm(s: AppData, doc: DocRecord, type: DocType = doc.type): DocForm {
  const e = doc.extraction;
  const f = e.fields;
  const poNo = type === 'po' ? '' : normPo(f.poNo ?? '');
  const po = poNo ? s.pos[poNo] : undefined;
  const vendorId = matchVendor(s, f.supplier) || po?.vendorId || (f.supplier ? NEW_VENDOR : '');
  const vendor = vendorId && vendorId !== NEW_VENDOR ? s.vendors[vendorId] : undefined;
  const meta = vendor ? s.catalog.vendorMeta[vendor.id] : undefined;
  let lines: FormLine[] = e.lines.map((l) => ({ description: l.description, qty: l.qty, unitPrice: l.unitPrice ?? 0 }));
  if (!lines.length && type === 'grn' && po) lines = po.lines.map((l) => ({ description: l.description, qty: l.qty, unitPrice: 0 }));
  if (!lines.length) lines = [{ description: '', qty: 1, unitPrice: 0 }];
  const currency = f.currency ?? vendor?.currency ?? 'USD';
  return {
    type,
    source: doc.source && SOURCES[type].includes(doc.source) ? doc.source : SOURCES[type][0],
    vendorId,
    newVendor: { name: vendorId === NEW_VENDOR ? f.supplier ?? '' : '', currency, email: '' },
    number: type === 'po' ? normPo(f.number ?? '') : f.number ?? '',
    poNo,
    date: f.date ?? isoToday(),
    currency,
    terms: f.terms ?? meta?.terms ?? 'Net 30',
    taxRate: f.taxRate ?? (meta ? Math.round(meta.tax * 100) : 0),
    requester: f.requester && PEOPLE[f.requester] ? f.requester : po?.requester ?? meta?.requester ?? '',
    receivedBy: f.receivedBy ?? '',
    lines,
    edited: [],
  };
}

/** Confidence of the confirmed data: fields the person typed or changed count as 100. */
export function formConfidence(doc: DocRecord, form: DocForm): number {
  const keys = form.type === 'invoice' ? ['supplier', 'number', 'date', 'currency', 'lines', 'total'] : form.type === 'po' ? ['supplier', 'number', 'date', 'lines'] : ['number', 'poNo', 'date', 'lines'];
  const fc = doc.extraction.fieldConfidence;
  const vals = keys.map((k) => (form.edited.includes(k) || form.edited.includes(k === 'total' ? 'lines' : k) || fc[k] === undefined ? 100 : fc[k]));
  return Math.max(40, Math.round(vals.reduce((a, b) => a + b, 0) / vals.length));
}

/* ------------------------------ checks ------------------------------ */

/** Live checks for the review screen. Errors block confirming; warnings explain what the agent will do. */
export function checkForm(s: AppData, doc: DocRecord, form: DocForm): Check[] {
  const out: Check[] = [];
  const err = (text: string) => out.push({ tone: 'error', text });
  const warn = (text: string) => out.push({ tone: 'warning', text });
  const ok = (text: string) => out.push({ tone: 'ok', text });
  const number = form.type === 'po' ? normPo(form.number) : form.number.trim();
  const poNo = form.type === 'po' ? number : normPo(form.poNo);
  const po = poNo ? s.pos[poNo] : undefined;
  const lines = usableLines(form);
  const vendorName = form.vendorId === NEW_VENDOR ? form.newVendor.name.trim() : s.vendors[form.vendorId]?.name;

  if (!number) err(`Enter the ${DOC_NUMBER_LABEL[form.type].toLowerCase()}.`);
  if (!validDate(form.date)) err('Enter a valid date.');
  if (!lines.length) err('Add at least one line item.');
  if (lines.some((l) => !(Number(l.qty) > 0))) err('Every line needs a quantity above 0.');
  if (form.type !== 'grn' && lines.some((l) => !(Number(l.unitPrice) >= 0))) err('Unit prices cannot be negative.');
  if (form.type !== 'grn' && !form.vendorId) err('Choose the supplier.');
  if (form.vendorId === NEW_VENDOR) {
    if (!form.newVendor.name.trim()) err('Enter the new supplier’s name.');
    else if (matchVendor(s, form.newVendor.name)) warn(`A supplier called ${s.vendors[matchVendor(s, form.newVendor.name)].name} already exists: choose it instead of creating a new one.`);
    else ok(`New supplier "${form.newVendor.name.trim()}" will be created.`);
  }

  const notOnPo = po ? lines.filter((l) => !po.lines.some((p) => p.description === l.description.trim())) : [];
  const openOnPo = (p: string) => Object.values(s.invoices).filter((i) => i.poNo === p && isOpen(i) && !i.approval);

  if (form.type === 'invoice') {
    if (!poNo) warn('No PO number: the agent will flag Missing PO and ask the requester for one.');
    else if (!po) warn(`${poNo} is not in the system yet: the agent will flag Missing PO. Upload the PO later and this invoice is re-checked automatically.`);
    else {
      if (form.vendorId && form.vendorId !== NEW_VENDOR && po.vendorId !== form.vendorId) warn(`${poNo} belongs to ${s.vendors[po.vendorId]?.name}, not ${vendorName}.`);
      else ok(`${poNo} found (requester ${po.requester}).`);
      const grns = grnNumbers(s, poNo);
      if (grns.length) ok(`Goods receipt ${grns.join(' + ')} found: the agent can run the full 3-way match.`);
      else warn(`No goods receipt for ${poNo} yet: the agent will flag Missing GRN until one is uploaded.`);
      notOnPo.forEach((l) => warn(`"${l.description.trim()}" is not a line on ${poNo} (descriptions must match the PO exactly).`));
    }
    const dup = Object.values(s.invoices).find((i) => i.vendorId === form.vendorId && i.vendorRef === number && i.status !== 'Rejected');
    if (dup && number) warn(`${number} is already in the system as ${dup.id}: the agent will hold it as a likely duplicate.`);
    const read = doc.extraction.fields.total;
    const t = formTotals(form);
    if (read !== undefined && Math.abs(read - t.total) > 0.01) warn(`The line items add up to ${fmtMoney(t.total, form.currency)}, but the document total reads ${fmtMoney(read, form.currency)}. Check quantities, prices and the tax rate.`);
    const v = s.vendors[form.vendorId];
    if (v && v.currency !== form.currency) warn(`${v.name} normally invoices in ${v.currency}, this invoice is in ${form.currency}.`);
  }

  if (form.type === 'po' && number) {
    if (s.pos[number]) err(`${number} already exists in the system.`);
    else {
      const waiting = grnNumbers(s, number);
      if (waiting.length) ok(`Goods receipt ${waiting.join(' + ')} is waiting for this PO: it will be linked.`);
      const inv = openOnPo(number);
      if (inv.length) ok(`${inv.map((i) => i.id).join(', ')} refer${inv.length === 1 ? 's' : ''} to this PO: the agent will re-check ${inv.length === 1 ? 'it' : 'them'}.`);
    }
  }

  if (form.type === 'grn') {
    if (!poNo) err('Enter the PO number this goods receipt belongs to.');
    else {
      if (number && grnNumbers(s, poNo).includes(number)) err(`${number} is already recorded against ${poNo}.`);
      else if (number && Object.values(s.grns).some((g) => g.no.split(' + ').includes(number))) err(`${number} is already recorded against another PO.`);
      if (!po) warn(`${poNo} is not in the system yet: the goods receipt will wait and link automatically when the PO is uploaded.`);
      else {
        ok(`${poNo} found (${s.vendors[po.vendorId]?.name}).`);
        if (form.vendorId && form.vendorId !== NEW_VENDOR && form.vendorId !== po.vendorId) warn(`${poNo} belongs to ${s.vendors[po.vendorId]?.name}, not ${vendorName}.`);
        notOnPo.forEach((l) => warn(`"${l.description.trim()}" is not a line on ${poNo} (descriptions must match the PO exactly).`));
        lines.forEach((l) => {
          const p = po.lines.find((x) => x.description === l.description.trim());
          if (p && l.qty > p.qty) warn(`More "${l.description.trim()}" received (${l.qty}) than ordered (${p.qty}).`);
        });
      }
      const prev = grnNumbers(s, poNo);
      if (prev.length) ok(`${poNo} already has ${prev.join(' + ')}: received quantities will be added together (partial delivery).`);
      const inv = openOnPo(poNo);
      if (inv.length && po) ok(`${inv.map((i) => i.id).join(', ')} on ${poNo} will be re-checked by the agent.`);
    }
  }
  return out;
}

/* ------------------------------ confirm ------------------------------ */

export interface ConfirmResult {
  ok: boolean;
  error?: string;
  /** Created invoice (type invoice) */
  invoiceId?: string;
  /** Invoices re-checked because a PO or goods receipt arrived */
  rechecked: string[];
  /** What happened, for the toast */
  summary: string;
}

function ensureVendor(s: AppData, form: DocForm, doc: DocRecord, actor: ActorRef, now: number): string | undefined {
  if (form.vendorId !== NEW_VENDOR) return form.vendorId || undefined;
  const name = form.newVendor.name.trim();
  let id = name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'supplier';
  for (let k = 2; s.vendors[id]; k++) id = `${id}-${k}`;
  const currency = CURRENCIES.includes(form.newVendor.currency) ? form.newVendor.currency : form.currency;
  s.vendors[id] = { id, name, currency, contact: 'Accounts Receivable team', email: form.newVendor.email.trim(), country: '', address: '', refPrefix: '' };
  s.catalog.vendorMeta[id] = { tax: (Number(form.taxRate) || 0) / 100, terms: form.terms || 'Net 30', requester: form.requester || 'Sophie Martin' };
  logAudit(s, doc.id, actor, 'Supplier created', `${name} (${currency}) added from ${doc.fileName}`, now);
  return id;
}

/** Re-runs the agent on open invoices of a PO after a PO or goods receipt arrived. */
export function recheckInvoicesForPO(s: AppData, poNo: string, what: string, actor: ActorRef, now: number): string[] {
  const ids: string[] = [];
  Object.values(s.invoices).forEach((inv, k) => {
    if (inv.poNo !== poNo || inv.status === 'Processing' || !isOpen(inv) || inv.approval) return;
    if (inv.status === 'On hold' && inv.heldBy && inv.heldBy !== 'Agent') return;
    const before = inv.exceptionType ?? inv.status;
    inv.awaitingReply = false;
    inv.humanLocked = false;
    inv.manualReview = false;
    s.threads.filter((t) => t.invoiceId === inv.id && t.status !== 'Closed' && t.status !== 'Replied').forEach((t) => (t.status = 'Closed'));
    logAudit(s, inv.id, actor, `${what} linked`, `Uploaded document linked to ${poNo}; 3-way match re-run`, now + k);
    runAgent(s, inv, now + k + 1, { reason: `${what} uploaded` });
    const after = inv.status === 'Matched' ? (inv.approval === 'auto' ? 'Matched · auto-approved' : 'Matched') : inv.exceptionType ?? inv.status;
    addFeed(s, inv.status === 'Matched' ? 'resolve' : 'process', `Re-checked ${inv.id} after ${what} arrived: ${before} → ${after}`, inv.id, 'Agent', now + k + 1);
    ids.push(inv.id);
  });
  return ids;
}

/** Creates the record a confirmed document stands for. Invoices are created as Processing: the caller runs the agent. */
export function confirmDocumentDraft(s: AppData, docId: string, form: DocForm, actor: ActorRef, now: number): ConfirmResult {
  const doc = s.documents.find((d) => d.id === docId);
  if (!doc) return { ok: false, error: `${docId} not found`, rechecked: [], summary: '' };
  if (doc.status !== 'needs_review') return { ok: false, error: `${docId} is already ${doc.status === 'discarded' ? 'discarded' : 'confirmed'}`, rechecked: [], summary: '' };
  const firstError = checkForm(s, doc, form).find((c) => c.tone === 'error');
  if (firstError) return { ok: false, error: firstError.text, rechecked: [], summary: '' };

  const vendorId = ensureVendor(s, form, doc, actor, now);
  const lines = usableLines(form).map((l) => ({ description: l.description.trim(), qty: Number(l.qty), unitPrice: Number(l.unitPrice) || 0 }));
  const number = form.type === 'po' ? normPo(form.number) : form.number.trim();
  const poNo = form.type === 'po' ? number : normPo(form.poNo);
  const ts = dateTs(form.date);
  const by = `${actor.name} (${actor.role})`;

  doc.type = form.type;
  doc.source = form.source;
  doc.number = number;
  doc.poNo = poNo || undefined;
  doc.vendorId = vendorId;
  doc.confirmedBy = actor.name;
  doc.confirmedAt = now;
  doc.note = undefined;

  let rechecked: string[] = [];
  let summary = '';
  let invoiceId: string | undefined;

  if (form.type === 'po') {
    s.pos[number] = { no: number, vendorId: vendorId!, requester: form.requester || s.catalog.vendorMeta[vendorId!]?.requester || 'Unknown requester', createdAt: ts, lines };
    doc.status = 'linked';
    doc.recordRef = number;
    logAudit(s, doc.id, actor, `${number} created from upload`, `${lines.length} line${lines.length === 1 ? '' : 's'}, requester ${s.pos[number].requester}; source: ${form.source}`, now);
    addFeed(s, 'receive', `${actor.name.split(' ')[0]} uploaded ${number} (${s.vendors[vendorId!]?.name})`, undefined, actor.name, now);
    // Goods receipts that were waiting for this PO
    s.documents
      .filter((d) => d.type === 'grn' && d.status === 'waiting' && d.poNo === number)
      .forEach((d) => {
        d.status = 'linked';
        d.note = undefined;
        logAudit(s, d.id, AGENT, `Linked to ${number}`, `The PO arrived (${doc.id}); goods receipt ${d.number} is now linked`, now + 1);
      });
    rechecked = recheckInvoicesForPO(s, number, number, AGENT, now + 2);
    summary = `${number} saved${grnNumbers(s, number).length ? ` and linked to ${grnNumbers(s, number).join(' + ')}` : ''}`;
  }

  if (form.type === 'grn') {
    const prev = s.grns[poNo];
    if (prev) {
      for (const l of lines) {
        const m = prev.lines.find((x) => x.description === l.description);
        if (m) m.qtyReceived += l.qty;
        else prev.lines.push({ description: l.description, qtyReceived: l.qty });
      }
      prev.no = `${prev.no} + ${number}`;
      prev.receivedAt = Math.max(prev.receivedAt, ts);
    } else {
      s.grns[poNo] = { no: number, poNo, receivedAt: ts, postedBy: `${form.receivedBy || form.source} · uploaded by ${actor.name}`, lines: lines.map((l) => ({ description: l.description, qtyReceived: l.qty })) };
    }
    const poExists = !!s.pos[poNo];
    doc.status = poExists ? 'linked' : 'waiting';
    doc.recordRef = number;
    doc.note = poExists ? undefined : `Waiting for ${poNo}`;
    logAudit(s, doc.id, actor, `${number} recorded from upload`, `Goods receipt against ${poNo}${prev ? ' (added to the earlier delivery)' : ''}; source: ${form.source}${form.receivedBy ? `, received by ${form.receivedBy}` : ''}${poExists ? '' : `; ${poNo} not in the system yet, waiting`}`, now);
    addFeed(s, 'receive', `${actor.name.split(' ')[0]} uploaded goods receipt ${number} for ${poNo}`, undefined, actor.name, now);
    if (poExists) rechecked = recheckInvoicesForPO(s, poNo, number, AGENT, now + 1);
    summary = poExists ? `${number} linked to ${poNo}` : `${number} saved, waiting for ${poNo}`;
  }

  if (form.type === 'invoice') {
    const id = `INV-${s.counters.invoice++}`;
    const vendor = s.vendors[vendorId!];
    const meta = s.catalog.vendorMeta[vendorId!];
    const po = poNo ? s.pos[poNo] : undefined;
    const invLines = buildLines(id, lines.map((l) => [l.description, l.qty, l.unitPrice]));
    const taxRate = (Number(form.taxRate) || 0) / 100;
    const t = totals(invLines, taxRate);
    const inv: Invoice = {
      id,
      vendorId: vendorId!,
      vendorRef: number,
      currency: form.currency,
      invoiceDate: ts,
      receivedAt: now,
      dueDate: ts + netDays(form.terms) * DAY,
      terms: form.terms || meta?.terms || 'Net 30',
      poNo: poNo || null,
      requester: form.requester || po?.requester || meta?.requester || 'Sophie Martin',
      lines: invLines,
      taxRate,
      ...t,
      extractionConfidence: formConfidence(doc, form),
      status: 'Processing',
      approval: null,
      exceptionType: null,
      hadException: false,
      escalated: false,
      awaitingReply: false,
      manualReview: false,
      humanLocked: false,
      draft: null,
      cls: null,
      milestones: { received: now },
    };
    s.invoices[id] = inv;
    doc.status = 'linked';
    doc.recordRef = id;
    invoiceId = id;
    const edits = form.edited.length ? `; ${form.edited.length} field${form.edited.length === 1 ? '' : 's'} corrected by ${actor.name.split(' ')[0]}` : '';
    logAudit(s, doc.id, actor, `${id} created from upload`, `Invoice ${number} from ${vendor.name}; source: ${form.source}${edits}`, now);
    logAudit(s, id, actor, 'Invoice uploaded', `${doc.fileName} uploaded by ${by} (source: ${form.source}); fields reviewed and confirmed${edits}`, now);
    addFeed(s, 'receive', `${actor.name.split(' ')[0]} uploaded ${id} from ${vendor.name} (${fmtMoney(t.total, form.currency)})`, id, actor.name, now);
    summary = `${id} created: the agent is processing it`;
  }

  return { ok: true, invoiceId, rechecked, summary };
}

/** Creates a document record from an upload response. */
export function newDocRecord(s: AppData, res: { fileId: string; fileName: string; mime: string; size: number; extraction: DocRecord['extraction'] }, actor: ActorRef, now: number, type?: DocType): DocRecord {
  const t = type ?? res.extraction.detectedType ?? 'invoice';
  const doc: DocRecord = {
    id: `DOC-${String(s.counters.doc++).padStart(4, '0')}`,
    type: t,
    fileId: res.fileId,
    fileName: res.fileName,
    mime: res.mime,
    size: res.size,
    source: SOURCES[t][0],
    uploadedBy: actor.name,
    uploadedAt: now,
    status: 'needs_review',
    extraction: res.extraction,
  };
  s.documents.unshift(doc);
  logAudit(s, doc.id, actor, 'Document uploaded', `${res.fileName} (${DOC_TYPE_LABEL[t].toLowerCase()}${res.extraction.detectedType ? ', detected automatically' : ''}); ${res.extraction.ok ? `read automatically, confidence ${res.extraction.confidence}%` : 'could not be read automatically'}`, now);
  return doc;
}
