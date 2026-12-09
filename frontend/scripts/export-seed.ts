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

// ---- Documents: confirm / discard through the real store (local mode), fixed clock ----
type DocScenario = { name: string; blocked?: boolean; docs: unknown[]; deletePos?: string[]; deleteGrns?: string[]; steps: { action: 'confirm' | 'discard'; id: string; form?: unknown; reason?: string }[] };
const X = invs.find((i) => i.status === 'Exception' && i.poNo && !i.humanLocked && !i.awaitingReply && state.grns[i.poNo!] && state.pos[i.poNo!])!;
const XP = state.pos[X.poNo!];
const GP = Object.values(state.grns).find((g) => state.pos[g.poNo] && g.poNo !== X.poNo)!;
const GPO = state.pos[GP.poNo];
const mkDoc = (id: string, type: string, extra: Record<string, unknown> = {}, ex: Record<string, unknown> = {}) => ({ id, type, status: 'needs_review', fileName: id + '.pdf', mime: 'application/pdf', size: 1000, sha256: 'x'.repeat(8) + id, uploadedBy: 'Priya Sharma', uploadedAt: now - 5000, extraction: { ok: true, confidence: 92, message: 'm', fields: {}, fieldConfidence: {}, ...ex }, ...extra });
const mkForm = (o: Record<string, unknown>) => ({ type: 'invoice', vendorId: '', newVendor: { name: '', currency: 'USD', email: '' }, number: '', poNo: '', date: '2026-03-05', receivedBy: '', currency: 'USD', terms: 'Net 30', taxRate: 0, requester: '', source: 'Manual upload', lines: [], edited: [], ...o });
const poLines = (po: typeof XP) => po.lines.map((l) => ({ description: l.description, qty: l.qty, unitPrice: l.unitPrice }));
const DS: DocScenario[] = [
  { name: 'po_confirmed_links_waiting_grn_and_rechecks', docs: [mkDoc('DOC-0001', 'po'), mkDoc('DOC-0002', 'grn', { status: 'waiting', poNo: X.poNo, note: 'Waiting for ' + X.poNo })], deletePos: [X.poNo!], deleteGrns: [X.poNo!],
    steps: [{ action: 'confirm', id: 'DOC-0001', form: mkForm({ type: 'po', vendorId: XP.vendorId, number: X.poNo, requester: XP.requester, lines: poLines(XP), edited: ['number'] }) }] },
  { name: 'grn_links_and_rechecks', docs: [mkDoc('DOC-0001', 'grn')], deleteGrns: [X.poNo!],
    steps: [{ action: 'confirm', id: 'DOC-0001', form: mkForm({ type: 'grn', number: 'GRN-9100', poNo: ' ' + X.poNo!.toLowerCase(), receivedBy: 'Dock team', lines: X.lines.map((l) => ({ description: l.description, qty: l.qty, unitPrice: 0 })) }) }] },
  { name: 'grn_waiting_for_po', docs: [mkDoc('DOC-0001', 'grn')], steps: [{ action: 'confirm', id: 'DOC-0001', form: mkForm({ type: 'grn', number: 'GRN-9101', poNo: 'PO-9999', lines: [{ description: 'Widgets', qty: 4, unitPrice: 0 }] }) }] },
  { name: 'grn_second_partial_receipt', docs: [mkDoc('DOC-0001', 'grn')], steps: [{ action: 'confirm', id: 'DOC-0001', form: mkForm({ type: 'grn', number: 'GRN-9102', poNo: GP.poNo, lines: [{ description: GP.lines[0].description.toUpperCase(), qty: 1, unitPrice: 0 }, { description: 'Extra thing', qty: 2, unitPrice: 0 }] }) }] },
  { name: 'invoice_matched', docs: [mkDoc('DOC-0001', 'invoice', {}, { fields: { total: 0 } })], steps: [{ action: 'confirm', id: 'DOC-0001', form: mkForm({ type: 'invoice', vendorId: GPO.vendorId, number: 'NEW-001', poNo: GPO.no, requester: GPO.requester, lines: GP.lines.map((gl) => ({ description: gl.description, qty: gl.qtyReceived, unitPrice: GPO.lines.find((p) => p.description === gl.description)?.unitPrice ?? 1 })) }) }] },
  { name: 'invoice_missing_po', docs: [mkDoc('DOC-0001', 'invoice')], steps: [{ action: 'confirm', id: 'DOC-0001', form: mkForm({ type: 'invoice', vendorId: XP.vendorId, number: 'NEW-002', requester: 'Sophie Martin', currency: 'EUR', taxRate: 19, lines: [{ description: 'Consulting day', qty: 3, unitPrice: 1200 }] }) }] },
  { name: 'invoice_new_vendor_low_ocr', docs: [mkDoc('DOC-0001', 'invoice', {}, { ok: true, confidence: 60 })], steps: [{ action: 'confirm', id: 'DOC-0001', form: mkForm({ type: 'invoice', vendorId: '__new__', newVendor: { name: 'Zed Supplies Ltd', currency: 'EUR', email: 'z@zed.com' }, number: 'ZED-7', currency: 'EUR', terms: '2/10 Net 30', taxRate: 7.5, requester: 'Marcus Lee', lines: [{ description: 'Item A', qty: 2, unitPrice: 10.555 }, { description: 'Item B', qty: 1, unitPrice: 99 }] }) }] },
  { name: 'invoice_same_number_is_duplicate', docs: [mkDoc('DOC-0001', 'invoice')], steps: [{ action: 'confirm', id: 'DOC-0001', form: mkForm({ type: 'invoice', vendorId: X.vendorId, number: X.vendorRef, poNo: X.poNo, requester: X.requester, lines: X.lines.map((l) => ({ description: l.description, qty: l.qty, unitPrice: l.unitPrice })) }) }] },
  { name: 'discard_with_reason', docs: [mkDoc('DOC-0001', 'invoice')], steps: [{ action: 'discard', id: 'DOC-0001', reason: 'Wrong file' }] },
  { name: 'discard_without_reason', docs: [mkDoc('DOC-0001', 'po')], steps: [{ action: 'discard', id: 'DOC-0001', reason: '' }] },
  { name: 'blocked_blank_line_among_several', blocked: true, docs: [mkDoc('DOC-0001', 'invoice')], steps: [{ action: 'confirm', id: 'DOC-0001', form: mkForm({ type: 'invoice', vendorId: XP.vendorId, number: 'B-1', lines: [{ description: 'x', qty: 1, unitPrice: 1 }, { description: '  ', qty: 1, unitPrice: 1 }] }) }] },
  { name: 'blocked_invoice_without_number', blocked: true, docs: [mkDoc('DOC-0001', 'invoice')], steps: [{ action: 'confirm', id: 'DOC-0001', form: mkForm({ type: 'invoice', vendorId: XP.vendorId, number: '', lines: [{ description: 'x', qty: 1, unitPrice: 1 }] }) }] },
  { name: 'blocked_po_already_exists', blocked: true, docs: [mkDoc('DOC-0001', 'po')], steps: [{ action: 'confirm', id: 'DOC-0001', form: mkForm({ type: 'po', vendorId: XP.vendorId, number: XP.no, requester: XP.requester, lines: poLines(XP) }) }] },
  { name: 'blocked_grn_without_po_number', blocked: true, docs: [mkDoc('DOC-0001', 'grn')], steps: [{ action: 'confirm', id: 'DOC-0001', form: mkForm({ type: 'grn', number: 'GRN-1', poNo: '', lines: [{ description: 'x', qty: 1, unitPrice: 0 }] }) }] },
];
const docGolden: unknown[] = [];
for (const sc of DS) {
  const base = structuredClone(pickPersisted(state));
  for (const p of sc.deletePos ?? []) delete base.pos[p];
  for (const p of sc.deleteGrns ?? []) delete base.grns[p];
  base.documents = structuredClone(sc.docs) as typeof base.documents;
  useStore.getState().hydrate(structuredClone(base), 1);
  useStore.setState({ role: 'clerk', toasts: [] });
  const st = useStore.getState();
  const results: unknown[] = [];
  for (const step of sc.steps) results.push(step.action === 'confirm' ? await st.confirmDocument(step.id, step.form as never) : st.discardDocument(step.id, step.reason ?? ''));
  const after = useStore.getState();
  const diff = <T extends { id: string }>(a: T[], b: T[]) => a.filter((x) => js(x) !== js(b.find((y) => y.id === x.id)));
  const diffMap = (a: Record<string, unknown>, b: Record<string, unknown>) => Object.fromEntries(Object.entries(a).filter(([k, v]) => js(v) !== js(b[k])));
  const seen = (arr: { id: string }[]) => new Set(arr.map((x) => x.id));
  const bA = seen(base.audit), bF = seen(base.feed), bN = seen(base.notifications);
  docGolden.push({
    name: sc.name, blocked: !!sc.blocked, docs: sc.docs, deletePos: sc.deletePos ?? [], deleteGrns: sc.deleteGrns ?? [], steps: sc.steps, results,
    changedDocs: diff(after.documents, base.documents), changedInvoices: diffMap(after.invoices, base.invoices), changedPos: diffMap(after.pos, base.pos), changedGrns: diffMap(after.grns, base.grns),
    changedVendors: diffMap(after.vendors, base.vendors), changedVendorMeta: diffMap(after.catalog.vendorMeta, base.catalog.vendorMeta), counters: after.counters,
    newAudit: stripIds(after.audit.filter((a) => !bA.has(a.id))), newFeed: stripIds(after.feed.filter((f) => !bF.has(f.id))), newNotifications: stripIds(after.notifications.filter((n) => !bN.has(n.id))),
    toasts: after.toasts.map((t) => [t.tone, t.title, t.message ?? null]),
  });
}
console.log('wrote', write('tests/golden/documents_golden.json', { now, scenarios: docGolden }));

