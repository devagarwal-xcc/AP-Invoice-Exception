/**
 * AP Exception Agent: rule engine.
 * Plain, deterministic rule functions. No LLM, no network.
 * The agent can only PROPOSE, HOLD or ESCALATE. It never pays.
 */
import type {
  ActionKind,
  Classification,
  ConfidenceLevel,
  DraftEmail,
  GRN,
  Invoice,
  MatchLine,
  PO,
  Role,
  Settings,
  TemplateKey,
  Vendor,
} from '../types';
import { PEOPLE } from '../data/people';
import { DAY, HOUR, fmtMoney, fmtNum, fmtPct, fmtUnit, fmtDate, round2, toUSD } from './format';

export const EPS = 1e-9;

export interface AgentContext {
  po: PO | null;
  grn: GRN | null;
  vendor: Vendor;
  allInvoices: Invoice[];
}

/* ------------------------------------------------------------------ */
/* 3-way match                                                         */
/* ------------------------------------------------------------------ */

export function threeWayMatch(invoice: Invoice, po: PO | null, grn: GRN | null, settings: Settings): MatchLine[] {
  return invoice.lines.map((l) => {
    const pl = po?.lines.find((x) => x.description === l.description) ?? null;
    const gl = grn?.lines.find((x) => x.description === l.description) ?? null;
    const pricePO = pl ? pl.unitPrice : null;
    const qtyPO = pl ? pl.qty : null;
    const qtyGRN = po && grn ? (gl ? gl.qtyReceived : 0) : null;

    let priceVariancePct: number | null = null;
    let priceVarianceAmt: number | null = null;
    let priceVarianceUSD = 0;
    let priceOk = true;
    if (pricePO !== null) {
      priceVariancePct = ((l.unitPrice - pricePO) / pricePO) * 100;
      priceVarianceAmt = round2((l.unitPrice - pricePO) * l.qty);
      priceVarianceUSD = toUSD(Math.abs(priceVarianceAmt), invoice.currency);
      // A line passes if it is within EITHER the % tolerance OR the fixed amount tolerance.
      priceOk = Math.abs(priceVariancePct) <= settings.priceTolPct + EPS || priceVarianceUSD <= settings.priceTolAmt + EPS;
    }

    let qtyVariance: number | null = null;
    let qtyOk = true;
    if (qtyGRN !== null) {
      qtyVariance = l.qty - qtyGRN;
      const pct = qtyGRN === 0 ? (qtyVariance === 0 ? 0 : 100) : (Math.abs(qtyVariance) / qtyGRN) * 100;
      qtyOk = qtyVariance === 0 || pct <= settings.qtyTolPct + EPS;
      if (qtyPO !== null && l.qty > qtyPO * (1 + settings.qtyTolPct / 100) + EPS) qtyOk = false;
    }

    let status: MatchLine['status'] = 'match';
    if (!po || !pl) status = 'no_po';
    else if (!grn) status = 'no_grn';
    else if (!priceOk && !qtyOk) status = 'price_qty';
    else if (!priceOk) status = 'price';
    else if (!qtyOk) status = 'qty';

    const withinTolerance = status === 'match' && priceVariancePct !== null && Math.abs(priceVariancePct) > EPS;

    return {
      lineId: l.id,
      description: l.description,
      qtyPO,
      qtyGRN,
      qtyInv: l.qty,
      pricePO,
      priceInv: l.unitPrice,
      priceVariancePct,
      priceVarianceAmt,
      priceVarianceUSD,
      qtyVariance,
      priceOk,
      qtyOk,
      withinTolerance,
      status,
    };
  });
}

/* ------------------------------------------------------------------ */
/* Duplicate detection                                                 */
/* ------------------------------------------------------------------ */

export interface DuplicateResult {
  isDuplicate: boolean;
  matchOf?: string;
  confidence: number;
  basis?: string;
}

