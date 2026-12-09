// Writes the demo dataset (built by the TypeScript agent rules) to JSON for the FastAPI backend, plus golden
// engine results the backend's Python port is tested against.
// Run from frontend/: npm run seed:export   (regenerate both files together)
import './_utc';
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { buildInitialState } from '../src/mock/buildSeed';
import { pickPersisted } from '../src/store/persist';
import { classify } from '../src/agent/engine';
import { contextFor, reclassifyAll } from '../src/store/ops';
import { answerQuestion } from '../src/agent/chat';
import { useStore } from '../src/store/store';
import { isOpen } from '../src/agent/engine';

const root = resolve(process.cwd(), '../backend');
const write = (rel: string, data: unknown) => {
  const out = resolve(root, rel);
  mkdirSync(dirname(out), { recursive: true });
  writeFileSync(out, JSON.stringify(data));
  return out;
};

const state = buildInitialState();
console.log('wrote', write('app/seed/workspace.seed.json', pickPersisted(state)), `(${Object.keys(state.invoices).length} invoices)`);

const now = Date.now();
const classifyGolden = Object.fromEntries(Object.values(state.invoices).map((i) => [i.id, classify(i, contextFor(state, i), state.settings)]));

const PATCHES: Record<string, Partial<typeof state.settings>> = {
  tol3: { priceTolPct: 3 },
  tol1: { priceTolPct: 1 },
  dupHigh: { dupSensitivity: 'High' },
  auto1000: { autoApproveUnder: 1000 },
  suggest: { autonomy: 'suggest' },
};
const scenarios: Record<string, unknown> = {};
for (const [name, patch] of Object.entries(PATCHES)) {
  const c = structuredClone(state);
  Object.assign(c.settings, patch);
  const auditBefore = c.audit.length;
  const res = reclassifyAll(c, 'Test', now);
  scenarios[name] = {
    patch,
    result: res,
    invoices: Object.fromEntries(
      Object.values(c.invoices).map((i) => [i.id, { status: i.status, exceptionType: i.exceptionType, escalated: i.escalated, approval: i.approval ?? null, heldBy: i.heldBy ?? null, draftTemplate: i.draft?.template ?? null }]),
    ),
    newAudit: c.audit.slice(auditBefore).map((a) => [a.invoiceId, a.actor, a.role, a.timestamp, a.action, a.reason]),
    feedHead: c.feed.slice(0, 5).map((f) => [f.kind, f.text]),
  };
}
const someRef = Object.values(state.invoices)[3].vendorRef;
const invs = Object.values(state.invoices);
const byBuyer = state.threads.find((t) => t.counterpartType === 'requester' && t.messages.some((m) => m.direction === 'in'))?.invoiceId ?? state.audit.find((x) => x.role === 'Requester')?.invoiceId;
const dynamic = [byBuyer, invs.find((i) => i.awaitingReply)?.id, invs.find((i) => i.status === 'Resolved')?.id, invs.find((i) => i.status === 'On hold')?.id, invs.find((i) => i.status === 'Rejected')?.id, invs.find((i) => i.approval === 'auto')?.id, invs.find((i) => i.escalated)?.id].filter(Boolean).flatMap((id) => [`status of ${id}`, `${id} buyer reply`]);
const QUESTIONS = [...dynamic, 'status of INV-2209', 'INV-2207 any buyer reply?', 'what about PO-7766', '2207', 'inv 2210 update', someRef, 'INV-9999', 'status of 123456', 'Which invoices are open?', 'which invoices are awaiting a reply', 'hello'];
const assistant = Object.fromEntries(QUESTIONS.map((q) => [q, answerQuestion(q, state, now)]));
// ---- Human decisions: run the real store actions with a fixed clock and record what changed ----
Date.now = () => now;
const find = (f: (i: (typeof invs)[number]) => boolean | undefined) => invs.find((i) => !!f(i))?.id;
const A = find((i) => i.status === 'Exception' && i.cls?.actionKind === 'send_email' && !i.escalated && !i.awaitingReply && !i.humanLocked && !!i.draft);
const D = find((i) => i.status === 'On hold' && i.cls?.actionKind === 'confirm_duplicate');
// The seed has no invoice waiting for one-click approval, so turn an auto-approved one back into it.
const R = find((i) => i.status === 'Matched' && i.approval === 'auto' && i.cls?.actionKind === 'approve_release');
const PREP = R ? { id: R, set: { approval: null, humanLocked: false, escalated: false }, unset: ['approvedAt', 'approvedBy', 'escalatedBy'], milestonesUnset: ['resolved'] } : null;
const E = find((i) => isOpen(i) && (i.escalated || i.cls?.requiresManager) && i.status === 'Exception' && !!i.draft);
type Step = { action: string; args: unknown[] };
const SC: { name: string; role: 'clerk' | 'manager'; blocked?: boolean; prep?: typeof PREP; steps: Step[] }[] = [];
const add = (name: string, role: 'clerk' | 'manager', steps: Step[], blocked = false, prep: typeof PREP = null) => SC.push({ name, role, steps, blocked, prep });
if (A) {
  add('approve_send', 'clerk', [{ action: 'approve', args: [A] }]);
  add('sendDraft', 'clerk', [{ action: 'sendDraft', args: [A] }]);
  add('escalate_note', 'clerk', [{ action: 'escalate', args: [A, 'Needs a manager look'] }]);
  add('escalate_plain', 'clerk', [{ action: 'escalate', args: [A, ''] }]);
  add('hold_release', 'manager', [{ action: 'hold', args: [A, 'Waiting for supplier call'] }, { action: 'releaseHold', args: [A] }]);
  add('hold_only', 'clerk', [{ action: 'hold', args: [A, 'Waiting for supplier call'] }]);
  add('reject_reco', 'clerk', [{ action: 'reject', args: [A, 'Not convinced'] }]);
  for (const alt of ['approve', 'reject', 'resolve']) add('override_' + alt, 'manager', [{ action: 'override', args: [A, alt, 'Because'] }]);
  add('override_clerk_approve', 'clerk', [{ action: 'override', args: [A, 'approve', 'Because'] }]);
  add('edit_then_reset_draft', 'clerk', [{ action: 'updateDraft', args: [A, { subject: 'Edited subject', body: 'Edited body' }] }, { action: 'updateDraft', args: [A, { cc: 'x@y.com' }] }, { action: 'regenerateDraft', args: [A] }]);
}
if (D) {
  add('approve_duplicate', 'clerk', [{ action: 'approve', args: [D] }]);
  add('not_duplicate', 'clerk', [{ action: 'notDuplicate', args: [D, 'Different order'] }]);
}
if (R) {
  add('approve_release', 'clerk', [{ action: 'approve', args: [R] }], false, PREP);
  add('approve_release_manager', 'manager', [{ action: 'approve', args: [R] }], false, PREP);
}
if (E) {
  add('approve_escalated_manager', 'manager', [{ action: 'approve', args: [E] }]);
  add('approve_escalated_clerk', 'clerk', [{ action: 'approve', args: [E] }], true);
  add('sendDraft_escalated_clerk', 'clerk', [{ action: 'sendDraft', args: [E] }], true);
}
const ids = [A, D, E].filter(Boolean) as string[];
add('bulk_manager', 'manager', [{ action: 'bulkApprove', args: [ids] }]);
add('bulk_clerk', 'clerk', [{ action: 'bulkApprove', args: [ids] }]);
add('settings_tolerance', 'manager', [{ action: 'updateSettings', args: [{ priceTolPct: 3 }, 'Price tolerance'] }]);
add('settings_dup_autonomy', 'manager', [{ action: 'updateSettings', args: [{ dupSensitivity: 'High', autonomy: 'suggest' }, 'Duplicate sensitivity'] }]);
add('settings_noop', 'manager', [{ action: 'updateSettings', args: [{ priceTolPct: state.settings.priceTolPct }, 'Price tolerance'] }]);
add('template_price', 'manager', [{ action: 'updateTemplate', args: ['price', { name: 'Price variance query', subject: 'New {{invoice_no}} subject', body: 'New body for {{vendor}}' }] }]);