// ---- Replies and follow-ups: real store actions (animations sped up), fixed clock ----
type RStep = { action: 'as'; role: 'clerk' | 'manager' | 'requester' } | { action: 'approve' | 'simulateReply' | 'followUp'; invoice: string } | { action: 'requesterReply'; invoice: string; note: string };
const elig = (type: string, notId?: string) => invs.find((i) => i.status === 'Exception' && i.exceptionType === type && !!i.draft && !i.awaitingReply && !i.humanLocked && !i.escalated && !i.cls?.requiresManager && i.cls?.actionKind === 'send_email' && i.id !== notId)?.id;
const P1 = elig('Price variance')!;
const P2 = elig('Price variance', P1), Q1 = elig('Qty mismatch'), G1 = elig('Missing GRN'), O1 = elig('Missing PO');
const WAITING = state.threads.find((t) => t.status === 'Awaiting reply')!;
const sendThen = (inv: string, ...rest: RStep[]): RStep[] => [{ action: 'as', role: 'clerk' }, { action: 'approve', invoice: inv }, ...rest];
const RS: { name: string; prep?: { threadId: string; lastOutboundAt: number }; steps: RStep[] }[] = [];
const addR = (name: string, steps: RStep[] | null, prep?: { threadId: string; lastOutboundAt: number }) => { if (steps) RS.push({ name, steps, prep }); };
addR('supplier_credit_note_price_inv2207_or_first', P1 ? sendThen(P1, { action: 'simulateReply', invoice: P1 }) : null);
addR('supplier_credit_note_price_second', P2 ? sendThen(P2, { action: 'simulateReply', invoice: P2 }) : null);
addR('supplier_partial_credit_qty', Q1 ? sendThen(Q1, { action: 'simulateReply', invoice: Q1 }) : null);
addR('requester_confirms_delivery_simulated', G1 ? sendThen(G1, { action: 'simulateReply', invoice: G1 }) : null);
addR('requester_missing_po_simulated', O1 ? sendThen(O1, { action: 'simulateReply', invoice: O1 }) : null);
addR('requester_confirms_delivery_typed_note', G1 ? sendThen(G1, { action: 'as', role: 'requester' }, { action: 'requesterReply', invoice: G1, note: '  Yes it all arrived, thanks!  ' }) : null);
addR('requester_missing_po_typed_note', O1 ? sendThen(O1, { action: 'as', role: 'requester' }, { action: 'requesterReply', invoice: O1, note: 'PO is raised, service signed off.' }) : null);
addR('follow_up_hours', [{ action: 'as', role: 'clerk' }, { action: 'followUp', invoice: WAITING.invoiceId }], { threadId: WAITING.id, lastOutboundAt: now - 30 * 3600_000 });
addR('follow_up_days', [{ action: 'as', role: 'manager' }, { action: 'followUp', invoice: WAITING.invoiceId }], { threadId: WAITING.id, lastOutboundAt: now - 3 * 86_400_000 });
const replyGolden: unknown[] = [];
for (const sc of RS) {
  const base = structuredClone(pickPersisted(state));
  if (sc.prep) base.threads.find((t) => t.id === sc.prep!.threadId)!.lastOutboundAt = sc.prep.lastOutboundAt;
  useStore.getState().hydrate(structuredClone(base), 1);
  useStore.setState({ role: 'clerk', toasts: [], speed: 1000 as never });
  const threadFor = (inv: string) => useStore.getState().threads.find((t) => t.invoiceId === inv && t.status !== 'Closed')!;
  for (const step of sc.steps) {
    const st = useStore.getState();
    if (step.action === 'as') useStore.setState({ role: step.role });
    else if (step.action === 'approve') st.approve(step.invoice);
    else if (step.action === 'simulateReply') await st.simulateReply(threadFor(step.invoice).id);
    else if (step.action === 'requesterReply') await st.requesterReply(threadFor(step.invoice).id, step.note);
    else st.sendFollowUp(threadFor(step.invoice).id);
  }
  const after = useStore.getState();
  const diffMap = (a: Record<string, unknown>, b: Record<string, unknown>) => Object.fromEntries(Object.entries(a).filter(([k, v]) => js(v) !== js(b[k])));
  const seen = (arr: { id: string }[]) => new Set(arr.map((x) => x.id));
  const bA = seen(base.audit), bF = seen(base.feed), bN = seen(base.notifications), bT = new Map(base.threads.map((t) => [t.id, js(t)]));
  replyGolden.push({
    name: sc.name, prep: sc.prep ?? null, steps: sc.steps,
    changedInvoices: diffMap(after.invoices, base.invoices), changedPos: diffMap(after.pos, base.pos), changedGrns: diffMap(after.grns, base.grns), counters: after.counters,
    changedThreads: stripIds(after.threads.filter((t) => bT.get(t.id) !== js(t))),
    newAudit: stripIds(after.audit.filter((a) => !bA.has(a.id))), newFeed: stripIds(after.feed.filter((f) => !bF.has(f.id))), newNotifications: stripIds(after.notifications.filter((n) => !bN.has(n.id))),
    toasts: after.toasts.map((t) => [t.tone, t.title, t.message ?? null]),
  });
}
console.log('wrote', write('tests/golden/replies_golden.json', { now, scenarios: replyGolden }));