export function detectDuplicate(invoice: Invoice, allInvoices: Invoice[], settings: Settings): DuplicateResult {
  const candidates = allInvoices.filter(
    (o) =>
      o.id !== invoice.id &&
      o.vendorId === invoice.vendorId &&
      o.receivedAt < invoice.receivedAt &&
      o.status !== 'Rejected' &&
      o.status !== 'Processing',
  );
  const sameRef = candidates.find((o) => o.vendorRef === invoice.vendorRef);
  const amountEq = (o: Invoice) => Math.abs(o.total - invoice.total) < 0.005;
  const daysApart = (o: Invoice) => Math.abs(o.invoiceDate - invoice.invoiceDate) / DAY;

  // Exact vendor reference is a duplicate at every sensitivity.
  if (sameRef) {
    return { isDuplicate: true, matchOf: sameRef.id, confidence: 95, basis: `same vendor and same supplier invoice number (${invoice.vendorRef})` };
  }
  if (settings.dupSensitivity === 'Medium' || settings.dupSensitivity === 'High') {
    const m = candidates.find((o) => amountEq(o) && daysApart(o) <= 3 + EPS);
    if (m) {
      const d = daysApart(m);
      return {
        isDuplicate: true,
        matchOf: m.id,
        confidence: 78,
        basis: `same vendor, same amount ${fmtMoney(invoice.total, invoice.currency)}, ${d < 0.5 ? 'same invoice date' : `invoice dates ${Math.round(d)} day(s) apart`}`,
      };
    }
  }
  if (settings.dupSensitivity === 'High') {
    const m = candidates.find((o) => Math.abs(o.total - invoice.total) / o.total <= 0.01 + EPS && daysApart(o) <= 7 + EPS);
    if (m) {
      const diffPct = ((invoice.total - m.total) / m.total) * 100;
      return {
        isDuplicate: true,
        matchOf: m.id,
        confidence: 52,
        basis: `fuzzy match: same vendor, amount within 1% (${fmtPct(diffPct, 2)}), invoice dates ${Math.round(daysApart(m))} days apart`,
      };
    }
  }
  return { isDuplicate: false, confidence: 0 };
}

/* ------------------------------------------------------------------ */
/* Templates                                                           */
/* ------------------------------------------------------------------ */

export function renderTemplate(text: string, fields: Record<string, string>) {
  return text.replace(/\{\{\s*([a-z_]+)\s*\}\}/g, (m, k: string) => (k in fields ? fields[k] : m));
}

export function mergeFields(invoice: Invoice, vendor: Vendor, lines: MatchLine[], extra: Record<string, string> = {}): Record<string, string> {
  const focus =
    lines.find((l) => l.status === 'price' || l.status === 'price_qty') ??
    lines.find((l) => l.status === 'qty') ??
    lines[0];
  const qtyFocus = lines.find((l) => !l.qtyOk) ?? focus;
  const requester = PEOPLE[invoice.requester];
  return {
    vendor: vendor.name,
    vendor_contact: vendor.contact,
    invoice_no: invoice.id,
    vendor_ref: invoice.vendorRef,
    po_no: invoice.poNo ?? '(no PO)',
    line_item: focus?.description ?? '',
    invoice_price: focus ? fmtUnit(focus.priceInv, invoice.currency) : '',
    po_price: focus && focus.pricePO !== null ? fmtUnit(focus.pricePO, invoice.currency) : 'n/a',
    variance_pct: focus && focus.priceVariancePct !== null ? fmtPct(focus.priceVariancePct) : 'n/a',
    variance_amount:
      focus && focus.priceVarianceAmt !== null
        ? fmtMoney(Math.abs(lines.filter((l) => !l.priceOk).reduce((s, l) => s + (l.priceVarianceAmt ?? 0), 0)) || Math.abs(focus.priceVarianceAmt), invoice.currency)
        : 'n/a',
    qty_invoiced: qtyFocus ? fmtNum(qtyFocus.qtyInv) : '',
    qty_received: qtyFocus && qtyFocus.qtyGRN !== null ? fmtNum(qtyFocus.qtyGRN) : 'n/a',
    qty_short: qtyFocus && qtyFocus.qtyVariance !== null ? fmtNum(Math.abs(qtyFocus.qtyVariance)) : 'n/a',
    amount: fmtMoney(invoice.total, invoice.currency),
    requester: invoice.requester,
    requester_first: (requester?.name ?? invoice.requester).split(' ')[0],
    duplicate_of: '',
    invoice_date: fmtDate(invoice.invoiceDate),
    ...extra,
  };
}

export function buildDraft(template: TemplateKey, invoice: Invoice, vendor: Vendor, lines: MatchLine[], settings: Settings, extra: Record<string, string> = {}): DraftEmail {
  const t = settings.templates[template];
  const fields = mergeFields(invoice, vendor, lines, extra);
  const toRequester = template === 'grn' || template === 'po';
  const person = PEOPLE[invoice.requester];
  return {
    template,
    recipientType: toRequester ? 'requester' : 'supplier',
    toName: toRequester ? invoice.requester : vendor.contact,
    to: toRequester ? person?.email ?? '' : vendor.email,
    cc: toRequester ? '' : person?.email ?? '',
    subject: renderTemplate(t.subject, fields),
    body: renderTemplate(t.body, fields),
    edited: false,
  };
}

