/**
 * Exports what the frontend store's actions do, step by step, as a fixture for the Python port
 * (backend/app/engine/actions.py and the command endpoints).
 *   npm run parity:export   (writes backend/tests/fixtures/actions_parity.json)
 *
 * Drives the real Zustand store (store.ts) on the seed with a fixed clock through demo flows F1–F5 and every
 * other action: holds, rejections, overrides, "not a duplicate", draft edits, follow-ups, replies, read marks,
 * bulk approval, rule and template changes, processing. After each step it records what changed.
 * Ids made by uid() contain random characters, so the backend test compares everything except those ids.
 */
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildInitialState } from './support/buildSeed';
import { pickPersisted } from '../src/store/persist';
import { useStore } from '../src/store/store';
import type { AppData } from '../src/store/state';
import type { Role } from '../src/types';

const OUT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'backend', 'tests', 'fixtures', 'actions_parity.json');
const MIN = 60_000;
const NOW = Date.UTC(2026, 11, 8, 9, 0, 0);

let clock = NOW;
Date.now = () => clock;

type Step = {
  name: string;
  role: Role;
  /** Minutes after the previous step. */
  after: number;
  action: string;
  invoiceId?: string;
  /** For thread actions: the invoice whose open thread (or last thread) is meant. */
  threadOf?: string;
  args?: Record<string, unknown>;
};

const NEW_PRICE_TEMPLATE = {
  name: 'Price variance query to supplier',
  subject: 'Price query: {{vendor_ref}} ({{invoice_no}}) / {{po_no}}',
  body: 'Hello {{vendor_contact}},\n\nOn {{po_no}} we see {{line_item}} at {{invoice_price}} instead of {{po_price}} ({{variance_pct}}). Please send a credit note for {{variance_amount}}.\n\nAccounts Payable',
};