// ---- Demo flow: "process new invoice" through the real store (animations sped up), fixed clock ----
const demoGolden: unknown[] = [];
for (const [name, runs] of [['demo_first_template', 1], ['demo_every_template', state.catalog.newInvoiceTemplates.length]] as const) {
  const base = structuredClone(pickPersisted(state));
  useStore.getState().hydrate(structuredClone(base), 1);
  useStore.setState({ role: 'clerk', toasts: [], speed: 1000 as never });
  const outcomes: unknown[] = [];
  for (let i = 0; i < runs; i++) {
    await useStore.getState().processNewInvoice();
    const p = useStore.getState().processing;
    outcomes.push({ result: p?.result, tone: p?.tone });
  }
  const after = useStore.getState();
  const diffMap = (a: Record<string, unknown>, b: Record<string, unknown>) => Object.fromEntries(Object.entries(a).filter(([k, v]) => js(v) !== js(b[k])));
  const seen = (arr: { id: string }[]) => new Set(arr.map((x) => x.id));
  const bA = seen(base.audit), bF = seen(base.feed), bN = seen(base.notifications);
  demoGolden.push({
    name, runs, outcomes, changedInvoices: diffMap(after.invoices, base.invoices), changedPos: diffMap(after.pos, base.pos), changedGrns: diffMap(after.grns, base.grns), counters: after.counters,
    newAudit: stripIds(after.audit.filter((a) => !bA.has(a.id))), newFeed: stripIds(after.feed.filter((f) => !bF.has(f.id))), newNotifications: stripIds(after.notifications.filter((n) => !bN.has(n.id))),
    toasts: after.toasts.map((t) => [t.tone, t.title, t.message ?? null]),
  });
}
console.log('wrote', write('tests/golden/demo_golden.json', { now, scenarios: demoGolden }));

