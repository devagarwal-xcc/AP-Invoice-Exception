/**
 * Uploaded-document logic: review-form helpers and the mutators that turn a confirmed document into a
 * PO, goods receipt or invoice, link them by PO number and re-run the agent on invoices that were waiting.
 * Pure functions over AppData (immer drafts), like ops.ts.
 */
import type { AppData } from './state';
import type { Currency, DocRecord, DocType, Invoice, Vendor } from '../types';
import { buildLines, netDays, totals } from './invoiceMath';
import { AGENT, addFeed, isLocked, logAudit, notify, pushToast, runAgent, userActor } from './ops';
import { DAY, fmtMoney } from '../agent/format';

export const NEW_VENDOR = '__new__';
export const DOC_TYPE_LABEL: Record<DocType, string> = { invoice: 'Invoice', po: 'Purchase order', grn: 'Goods receipt' };
export const DOC_NUMBER_LABEL: Record<DocType, string> = { invoice: 'Invoice number', po: 'PO number', grn: 'GRN number' };
export const SOURCES: Record<DocType, string[]> = {
  invoice: ['AP mailbox', 'Supplier portal', 'Scanned paper', 'Manual upload'],
  po: ['ERP export', 'Buyer email', 'Manual upload'],
  grn: ['Warehouse system', 'Warehouse email', 'Manual upload'],
};

export interface FormLine {
  description: string;
  qty: number;
  unitPrice: number;
}
export interface DocForm {
  type: DocType;
  vendorId: string;
  newVendor: { name: string; currency: Currency; email: string };
  number: string;
  poNo: string;
  date: string; // yyyy-mm-dd
  receivedBy: string;
  currency: Currency;
  terms: string;
  taxRate: number; // percent
  requester: string;
  source: string;
  lines: FormLine[];
  /** Field keys the person changed (they stop being flagged). */
  edited: string[];
}
export interface FormCheck {
  tone: 'error' | 'warning' | 'ok';
  text: string;
}

const isoDay = (ts: number) => new Date(ts).toISOString().slice(0, 10);
const parseDay = (d: string) => (d ? Date.parse(`${d}T12:00:00Z`) : Date.now());
const normPo = (p: string) => p.trim().toUpperCase();
const norm = (x: string) => x.trim().toLowerCase();

export function initialForm(s: AppData, doc: DocRecord, typeOverride?: DocType): DocForm {
  const type = typeOverride ?? doc.type;
  const e = doc.extraction;
  const f = e.fields;
  const vendor = f.supplier ? Object.values(s.vendors).find((v) => norm(v.name) === norm(f.supplier!)) : undefined;
  const poNo = f.poNo ?? '';
  const po = poNo ? s.pos[normPo(poNo)] : undefined;
  const meta = vendor ? s.catalog.vendorMeta[vendor.id] : undefined;
  const lines: FormLine[] = e.lines?.length ? e.lines.map((l) => ({ ...l, unitPrice: type === 'grn' ? 0 : l.unitPrice })) : [{ description: '', qty: 1, unitPrice: 0 }];
  return {
    type,
    vendorId: vendor?.id ?? '',
    newVendor: { name: '', currency: f.currency ?? 'USD', email: '' },
    number: type === 'po' && !f.number && f.poNo ? f.poNo : (f.number ?? ''),
    poNo: type === 'po' ? '' : poNo,
    date: f.date ?? isoDay(Date.now()),
    receivedBy: f.receivedBy ?? '',
    currency: f.currency ?? vendor?.currency ?? 'USD',
    terms: f.terms ?? meta?.terms ?? 'Net 30',
    taxRate: f.taxRate ?? (meta ? Math.round(meta.tax * 100) : 0),
    requester: f.requester ?? po?.requester ?? meta?.requester ?? '',
    source: 'Manual upload',
    lines,
    edited: [],
  };
}