const STEPS: Step[] = [
  { name: 'F1 process new invoice', role: 'clerk', after: 1, action: 'processNewInvoice' },
  { name: 'F2 edit draft', role: 'clerk', after: 3, action: 'updateDraft', invoiceId: 'INV-2207', args: { body: 'APPEND' } },
  { name: 'F2 send draft', role: 'clerk', after: 2, action: 'sendDraft', invoiceId: 'INV-2207' },
  { name: 'F2 supplier reply', role: 'clerk', after: 90, action: 'simulateReply', threadOf: 'INV-2207' },
  { name: 'F3 approve (request to Sophie)', role: 'clerk', after: 5, action: 'approve', invoiceId: 'INV-2209' },
  { name: 'F3 Sophie confirms delivery', role: 'requester', after: 40, action: 'requesterReply', threadOf: 'INV-2209', args: { note: 'Yes, all chairs, lamps and markers arrived.' } },
  { name: 'F4 confirm duplicate', role: 'clerk', after: 5, action: 'approve', invoiceId: 'INV-2210' },
  { name: 'F5 clerk escalates', role: 'clerk', after: 4, action: 'escalate', invoiceId: 'INV-2215', args: { note: 'Over threshold, please review' } },
  { name: 'F5 manager approves', role: 'manager', after: 30, action: 'approve', invoiceId: 'INV-2215' },
  { name: 'hold', role: 'clerk', after: 6, action: 'hold', invoiceId: 'INV-2219', args: { reason: 'Waiting for the contract price list' } },
  { name: 'release hold', role: 'clerk', after: 60, action: 'releaseHold', invoiceId: 'INV-2219' },
  { name: 'reject recommendation', role: 'clerk', after: 3, action: 'reject', invoiceId: 'INV-2219', args: { reason: 'Supplier price list was updated' } },
  { name: 'send edited email from manual review', role: 'clerk', after: 2, action: 'sendDraft', invoiceId: 'INV-2219' },
  { name: 'edit another draft', role: 'clerk', after: 2, action: 'updateDraft', invoiceId: 'INV-2212', args: { subject: 'URGENT: quantity query', cc: 'elena.rossi@northwind-mfg.com' } },
  { name: 'reset draft to agent version', role: 'clerk', after: 1, action: 'regenerateDraft', invoiceId: 'INV-2212' },
  { name: 'override: resolve a held invoice', role: 'clerk', after: 4, action: 'override', invoiceId: 'INV-2200', args: { alt: 'resolve', reason: 'Resolved by phone with the supplier' } },
  { name: 'mark thread read', role: 'clerk', after: 1, action: 'markThreadRead', threadOf: 'INV-2217' },
  { name: 'override: reject while awaiting reply', role: 'clerk', after: 4, action: 'override', invoiceId: 'INV-2217', args: { alt: 'reject', reason: 'Service was never ordered by us' } },
  { name: 'override: approve as manager', role: 'manager', after: 4, action: 'override', invoiceId: 'INV-2189', args: { alt: 'approve', reason: 'Agreed surcharge, approved by procurement' } },
  { name: 'manager approves a matched invoice', role: 'manager', after: 4, action: 'approve', invoiceId: 'INV-2220' },
  { name: 'follow-up on an old thread', role: 'clerk', after: 3, action: 'sendFollowUp', threadOf: 'INV-2194' },
  { name: 'supplier replies to the follow-up', role: 'clerk', after: 20, action: 'simulateReply', threadOf: 'INV-2194' },
  { name: 'request a PO from the requester', role: 'clerk', after: 5, action: 'approve', invoiceId: 'INV-2204' },
  { name: 'requester raises the PO (simulated)', role: 'clerk', after: 30, action: 'simulateReply', threadOf: 'INV-2204' },
  { name: 'requester confirms delivery (simulated)', role: 'clerk', after: 3, action: 'simulateReply', threadOf: 'INV-2216' },
  { name: 'mark one notification read', role: 'clerk', after: 1, action: 'markNotificationRead', args: { index: 1 } },
  { name: 'bulk approve', role: 'clerk', after: 3, action: 'bulkApprove', args: { ids: ['INV-2212', 'INV-2201', 'INV-2216', 'INV-9999', 'INV-2231'] } },
  { name: 'seed processing finishes (1)', role: 'clerk', after: 1, action: 'completeSeedProcessing', invoiceId: 'INV-2228' },
  { name: 'seed processing finishes (2)', role: 'clerk', after: 1, action: 'completeSeedProcessing', invoiceId: 'INV-2229' },
  { name: 'template change', role: 'manager', after: 5, action: 'updateTemplate', args: { key: 'price', tpl: NEW_PRICE_TEMPLATE } },
  { name: 'rule: price tolerance 3%', role: 'manager', after: 10, action: 'updateSettings', args: { patch: { priceTolPct: 3 }, label: 'Price tolerance 3%' } },
  { name: 'rule: duplicate sensitivity High', role: 'manager', after: 10, action: 'updateSettings', args: { patch: { dupSensitivity: 'High' }, label: 'Duplicate sensitivity High' } },
  { name: 'rule: unchanged value', role: 'manager', after: 1, action: 'updateSettings', args: { patch: { dupSensitivity: 'High' }, label: 'Duplicate sensitivity High' } },
  { name: 'not a duplicate', role: 'manager', after: 5, action: 'notDuplicate', invoiceId: 'INV-2223', args: { reason: 'Different delivery, same amount by chance' } },
  { name: 'rule: suggest only, threshold 2000', role: 'manager', after: 600, action: 'updateSettings', args: { patch: { autonomy: 'suggest', managerThreshold: 2000, followUpHours: 24 }, label: 'Autonomy and thresholds' } },
  { name: 'process another new invoice', role: 'clerk', after: 2, action: 'processNewInvoice' },
  { name: 'process a third new invoice', role: 'manager', after: 2, action: 'processNewInvoice' },
  { name: 'mark all notifications read', role: 'manager', after: 1, action: 'markAllNotificationsRead' },
];

const S = () => useStore.getState();
const clone = <T>(x: T): T => JSON.parse(JSON.stringify(x));
const threadOf = (s: AppData, invoiceId: string) => {
  const all = s.threads.filter((t) => t.invoiceId === invoiceId);
  return all.filter((t) => t.status !== 'Closed').pop() ?? all.pop();
};