// ---- Dashboard / queue / report numbers from the selectors, for the seed and for a busy state ----
const sel = await import('../src/store/selectors');
const metricsOf = (st: Parameters<typeof sel.computeKpis>[0]) => ({
  kpis: sel.computeKpis(st, now),
  queue: Object.fromEntries((['clerk', 'manager'] as const).map((r) => [r, sel.queueItems(st, r, now).map((q) => ({ rank: q.rank, id: q.inv.id, priority: q.priority, action: q.action }))])),
  attention: Object.fromEntries((['clerk', 'manager'] as const).map((r) => [r, sel.needsAttention(st, r, now)])),
  byType: sel.exceptionsByType(st), perDay: sel.resolvedPerDay(st, now), acceptance: sel.acceptance(st), weekly: sel.weeklyReports(st, now), unread: sel.unreadThreads(st),
});
const seq = { A, D, E };
{
  useStore.getState().hydrate(structuredClone(pickPersisted(state)), 1);
  useStore.setState({ role: 'clerk', toasts: [], speed: 1000 as never });
  const st0 = useStore.getState();
  if (A) st0.approve(A);
  if (D) st0.approve(D);
  if (A) await st0.simulateReply(useStore.getState().threads.find((t) => t.invoiceId === A && t.status !== 'Closed')!.id);
  useStore.setState({ role: 'manager' });
  if (E) useStore.getState().approve(E);
}
console.log('wrote', write('tests/golden/metrics_golden.json', { now, sequence: seq, seed: metricsOf(state), busy: metricsOf(useStore.getState()) }));

console.log('wrote', write('tests/golden/engine_golden.json', { now, classify: classifyGolden, scenarios, assistant }));