/* ------------------------------------------------------------------ */
/* Classification                                                      */
/* ------------------------------------------------------------------ */

export const confidenceLevel = (c: number): ConfidenceLevel => (c >= 85 ? 'High' : c >= 60 ? 'Med' : 'Low');

export function toleranceNote(settings: Settings) {
  return `Price tolerance ±${settings.priceTolPct}% or ${fmtMoney(settings.priceTolAmt, 'USD', { noCents: true })} · Qty tolerance ${settings.qtyTolPct}%`;
}

export function classify(invoice: Invoice, ctx: AgentContext, settings: Settings): Classification {
  const { po, grn, vendor } = ctx;
  const cur = invoice.currency;
  const amountUSD = toUSD(invoice.total, cur);
  const tolText = `${settings.priceTolPct}% / ${fmtMoney(settings.priceTolAmt, 'USD', { noCents: true })} tolerance`;
  const steps: string[] = [];
  steps.push(
    `Read invoice ${invoice.vendorRef} from ${vendor.name} and extracted ${invoice.lines.length} line item${invoice.lines.length > 1 ? 's' : ''} (total ${fmtMoney(invoice.total, cur)}, OCR confidence ${invoice.extractionConfidence}%)`,
  );

  const base = {
    matchLines: [] as MatchLine[],
    toleranceNote: toleranceNote(settings),
    amountUSD,
    maxVariancePct: 0,
  };

  const finish = (c: Omit<Classification, 'confidenceLevel' | 'requiresManager' | 'isLowRisk' | 'amountUSD' | 'toleranceNote'> & { matchLines: MatchLine[] }): Classification => {
    let confidence = c.confidence;
    const reasoning = [...c.reasoningSteps];
    let recommendedAction = c.recommendedAction;
    let actionKind: ActionKind = c.actionKind;

    if (invoice.extractionConfidence < 70) {
      confidence = Math.min(confidence, 55);
      reasoning.splice(1, 0, `Low OCR confidence (${invoice.extractionConfidence}%): scanned document, some fields may be misread`);
    }
    const level = confidenceLevel(confidence);
    const isDuplicate = c.status === 'Duplicate';
    // Every non-duplicate outcome needs a human action (send a query, or approve), so value alone decides.
    const requiresManager = !isDuplicate && amountUSD > settings.managerThreshold + EPS;

    if (isDuplicate && level === 'Low') {
      recommendedAction = 'Review side by side, then confirm duplicate (fuzzy match, low confidence)';
      reasoning.push(`Fuzzy match only (confidence ${confidence}%): a human should compare both invoices before confirming`);
    } else if (requiresManager) {
      recommendedAction = 'Escalate to manager';
      actionKind = 'escalate';
      reasoning.push(
        `Invoice value ${fmtMoney(amountUSD, 'USD')} is above the ${fmtMoney(settings.managerThreshold, 'USD', { noCents: true })} manager threshold: escalate to AP Manager for approval`,
      );
    } else if (level === 'Low') {
      recommendedAction = 'Escalate to manager for review (low confidence)';
      actionKind = 'escalate';
      reasoning.push(`Confidence ${confidence}% is low: recommend a human manager reviews this before any action`);
    } else {
      reasoning.push(`Recommend: ${recommendedAction}`);
    }

    const isLowRisk = level === 'High' && amountUSD < settings.managerThreshold && !isDuplicate;
    return {
      ...c,
      confidence,
      confidenceLevel: level,
      reasoningSteps: reasoning,
      recommendedAction,
      actionKind,
      requiresManager,
      isLowRisk,
      amountUSD,
      toleranceNote: base.toleranceNote,
    };
  };

  // 1. Duplicate check
  if (!invoice.notDuplicate) {
    const dup = detectDuplicate(invoice, ctx.allInvoices, settings);
    if (dup.isDuplicate && dup.matchOf) {
      const orig = ctx.allInvoices.find((i) => i.id === dup.matchOf)!;
      steps.push(`Checked for duplicates (sensitivity: ${settings.dupSensitivity}): matched ${dup.matchOf} (${dup.basis})`);
      steps.push(`Placed invoice on hold so it cannot be released for payment twice`);
      const lines = po ? threeWayMatch(invoice, po, grn, settings) : [];
      return finish({
        ...base,
        status: 'Duplicate',
        exceptionType: 'Duplicate',
        diagnosis: `Likely duplicate of ${dup.matchOf}: ${dup.basis}`,
        confidence: dup.confidence,
        recommendedAction: 'Confirm duplicate and notify supplier',
        actionKind: 'confirm_duplicate',
        reasoningSteps: steps,
        draftEmail: buildDraft('duplicate', invoice, vendor, lines, settings, { duplicate_of: `${orig.vendorRef} / ${orig.id}` }),
        matchLines: lines,
        duplicateOf: dup.matchOf,
        duplicateBasis: dup.basis,
      });
    }
  }
  steps.push(`Checked for duplicates (sensitivity: ${settings.dupSensitivity}): none found`);

  // 2. Missing PO
  if (!po) {
    steps.push(`No purchase order referenced on the invoice or found for ${vendor.name} with a matching amount`);
    steps.push(`Requester on the invoice: ${invoice.requester}`);
    return finish({
      ...base,
      status: 'Exception',
      exceptionType: 'Missing PO',
      diagnosis: `No purchase order found for ${fmtMoney(invoice.total, cur)} invoice; requester ${invoice.requester}`,
      confidence: 72,
      recommendedAction: `Request PO from buyer (${invoice.requester})`,
      actionKind: 'send_email',
      reasoningSteps: steps,
      draftEmail: buildDraft('po', invoice, vendor, [], settings),
      matchLines: threeWayMatch(invoice, null, null, settings),
    });
  }
  steps.push(`Found ${po.no} (${po.lines.length} line${po.lines.length > 1 ? 's' : ''}, requester ${po.requester})`);

  // 3. Missing GRN
  if (!grn) {
    const lines = threeWayMatch(invoice, po, null, settings);
    steps.push(`No goods receipt (GRN) posted against ${po.no}: delivery not yet confirmed`);
    return finish({
      ...base,
      status: 'Exception',
      exceptionType: 'Missing GRN',
      diagnosis: `No goods receipt found for ${po.no}; delivery not yet confirmed by ${invoice.requester}`,
      confidence: 88,
      recommendedAction: `Ask requester (${invoice.requester}) to confirm delivery`,
      actionKind: 'send_email',
      reasoningSteps: steps,
      draftEmail: buildDraft('grn', invoice, vendor, lines, settings),
      matchLines: lines,
    });
  }

  const lines = threeWayMatch(invoice, po, grn, settings);
  const qtyIssues = lines.filter((l) => !l.qtyOk);
  const priceIssues = lines.filter((l) => !l.priceOk);
  const maxVar = lines.reduce((m, l) => Math.max(m, Math.abs(l.priceVariancePct ?? 0)), 0);
  base.maxVariancePct = maxVar;

  steps.push(
    qtyIssues.length === 0
      ? `Found ${grn.no}: received quantities match the invoice`
      : `Found ${grn.no}: ${qtyIssues.map((l) => `"${l.description}" billed ${fmtNum(l.qtyInv)}, received ${fmtNum(l.qtyGRN ?? 0)}`).join('; ')}`,
  );
  lines.forEach((l, i) => {
    if (l.pricePO !== null && Math.abs(l.priceVariancePct ?? 0) > EPS) {
      steps.push(
        `Unit price on line ${i + 1} ("${l.description}") is ${fmtPct(l.priceVariancePct!)} vs PO (${fmtMoney(l.priceVarianceAmt ?? 0, cur)} in total): ${l.priceOk ? `within ${tolText}` : `outside ${tolText}`}`,
      );
    }
  });

  if (qtyIssues.length || priceIssues.length) {
    // Small-value invoices: variance accepted under the auto-approve limit.
    if (amountUSD < settings.autoApproveUnder - EPS) {
      steps.push(
        `Invoice value ${fmtMoney(amountUSD, 'USD')} is under the ${fmtMoney(settings.autoApproveUnder, 'USD', { noCents: true })} auto-approve limit: variance accepted as low-risk`,
      );
      return finish({
        ...base,
        status: 'Matched',
        exceptionType: null,
        diagnosis: `Minor ${qtyIssues.length ? 'quantity' : 'price'} variance accepted: invoice is under the ${fmtMoney(settings.autoApproveUnder, 'USD', { noCents: true })} auto-approve limit`,
        confidence: 86,
        recommendedAction: 'Approve for payment release',
        actionKind: 'approve_release',
        reasoningSteps: steps,
        draftEmail: null,
        matchLines: lines,
      });
    }

    if (qtyIssues.length && priceIssues.length) {
      const q = qtyIssues[0];
      const p = priceIssues[0];
      return finish({
        ...base,
        status: 'Exception',
        exceptionType: 'Qty mismatch',
        diagnosis: `Multiple issues: "${q.description}" billed ${fmtNum(q.qtyInv)} vs ${fmtNum(q.qtyGRN ?? 0)} received, and unit price ${fmtPct(p.priceVariancePct ?? 0)} vs PO`,
        confidence: 66,
        recommendedAction: 'Query supplier on quantity and price (request partial credit)',
        actionKind: 'send_email',
        reasoningSteps: steps,
        draftEmail: buildDraft('qty', invoice, vendor, lines, settings),
        matchLines: lines,
      });
    }

    if (qtyIssues.length) {
      const q = qtyIssues[0];
      const short = Math.abs(q.qtyVariance ?? 0);
      return finish({
        ...base,
        status: 'Exception',
        exceptionType: 'Qty mismatch',
        diagnosis:
          qtyIssues.length === 1
            ? `Billed ${fmtNum(q.qtyInv)} × "${q.description}" but only ${fmtNum(q.qtyGRN ?? 0)} received (${grn.no}): ${fmtNum(short)} unit${short === 1 ? '' : 's'} short`
            : `${qtyIssues.length} lines billed above received quantity (${grn.no})`,
        confidence: qtyIssues.length === 1 ? 89 : 74,
        recommendedAction: `Query supplier: confirm back-order or request partial credit for ${fmtNum(short)} unit${short === 1 ? '' : 's'}`,
        actionKind: 'send_email',
        reasoningSteps: steps,
        draftEmail: buildDraft('qty', invoice, vendor, lines, settings),
        matchLines: lines,
      });
    }

    const p = priceIssues[0];
    const pct = p.priceVariancePct ?? 0;
    const borderline = Math.abs(pct) <= settings.priceTolPct * 1.5;
    const conf = priceIssues.length > 1 ? 76 : borderline ? 80 : 92;
    return finish({
      ...base,
      status: 'Exception',
      exceptionType: 'Price variance',
      diagnosis:
        priceIssues.length === 1
          ? `Unit price ${fmtUnit(p.priceInv, cur)} vs PO ${fmtUnit(p.pricePO ?? 0, cur)} (${fmtPct(pct)}) on "${p.description}", over ${settings.priceTolPct}% tolerance`
          : `${priceIssues.length} lines priced above PO (up to ${fmtPct(Math.max(...priceIssues.map((l) => l.priceVariancePct ?? 0)))}), over ${settings.priceTolPct}% tolerance`,
      confidence: conf,
      recommendedAction: 'Query supplier for credit note',
      actionKind: 'send_email',
      reasoningSteps: borderline && priceIssues.length === 1 ? [...steps, `Variance is borderline (within 1.5× tolerance): confidence reduced`] : steps,
      draftEmail: buildDraft('price', invoice, vendor, lines, settings),
      matchLines: lines,
    });
  }

  // 6. Matched
  const within = lines.filter((l) => l.withinTolerance);
  return finish({
    ...base,
    status: 'Matched',
    exceptionType: null,
    diagnosis: within.length
      ? `${fmtPct(within[0].priceVariancePct ?? 0)} price variance on "${within[0].description}", within ${settings.priceTolPct}% tolerance`
      : lines.length === 1
        ? 'The invoice line matches PO and GRN exactly'
        : `All ${lines.length} lines match PO and GRN exactly`,
    confidence: within.length ? 93 : 97,
    recommendedAction: 'Approve for payment release',
    actionKind: 'approve_release',
    reasoningSteps: steps,
    draftEmail: null,
    matchLines: lines,
  });
}

