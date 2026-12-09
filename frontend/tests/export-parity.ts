/**
 * Exports the TypeScript rule engine's inputs and outputs as a fixture for the Python port.
 *   npm run parity:export   (writes backend/tests/fixtures/engine_parity.json)
 *
 * The Python engine (backend/app/engine) must reproduce every output exactly: classifications under several
 * settings variants, hand-made edge cases, role policy and queue maths on the seed, and number formatting.
 * Re-run this whenever frontend/src/agent/engine.ts, format.ts or the seed changes, then run the backend tests.
 */
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildInitialState } from './support/buildSeed';
import { defaultSettings } from '../src/data/templates';
import {
  ageHours,
  classify,
  creditUSD,
  discountCapturedUSD,
  isClosed,
  isOpen,
  primaryAction,
  priority,
  slaLevel,
  statusLabel,
} from '../src/agent/engine';
import { fmtMoney, fmtNum, fmtPct, fmtUnit, round2 } from '../src/agent/format';
import type { Currency, GRN, Invoice, PO, Role, Settings } from '../src/types';

const NOW = Date.UTC(2026, 11, 8, 9, 0, 0); // fixed clock so ages and priorities are stable
const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const OUT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'backend', 'tests', 'fixtures', 'engine_parity.json');

const s = buildInitialState(NOW);
const invoices = Object.values(s.invoices);

/* ---- settings variants ------------------------------------------------ */
const base = defaultSettings();
const variant = (name: string, patch: Partial<Settings>): { name: string; settings: Settings } => ({ name, settings: { ...base, ...patch } });
const customTemplates = JSON.parse(JSON.stringify(base.templates)) as Settings['templates'];
customTemplates.price.subject = 'Custom {{vendor}} / {{ invoice_no }} / {{unknown_field}}';
customTemplates.grn.body = 'Hi {{requester_first}}, please confirm {{po_no}} ({{amount}}).';
const VARIANTS = [
  variant('default', {}),
  variant('price_tol_3pct', { priceTolPct: 3 }),
  variant('price_tol_1pct', { priceTolPct: 1 }),
  variant('price_tol_half_pct_no_amount', { priceTolPct: 0.5, priceTolAmt: 0 }),
  variant('price_tol_amount_250', { priceTolAmt: 250 }),
  variant('qty_tol_10pct', { qtyTolPct: 10 }),
  variant('dup_high', { dupSensitivity: 'High' }),
  variant('dup_low', { dupSensitivity: 'Low' }),
  variant('auto_approve_1000', { autoApproveUnder: 1000 }),
  variant('auto_approve_0', { autoApproveUnder: 0 }),
  variant('manager_2000', { managerThreshold: 2000 }),
  variant('suggest_custom_templates', { autonomy: 'suggest', templates: customTemplates }),
];

const ctxFor = (inv: Invoice, all: Invoice[], pos: Record<string, PO>, grns: Record<string, GRN>) => {
  const po = inv.poNo ? pos[inv.poNo] ?? null : null;
  const grn = po ? grns[po.no] ?? null : null;
  return { po, grn, vendor: s.vendors[inv.vendorId], allInvoices: all };
};

const classifications = VARIANTS.map((v) => ({
  variant: v.name,
  results: invoices.map((inv) => ({ invoiceId: inv.id, cls: classify(inv, ctxFor(inv, invoices, s.pos, s.grns), v.settings) })),
}));

/* ---- hand-made edge cases (branches the seed may not reach) ----------- */
const template = s.invoices['INV-2207'];
const mkInvoice = (id: string, vendorId: string, currency: Currency, lines: [string, number, number][], patch: Partial<Invoice> = {}): Invoice => {
  const ls = lines.map(([description, qty, unitPrice], i) => ({ id: `${id}-L${i + 1}`, description, qty, unitPrice }));
  const subtotal = round2(ls.reduce((a, l) => a + l.qty * l.unitPrice, 0));
  return {
    ...template,
    id,
    vendorId,
    vendorRef: `X-${id}`,
    currency,
    poNo: `PO-${id}`,
    lines: ls,
    taxRate: 0,
    subtotal,
    tax: 0,
    total: subtotal,
    receivedAt: NOW - 5 * HOUR,
    invoiceDate: NOW - 2 * DAY,
    extractionConfidence: 96,
    status: 'Processing',
    approval: null,
    cls: null,
    draft: null,
    notDuplicate: false,
    ...patch,
  };
};
const mkPO = (no: string, vendorId: string, lines: [string, number, number][], requester = 'Marcus Lee'): PO => ({
  no,
  vendorId,
  requester,
  createdAt: NOW - 20 * DAY,
  lines: lines.map(([description, qty, unitPrice]) => ({ description, qty, unitPrice })),
});
const mkGRN = (poNo: string, lines: [string, number][]): GRN => ({
  no: `GRN-${poNo}`,
  poNo,
  receivedAt: NOW - 3 * DAY,
  postedBy: 'Warehouse',
  lines: lines.map(([description, qtyReceived]) => ({ description, qtyReceived })),
});