export function formTotals(form: DocForm) {
  const subtotal = Math.round(form.lines.reduce((t, l) => t + (Number(l.qty) || 0) * (Number(l.unitPrice) || 0), 0) * 100) / 100;
  const rate = Number.isFinite(form.taxRate) ? form.taxRate : 0;
  const tax = Math.round(subtotal * rate) / 100;
  return { subtotal, tax, total: Math.round((subtotal + tax) * 100) / 100 };
}

/** GRN numbers posted against a PO (several partial receipts are stored as "A + B"). */
export function grnNumbers(s: AppData, poNo: string): string[] {
  const g = s.grns[normPo(poNo)];
  return g ? g.no.split(' + ') : [];
}

export function checkForm(s: AppData, doc: DocRecord, form: DocForm): FormCheck[] {
  const out: FormCheck[] = [];
  const err = (text: string) => out.push({ tone: 'error', text });
  const warn = (text: string) => out.push({ tone: 'warning', text });
  const ok = (text: string) => out.push({ tone: 'ok', text });
  const po = form.type !== 'po' && form.poNo.trim() ? s.pos[normPo(form.poNo)] : undefined;
  const number = form.number.trim();

  if (!number) err(`Enter the ${DOC_NUMBER_LABEL[form.type].toLowerCase()}.`);
  if (form.vendorId === NEW_VENDOR) {
    if (!form.newVendor.name.trim()) err('Enter the new supplier name.');
  } else if (!form.vendorId && form.type !== 'grn' && !po) {
    err('Choose the supplier.');
  }
  if (form.type === 'po') {
    if (number && s.pos[normPo(number)]) err(`${normPo(number)} already exists.`);
    if (!form.requester) err('Choose the requester.');
  }
  if (form.type === 'grn' && !form.poNo.trim()) err('Enter the PO number so the receipt can be linked.');

  const lines = form.lines;
  if (!lines.length || lines.every((l) => !l.description.trim())) err('Add at least one line item.');
  lines.forEach((l, i) => {
    if (!l.description.trim() && lines.length > 1) err(`Line ${i + 1} has no description.`);
    if (!(Number(l.qty) > 0)) err(`Line ${i + 1}: quantity must be above zero.`);
    if (form.type !== 'grn' && !(Number(l.unitPrice) >= 0)) err(`Line ${i + 1}: enter the unit price.`);
  });
  if (form.type === 'invoice' && !Number.isFinite(form.taxRate)) err('Enter the tax rate (0 if none).');

  if (!out.some((c) => c.tone === 'error')) {
    if (form.type === 'invoice') {
      const vId = form.vendorId !== NEW_VENDOR ? form.vendorId || po?.vendorId : '';
      const vendorName = vId ? s.vendors[vId]?.name : undefined;
      if (vendorName && Object.values(s.invoices).some((i) => i.vendorId === vId && norm(i.vendorRef) === norm(number))) warn(`${vendorName} already has an invoice numbered ${number}. The agent will check for a duplicate.`);
      if (form.poNo.trim() && !po) warn(`${normPo(form.poNo)} is not in the system yet: the invoice will be flagged "Missing PO" until it is uploaded.`);
      else if (po && !s.grns[po.no]) warn(`No goods receipt for ${po.no} yet: the invoice will be flagged "Missing GRN".`);
      if (!form.poNo.trim()) warn('No PO number: the invoice will be flagged "Missing PO".');
      if (po && vId && po.vendorId !== vId) warn(`${po.no} belongs to ${s.vendors[po.vendorId]?.name}, not this supplier.`);
      const t = formTotals(form);
      const said = doc.extraction.fields.total;
      if (said !== undefined && Math.abs(said - t.total) > 0.01) warn(`Lines add up to ${fmtMoney(t.total, form.currency)} but the document says ${fmtMoney(said, form.currency)}.`);
    }
    if (form.type === 'grn') {
      if (!s.pos[normPo(form.poNo)]) warn(`${normPo(form.poNo)} is not in the system yet: this receipt will wait and link when the PO is uploaded.`);
      else ok(`Links to ${normPo(form.poNo)}.`);
    }
    if (parseDay(form.date) > Date.now() + DAY) warn('The date is in the future.');
    if (!out.some((c) => c.tone === 'warning')) ok('Everything needed is filled in and consistent.');
  }
  return out;
}