/* ------------------------------------------------------------------ */
/* Priority, SLA, discounts                                            */
/* ------------------------------------------------------------------ */

export const ageHours = (inv: Invoice, now: number) => Math.max(0.1, (now - inv.receivedAt) / HOUR);
export const amountUSD = (inv: Invoice) => toUSD(inv.total, inv.currency);
export const priority = (inv: Invoice, now: number) => amountUSD(inv) * ageHours(inv, now);

export type SlaLevel = 'normal' | 'amber' | 'red';
export function slaLevel(inv: Invoice, now: number): SlaLevel {
  const h = ageHours(inv, now);
  if (h > 120) return 'red';
  if (h > 48) return 'amber';
  return 'normal';
}

export function parseDiscount(terms: string): { pct: number; days: number } | null {
  const m = /^(\d+(?:\.\d+)?)\/(\d+)/.exec(terms);
  return m ? { pct: parseFloat(m[1]), days: parseInt(m[2], 10) } : null;
}

/** Early-payment discount captured (USD) if the invoice was approved inside the discount window. */
export function discountCapturedUSD(inv: Invoice): number {
  const d = parseDiscount(inv.terms);
  if (!d) return 0;
  const approvedAt = inv.approvedAt ?? (inv.status === 'Resolved' && inv.resolution !== 'Marked as resolved manually' ? inv.resolvedAt : undefined);
  if (!approvedAt) return 0;
  if (inv.status === 'Rejected') return 0;
  if (approvedAt - inv.invoiceDate > d.days * DAY) return 0;
  return toUSD(inv.total, inv.currency) * (d.pct / 100);
}