interface Case { name: string; settings: Settings; invoice: Invoice; po: PO | null; grn: GRN | null; extraInvoices?: Invoice[] }
const cases: Case[] = [];
const add = (name: string, invoice: Invoice, po: PO | null, grn: GRN | null, settings: Settings = base, extraInvoices: Invoice[] = []) =>
  cases.push({ name, settings, invoice, po, grn, extraInvoices });

{
  const po = mkPO('PO-E1', 'vertex', [['Widget A', 10, 100], ['Widget B', 5, 40]]);
  add('two_lines_price_over', mkInvoice('E1', 'vertex', 'USD', [['Widget A', 10, 110], ['Widget B', 5, 46]]), po, mkGRN('PO-E1', [['Widget A', 10], ['Widget B', 5]]));
}
{
  const po = mkPO('PO-E2', 'vertex', [['Cable', 100, 50]]);
  add('borderline_price_2_5pct', mkInvoice('E2', 'vertex', 'USD', [['Cable', 100, 51.25]]), po, mkGRN('PO-E2', [['Cable', 100]]));
}
{
  const po = mkPO('PO-E3', 'vertex', [['Pump', 20, 300]]);
  add('qty_and_price', mkInvoice('E3', 'vertex', 'USD', [['Pump', 20, 330]]), po, mkGRN('PO-E3', [['Pump', 15]]));
}
{
  const po = mkPO('PO-E4', 'vertex', [['Valve', 10, 30], ['Seal', 10, 5]]);
  add('qty_short_two_lines', mkInvoice('E4', 'vertex', 'USD', [['Valve', 10, 30], ['Seal', 10, 5]]), po, mkGRN('PO-E4', [['Valve', 8], ['Seal', 9]]));
}
{
  const po = mkPO('PO-E5', 'vertex', [['Filter', 4, 100]]);
  add('variance_under_auto_approve', mkInvoice('E5', 'vertex', 'USD', [['Filter', 4, 110]]), po, mkGRN('PO-E5', [['Filter', 4]]));
}
{
  const po = mkPO('PO-E6', 'vertex', [['Motor', 10, 500]]);
  add('exactly_manager_threshold', mkInvoice('E6', 'vertex', 'USD', [['Motor', 10, 500]]), po, mkGRN('PO-E6', [['Motor', 10]]));
}
{
  const po = mkPO('PO-E7', 'vertex', [['Motor', 10, 500.01]]);
  add('just_over_manager_threshold', mkInvoice('E7', 'vertex', 'USD', [['Motor', 10, 500.01]]), po, mkGRN('PO-E7', [['Motor', 10]]));
}
{
  const po = mkPO('PO-E8', 'vertex', [['Bracket', 50, 12]]);
  add('low_ocr', mkInvoice('E8', 'vertex', 'USD', [['Bracket', 50, 12]], { extractionConfidence: 52 }), po, mkGRN('PO-E8', [['Bracket', 50]]));
}
{
  const po = mkPO('PO-E9', 'vertex', [['Panel', 10, 99.5]]);
  const earlier = mkInvoice('E9A', 'vertex', 'USD', [['Panel', 10, 99.5]], { status: 'Matched', receivedAt: NOW - 10 * DAY, invoiceDate: NOW - 9 * DAY });
  const later = mkInvoice('E9B', 'vertex', 'USD', [['Panel', 10, 100]], { invoiceDate: NOW - 4 * DAY });
  add('fuzzy_duplicate_high', later, po, mkGRN('PO-E9', [['Panel', 10]]), { ...base, dupSensitivity: 'High' }, [earlier]);
  add('fuzzy_duplicate_medium_ignored', later, po, mkGRN('PO-E9', [['Panel', 10]]), base, [earlier]);
}
{
  const po = mkPO('PO-E10', 'acme', [['Bolt kit', 1000, 1.2345]]);
  add('eur_fractional_cents', mkInvoice('E10', 'acme', 'EUR', [['Bolt kit', 1000, 1.3001]]), po, mkGRN('PO-E10', [['Bolt kit', 1000]]));
}
{
  const po = mkPO('PO-E11', 'atlas', [['Breaker', 30, 40]]);
  add('gbp_qty_over_po', mkInvoice('E11', 'atlas', 'GBP', [['Breaker', 33, 40]]), po, mkGRN('PO-E11', [['Breaker', 33]]), { ...base, qtyTolPct: 5 });
}
{
  const po = mkPO('PO-E12', 'vertex', [['Known item', 5, 20]]);
  add('line_not_on_po', mkInvoice('E12', 'vertex', 'USD', [['Unknown item', 5, 20]]), po, mkGRN('PO-E12', [['Known item', 5]]));
}
{
  add('no_po_unknown_requester', mkInvoice('E13', 'vertex', 'USD', [['Service', 1, 900]], { poNo: null, requester: 'Someone Else' }), null, null);
}
{
  const po = mkPO('PO-E14', 'vertex', [['Gasket', 5, 3]]);
  add('grn_zero_received', mkInvoice('E14', 'vertex', 'USD', [['Gasket', 5, 3]]), po, mkGRN('PO-E14', [['Gasket', 0]]));
}
{
  const po = mkPO('PO-E15', 'vertex', [['Tape', 100, 2]]);
  const dupInv = mkInvoice('E15B', 'vertex', 'USD', [['Tape', 100, 2]], { vendorRef: 'SAME-REF', notDuplicate: true });
  const earlier = mkInvoice('E15A', 'vertex', 'USD', [['Tape', 100, 2]], { vendorRef: 'SAME-REF', status: 'Matched', receivedAt: NOW - 3 * DAY });
  add('not_duplicate_flag_skips_check', dupInv, po, mkGRN('PO-E15', [['Tape', 100]]), base, [earlier]);
}