/* ---------------------------------------------------------------------- */
/* Mutators                                                               */
/* ---------------------------------------------------------------------- */

function recheckInvoicesOn(s: AppData, poNo: string, reason: string, now: number) {
  for (const inv of Object.values(s.invoices)) {
    if (inv.poNo !== poNo || isLocked(inv, now)) continue;
    runAgent(s, inv, now, { reason });
    addFeed(s, 'process', `Re-checked ${inv.id} after ${reason.toLowerCase()}`, inv.id, 'Agent', now);
  }
}

export function mConfirmDocument(s: AppData, docId: string, form: DocForm, now: number): { ok: boolean; invoiceId?: string } {
  const doc = s.documents.find((d) => d.id === docId);
  if (!doc || doc.status !== 'needs_review') return { ok: false };
  if (checkForm(s, doc, form).some((c) => c.tone === 'error')) return { ok: false };
  const actor = userActor(s.role);
  const number = form.number.trim();
  const poNo = form.poNo.trim() ? normPo(form.poNo) : undefined;
  const date = parseDay(form.date);

  // Resolve (or create) the supplier.
  let vendorId = form.vendorId;
  if (vendorId === NEW_VENDOR) {
    const name = form.newVendor.name.trim();
    vendorId = name.toLowerCase().replace(/[^a-z0-9]+/g, '').slice(0, 16) || `v${Object.keys(s.vendors).length + 1}`;
    while (s.vendors[vendorId]) vendorId += '2';
    const v: Vendor = { id: vendorId, name, currency: form.newVendor.currency, contact: name, email: form.newVendor.email.trim(), country: '', address: '', refPrefix: `${name.replace(/[^A-Za-z]/g, '').slice(0, 3).toUpperCase() || 'SUP'}-` };
    s.vendors[vendorId] = v;
    s.catalog.vendorMeta[vendorId] = { tax: (Number.isFinite(form.taxRate) ? form.taxRate : 0) / 100, terms: form.terms || 'Net 30', requester: form.requester };
  }
  const po = poNo ? s.pos[poNo] : undefined;
  if (!vendorId && po) vendorId = po.vendorId;

  doc.confirmedBy = actor.name;
  doc.confirmedAt = now;
  doc.source = form.source;
  doc.type = form.type;
  doc.number = number;
  doc.poNo = form.type === 'po' ? number.toUpperCase() : poNo;
  doc.vendorId = vendorId || undefined;
  logAudit(s, doc.id, actor, `${DOC_TYPE_LABEL[form.type]} reviewed and confirmed`, `${number}${doc.extraction.ok ? ` · read at ${doc.extraction.confidence}% confidence` : ' · entered by hand'}${form.edited.length ? `; corrected: ${form.edited.join(', ')}` : ''}`, now);

  if (form.type === 'po') {
    const no = number.toUpperCase();
    s.pos[no] = { no, vendorId, requester: form.requester, createdAt: date, lines: form.lines.map((l) => ({ description: l.description.trim(), qty: Number(l.qty), unitPrice: Number(l.unitPrice) })) };
    doc.status = 'linked';
    doc.recordRef = no;
    doc.poNo = no;
    for (const d of s.documents) {
      if (d.status === 'waiting' && d.poNo === no) {
        d.status = 'linked';
        d.note = undefined;
        logAudit(s, d.id, AGENT, `Linked to ${no}`, `${no} was uploaded as ${doc.id}`, now);
      }
    }
    addFeed(s, 'process', `${actor.name.split(' ')[0]} added ${no} (${s.vendors[vendorId]?.name})`, undefined, actor.name, now);
    recheckInvoicesOn(s, no, `${no} uploaded`, now);
    pushToast(s, 'success', `${no} saved`, 'Linked to any goods receipts and invoices waiting for it');
    return { ok: true };
  }

  if (form.type === 'grn') {
    const gl = form.lines.map((l) => ({ description: l.description.trim(), qtyReceived: Number(l.qty) }));
    const existing = s.grns[poNo!];
    if (existing) {
      existing.no = `${existing.no} + ${number}`;
      for (const l of gl) {
        const hit = existing.lines.find((x) => norm(x.description) === norm(l.description));
        if (hit) hit.qtyReceived += l.qtyReceived;
        else existing.lines.push(l);
      }
      existing.receivedAt = date;
    } else {
      s.grns[poNo!] = { no: number, poNo: poNo!, receivedAt: date, postedBy: form.receivedBy.trim() || actor.name, lines: gl };
    }
    doc.recordRef = number;
    if (s.pos[poNo!]) {
      doc.status = 'linked';
      recheckInvoicesOn(s, poNo!, `Goods receipt ${number} posted`, now);
      pushToast(s, 'success', `${number} linked to ${poNo}`, 'Invoices on this PO were re-checked');
    } else {
      doc.status = 'waiting';
      doc.note = `Waiting for ${poNo}`;
      pushToast(s, 'info', `${number} saved`, `${poNo} is not in the system yet; it will link when uploaded`);
    }
    addFeed(s, 'process', `${actor.name.split(' ')[0]} added goods receipt ${number} for ${poNo}`, undefined, actor.name, now);
    return { ok: true };
  }

  // Invoice
  const id = `INV-${s.counters.invoice++}`;
  const v = s.vendors[vendorId];
  const rate = Number.isFinite(form.taxRate) ? form.taxRate / 100 : 0;
  const lines = buildLines(id, form.lines.filter((l) => l.description.trim()).map((l) => [l.description.trim(), Number(l.qty), Number(l.unitPrice)]));
  const t = totals(lines, rate);
  const inv: Invoice = {
    id,
    vendorId,
    vendorRef: number,
    currency: form.currency,
    invoiceDate: date,
    receivedAt: now,
    dueDate: date + netDays(form.terms) * DAY,
    terms: form.terms,
    poNo: poNo ?? null,
    requester: form.requester || po?.requester || s.catalog.vendorMeta[vendorId]?.requester || '',
    lines,
    taxRate: rate,
    ...t,
    extractionConfidence: doc.extraction.ok ? doc.extraction.confidence : 100,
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
    milestones: { received: doc.uploadedAt },
  };
  s.invoices[id] = inv;
  doc.status = 'linked';
  doc.recordRef = id;
  logAudit(s, id, AGENT, 'Invoice received', `Uploaded as ${doc.id} (${doc.fileName}) by ${doc.uploadedBy}; confirmed by ${actor.name}`, now - 1);
  addFeed(s, 'receive', `Received ${id} from ${v.name} (${fmtMoney(t.total, inv.currency)})`, id, 'Agent', now);
  runAgent(s, inv, now);
  if (inv.status === 'Exception' || inv.status === 'On hold') notify(s, 'rules', `${id}: ${inv.exceptionType}`, inv.cls?.diagnosis ?? '', `/invoice/${id}`, now);
  pushToast(s, inv.status === 'Matched' ? 'success' : 'warning', `${id}: ${inv.status === 'Matched' ? 'matched' : inv.exceptionType}`, inv.cls?.diagnosis);
  return { ok: true, invoiceId: id };
}

export function mDiscardDocument(s: AppData, docId: string, reason: string, now: number) {
  const doc = s.documents.find((d) => d.id === docId);
  if (!doc || doc.status === 'discarded') return;
  doc.status = 'discarded';
  doc.note = reason || undefined;
  logAudit(s, doc.id, userActor(s.role), 'Document discarded', reason || 'No reason given', now);
}