export function creditUSD(inv: Invoice): number {
  return inv.creditNote ? toUSD(inv.creditNote.amount, inv.currency) : 0;
}

/* ------------------------------------------------------------------ */
/* Queue + role policy                                                 */
/* ------------------------------------------------------------------ */

export const isClosed = (inv: Invoice) =>
  inv.status === 'Resolved' || inv.status === 'Rejected' || (inv.status === 'Matched' && inv.approval !== null);

export const isOpen = (inv: Invoice) => inv.status !== 'Processing' && !isClosed(inv);

export interface PrimaryAction {
  kind: ActionKind | 'manager_approve' | 'none' | 'manual';
  label: string;
  disabled: boolean;
  tooltip?: string;
}

export function primaryAction(inv: Invoice, role: Role): PrimaryAction {
  if (!inv.cls || inv.status === 'Processing') return { kind: 'none', label: 'Processing', disabled: true };
  if (isClosed(inv)) return { kind: 'none', label: 'Closed', disabled: true };
  if (inv.awaitingReply) return { kind: 'none', label: 'Awaiting reply', disabled: true, tooltip: 'Waiting for a reply. See Communications' };
  if (inv.manualReview) return { kind: 'manual', label: 'Manual review', disabled: false, tooltip: 'Agent recommendation rejected; resolve manually' };
  if (inv.status === 'On hold' && inv.heldBy !== 'Agent') return { kind: 'none', label: 'On hold', disabled: true, tooltip: inv.holdReason };
  if (inv.cls.actionKind === 'confirm_duplicate') return { kind: 'confirm_duplicate', label: 'Approve', disabled: false };
  if (inv.escalated || inv.cls.requiresManager) {
    return role === 'manager'
      ? { kind: 'manager_approve', label: 'Approve', disabled: false, tooltip: 'Approve for payment release as AP Manager' }
      : {
          kind: 'none',
          label: 'Requires manager approval',
          disabled: true,
          tooltip: inv.cls.requiresManager ? 'Over the manager threshold: only the AP Manager can approve. You can escalate.' : 'Escalated to the AP Manager',
        };
  }
  if (inv.cls.actionKind === 'escalate' && role === 'manager') return { kind: 'manager_approve', label: 'Approve', disabled: false };
  return { kind: inv.cls.actionKind, label: 'Approve', disabled: false };
}