async function run(step: Step) {
  const st = S();
  const a = step.args ?? {};
  const id = step.invoiceId!;
  const thread = step.threadOf ? threadOf(st, step.threadOf) : undefined;
  if (step.threadOf && !thread) throw new Error(`${step.name}: no thread for ${step.threadOf}`);
  switch (step.action) {
    case 'processNewInvoice':
      return st.processNewInvoice();
    case 'updateDraft': {
      const patch = { ...a } as Record<string, string>;
      if (patch.body === 'APPEND') patch.body = `${st.invoices[id].draft!.body}\n\nP.S. Please quote our PO number on the credit note.`;
      step.args = patch;
      return st.updateDraft(id, patch);
    }
    case 'sendDraft':
      return st.sendDraft(id);
    case 'approve':
      return st.approve(id);
    case 'escalate':
      return st.escalate(id, a.note as string);
    case 'hold':
      return st.hold(id, a.reason as string);
    case 'releaseHold':
      return st.releaseHold(id);
    case 'reject':
      return st.reject(id, a.reason as string);
    case 'override':
      return st.override(id, a.alt as 'approve' | 'reject' | 'resolve', a.reason as string);
    case 'notDuplicate':
      return st.notDuplicate(id, a.reason as string);
    case 'regenerateDraft':
      return st.regenerateDraft(id);
    case 'sendFollowUp':
      return st.sendFollowUp(thread!.id);
    case 'simulateReply':
      return st.simulateReply(thread!.id);
    case 'requesterReply':
      return st.requesterReply(thread!.id, a.note as string);
    case 'markThreadRead':
      return st.markThreadRead(thread!.id);
    case 'markNotificationRead':
      return st.markNotificationRead(st.notifications[a.index as number].id);
    case 'markAllNotificationsRead':
      return st.markAllNotificationsRead();
    case 'bulkApprove':
      return st.bulkApprove(a.ids as string[]);
    case 'completeSeedProcessing':
      return st.completeSeedProcessing(id);
    case 'updateSettings':
      return st.updateSettings(a.patch as never, a.label as string);
    case 'updateTemplate':
      return st.updateTemplate(a.key as never, a.tpl as never);
    default:
      throw new Error(`unknown action ${step.action}`);
  }
}

const changedEntries = <T>(before: Record<string, T>, after: Record<string, T>) =>
  Object.fromEntries(Object.entries(after).filter(([k, v]) => JSON.stringify(before[k]) !== JSON.stringify(v)));

async function main() {
  useStore.getState().hydrate(pickPersisted(buildInitialState(NOW)), 1, { newEpoch: true });
  S().setSpeed(4);
  const steps = [];
  for (const step of STEPS) {
    clock += step.after * MIN;
    if (S().role !== step.role) S().setRole(step.role);
    const before = clone(pickPersisted(S()));
    const toastIds = new Set(S().toasts.map((t) => t.id));
    await run(step);
    // Let the reply / processing animations finish (they read the same fixed clock).
    for (let k = 0; k < 100 && ((S().replyProcessing && S().replyProcessing!.phase !== 'done') || (S().processing && !S().processing!.done)); k++) await new Promise((r) => setTimeout(r, 50));
    const after = clone(pickPersisted(S()));
    const toast = S().toasts.filter((t) => !toastIds.has(t.id)).pop();
    const oldFeed = new Set(before.feed.map((f) => f.id));
    const oldNotes = new Set(before.notifications.map((n) => n.id));
    if (JSON.stringify(before) === JSON.stringify(after) && step.action !== 'updateSettings') throw new Error(`${step.name}: nothing changed`);
    steps.push({
      ...step,
      at: clock,
      notice: toast ? { tone: toast.tone, title: toast.title, message: toast.message } : null,
      invoices: changedEntries(before.invoices, after.invoices),
      pos: changedEntries(before.pos, after.pos),
      grns: changedEntries(before.grns, after.grns),
      newAudit: after.audit.slice(before.audit.length),
      newFeed: after.feed.filter((f) => !oldFeed.has(f.id)),
      newNotifications: after.notifications.filter((n) => !oldNotes.has(n.id)),
      notificationsRead: after.notifications.map((n) => n.read),
      threads: after.threads,
      settings: after.settings,
      counters: after.counters,
    });
    console.log(`  ${step.name}: ${toast ? `${toast.title}${toast.message ? ` · ${toast.message}` : ''}` : '(no notice)'}`);
  }
  mkdirSync(dirname(OUT), { recursive: true });
  writeFileSync(OUT, JSON.stringify({ generatedFrom: 'frontend/src/store/store.ts via frontend/tests/export-actions.ts', now: NOW, steps, final: pickPersisted(S()) }));
  console.log(`wrote ${OUT}\n  ${steps.length} steps`);
  process.exit(0);
}

void main();