const caseResults = cases.map((c) => {
  const all = [...invoices, ...(c.extraInvoices ?? []), c.invoice];
  return {
    name: c.name,
    settings: c.settings,
    invoice: c.invoice,
    po: c.po,
    grn: c.grn,
    extraInvoices: c.extraInvoices ?? [],
    cls: classify(c.invoice, { po: c.po, grn: c.grn, vendor: s.vendors[c.invoice.vendorId], allInvoices: all }, c.settings),
  };
});

/* ---- role policy and queue maths on the seed --------------------------- */
const ROLES: Role[] = ['clerk', 'manager', 'requester'];
const policy = invoices.map((inv) => ({
  invoiceId: inv.id,
  statusLabel: statusLabel(inv),
  isOpen: isOpen(inv),
  isClosed: isClosed(inv),
  primaryAction: Object.fromEntries(ROLES.map((r) => [r, primaryAction(inv, r)])),
  ageHours: ageHours(inv, NOW),
  priority: priority(inv, NOW),
  slaLevel: slaLevel(inv, NOW),
  discountCapturedUSD: discountCapturedUSD(inv),
  creditUSD: creditUSD(inv),
}));

/* ---- number formatting ------------------------------------------------- */
const NUMS = [0, -0, 0.001, -0.001, 0.005, 0.015, 0.125, 0.25, 1.005, 1.234, 1.2345, 1.2355, 2.5, 2.675, -2.5, -0.4, 4.2, 4.2000001, 99.995, 1234.5, -1234.567, 1000000.125, 12672, 0.1 + 0.2];
const CURRENCIES: Currency[] = ['USD', 'EUR', 'GBP'];
const formatting = NUMS.map((n) => ({
  // JSON writes -0 as 0; the string keeps the sign (and full precision) for the Python side
  n: Object.is(n, -0) ? '-0' : String(n),
  money: Object.fromEntries(CURRENCIES.map((c) => [c, fmtMoney(n, c)])),
  moneyNoCents: fmtMoney(n, 'USD', { noCents: true }),
  unit: Object.fromEntries(CURRENCIES.map((c) => [c, fmtUnit(n, c)])),
  num0: fmtNum(n),
  num2: fmtNum(n, 2),
  pct1: fmtPct(n),
  pct2: fmtPct(n, 2),
  pctUnsigned: fmtPct(n, 1, false),
  round2: round2(n),
}));

const fixture = {
  generatedFrom: 'frontend/src/agent/engine.ts via frontend/tests/export-parity.ts',
  now: NOW,
  vendors: s.vendors,
  pos: s.pos,
  grns: s.grns,
  invoices,
  variants: VARIANTS,
  classifications,
  cases: caseResults,
  policy,
  formatting,
};

mkdirSync(dirname(OUT), { recursive: true });
writeFileSync(OUT, JSON.stringify(fixture));
console.log(
  `wrote ${OUT}\n  ${invoices.length} invoices x ${VARIANTS.length} variants = ${invoices.length * VARIANTS.length} classifications, ${caseResults.length} edge cases, ${policy.length} policy rows, ${formatting.length} number cases`,
);