const stripIds = (x: unknown): unknown => (Array.isArray(x) ? x.map(stripIds) : x && typeof x === 'object' ? Object.fromEntries(Object.entries(x as object).filter(([k]) => k !== 'id').map(([k, v]) => [k, stripIds(v)])) : x);
const js = (x: unknown) => JSON.stringify(x);
const actionGolden = SC.map((sc) => {
  const base = structuredClone(pickPersisted(state));
  if (sc.prep) {
    const inv = base.invoices[sc.prep.id] as unknown as Record<string, unknown> & { milestones: Record<string, unknown> };
    Object.assign(inv, sc.prep.set);
    for (const k of sc.prep.unset) delete inv[k];
    for (const k of sc.prep.milestonesUnset) delete inv.milestones[k];
  }
  useStore.getState().hydrate(structuredClone(base), 1);
  useStore.setState({ role: sc.role, toasts: [] });
  const st = useStore.getState() as unknown as Record<string, (...a: unknown[]) => unknown>;
  for (const step of sc.steps) st[step.action](...step.args);
  const after = useStore.getState();
  const changed = Object.fromEntries(Object.values(after.invoices).filter((i) => js(i) !== js(base.invoices[i.id])).map((i) => [i.id, i]));
  const seen = (arr: { id: string }[]) => new Set(arr.map((x) => x.id));
  const bAudit = seen(base.audit), bFeed = seen(base.feed), bNote = seen(base.notifications), bTh = new Map(base.threads.map((t) => [t.id, js(t)]));
  return {
    name: sc.name, role: sc.role, blocked: !!sc.blocked, prep: sc.prep ?? null, steps: sc.steps,
    changedInvoices: changed,
    newAudit: stripIds(after.audit.filter((a) => !bAudit.has(a.id))),
    newFeed: stripIds(after.feed.filter((f) => !bFeed.has(f.id))),
    newNotifications: stripIds(after.notifications.filter((n) => !bNote.has(n.id))),
    changedThreads: stripIds(after.threads.filter((t) => bTh.get(t.id) !== js(t))),
    settings: after.settings, toasts: after.toasts.map((t) => [t.tone, t.title, t.message ?? null]),
  };
});
console.log('wrote', write('tests/golden/actions_golden.json', { now, scenarios: actionGolden }));

console.log('wrote', write('tests/golden/engine_golden.json', { now, classify: classifyGolden, scenarios, assistant }));