export function statusLabel(inv: Invoice): string {
  switch (inv.status) {
    case 'Processing':
      return 'Processing';
    case 'Matched':
      if (inv.approval === 'auto') return 'Auto-approved';
      if (inv.approval === 'manager') return 'Approved by manager';
      if (inv.approval === 'clerk') return 'Approved for release';
      return inv.escalated ? 'Awaiting manager' : 'Ready for approval';
    case 'Exception':
      if (inv.manualReview) return 'Manual review';
      if (inv.awaitingReply) return 'Awaiting reply';
      if (inv.escalated) return 'Escalated';
      return 'Exception';
    case 'On hold':
      return inv.duplicateOf ? 'Likely duplicate' : inv.heldBy && inv.heldBy !== 'Agent' ? `Held by ${inv.heldBy.split(' ')[0]}` : 'Held by agent';
    case 'Resolved':
      return inv.resolution ?? 'Resolved';
    case 'Rejected':
      return inv.duplicateOf ? 'Rejected (duplicate)' : 'Rejected';
  }
}

export const TEMPLATE_FOR: Record<string, TemplateKey> = {
  'Price variance': 'price',
  'Qty mismatch': 'qty',
  'Missing GRN': 'grn',
  'Missing PO': 'po',
  Duplicate: 'duplicate',
};
