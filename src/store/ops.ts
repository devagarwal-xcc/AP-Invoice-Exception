/**
 * State mutation helpers. They take a plain (or immer draft) AppData object and mutate it.
 * Shared by the seed builder and the live store so seeded history and live actions are identical.
 */
import type { AppData } from './state';
import type { AuditRole, FeedKind, Invoice, Role, Vendor, AppNotification, Toast, AuditEntry } from '../types';
import { classify } from '../agent/engine';
import { HOUR, fmtMoney, fmtPct } from '../agent/format';
import { USERS } from '../data/people';

let seq = 0;
export const uid = (prefix: string) => `${prefix}-${(++seq).toString(36)}${Math.random().toString(36).slice(2, 6)}`;

export interface ActorRef {
  name: string;
  role: AuditRole;
}
export const AGENT: ActorRef = { name: 'Agent', role: 'Agent' };
export const userActor = (role: Role): ActorRef => ({ name: USERS[role].name, role: role === 'clerk' ? 'Clerk' : role === 'manager' ? 'Manager' : 'Requester' });
export const supplierActor = (v: Vendor): ActorRef => ({ name: `Supplier: ${v.name}`, role: 'Supplier' });
export const requesterActor = (name: string): ActorRef => ({ name, role: 'Requester' });

export function logAudit(
  s: AppData,
  invoiceId: string,
  actor: ActorRef,
  action: string,
  reason: string,
  ts: number = Date.now(),
  outcome?: AuditEntry['outcome'],
) {
  s.audit.push({ id: uid('au'), invoiceId, actor: actor.name, role: actor.role, timestamp: ts, action, reason, outcome });
}

export function addFeed(s: AppData, kind: FeedKind, text: string, invoiceId?: string, actor = 'Agent', ts: number = Date.now()) {
  s.feed.unshift({ id: uid('fd'), ts, kind, text, invoiceId, actor });
  if (s.feed.length > 80) s.feed.length = 80;
}

export function notify(s: AppData, kind: AppNotification['kind'], title: string, body: string, link: string, ts: number = Date.now()) {
  s.notifications.unshift({ id: uid('nt'), ts, kind, title, body, link, read: false });
}

export function pushToast(s: AppData, tone: Toast['tone'], title: string, message?: string) {
  s.toasts.push({ id: uid('ts'), tone, title, message });
  if (s.toasts.length > 4) s.toasts.splice(0, s.toasts.length - 4);
}

export function contextFor(s: AppData, inv: Invoice) {
  const po = inv.poNo ? s.pos[inv.poNo] ?? null : null;
  const grn = po ? s.grns[po.no] ?? null : null;
  return { po, grn, vendor: s.vendors[inv.vendorId], allInvoices: Object.values(s.invoices) };
}

export function isLocked(inv: Invoice, now: number) {
  if (inv.status === 'Processing' || inv.status === 'Resolved' || inv.status === 'Rejected') return true;
  if (inv.humanLocked) return true;
  if (inv.approval && inv.approval !== 'auto') return true;
  // Auto-approvals older than 24h are treated as released by finance.
  if (inv.approval === 'auto' && inv.approvedAt && now - inv.approvedAt > 24 * HOUR) return true;
  return false;
}

interface Snap {
  status: Invoice['status'];
  exceptionType: Invoice['exceptionType'];
  escalated: boolean;
  approval: Invoice['approval'];
}
const snap = (inv: Invoice): Snap => ({ status: inv.status, exceptionType: inv.exceptionType, escalated: inv.escalated, approval: inv.approval });

export type ChangeKind = 'resolved' | 'new_exception' | 'updated' | 'none';

/**
 * Run the agent on one invoice and apply its decision (propose / hold / escalate / auto-approve).
 * Never pays: the strongest action is "Approved for payment release".
 */
export function runAgent(s: AppData, inv: Invoice, ts: number, opts: { reason?: string; quiet?: boolean } = {}): ChangeKind {
  const before = snap(inv);
  const cls = classify(inv, contextFor(s, inv), s.settings);
  const vendor = s.vendors[inv.vendorId];
  inv.cls = cls;
  inv.milestones.extracted ??= ts;
  inv.milestones.matched ??= ts;

  if (cls.status === 'Duplicate') {
    inv.status = 'On hold';
    inv.exceptionType = 'Duplicate';
    inv.hadException = true;
    inv.holdReason = `Likely duplicate of ${cls.duplicateOf}`;
    inv.heldBy = 'Agent';
    inv.duplicateOf = cls.duplicateOf;
    inv.escalated = false;
    inv.escalatedBy = undefined;
    inv.approval = null;
    inv.approvedAt = undefined;
    delete inv.milestones.resolved;
    inv.milestones.exception ??= ts;
    if (!inv.draft?.edited || inv.draft.template !== 'duplicate') inv.draft = cls.draftEmail;
  } else if (cls.status === 'Exception') {
    inv.status = 'Exception';
    inv.exceptionType = cls.exceptionType;
    inv.hadException = true;
    inv.holdReason = undefined;
    inv.heldBy = undefined;
    inv.duplicateOf = undefined;
    inv.approval = null;
    inv.approvedAt = undefined;
    delete inv.milestones.resolved;
    inv.milestones.exception ??= ts;
    inv.escalated = cls.requiresManager;
    inv.escalatedBy = cls.requiresManager ? 'Agent' : undefined;
    if (!inv.draft?.edited || inv.draft.template !== cls.draftEmail?.template) inv.draft = cls.draftEmail;
  } else {
    inv.holdReason = undefined;
    inv.heldBy = undefined;
    inv.duplicateOf = undefined;
    inv.exceptionType = null;
    inv.draft = null;
    if (inv.status === 'Matched' && inv.approval) {
      // already approved: keep
    } else if (s.settings.autonomy === 'auto' && cls.isLowRisk) {
      inv.status = 'Matched';
      inv.approval = 'auto';
      inv.approvedAt = ts;
      inv.approvedBy = 'Agent';
      inv.escalated = false;
      inv.escalatedBy = undefined;
      inv.milestones.resolved = ts;
    } else {
      inv.status = 'Matched';
      inv.approval = null;
      inv.escalated = cls.requiresManager;
      inv.escalatedBy = cls.requiresManager ? 'Agent' : undefined;
    }
  }

  const after = snap(inv);
  const prefix = opts.reason ? 'Re-classified: ' : '';
  const reason = opts.reason ? `${opts.reason} · ${cls.diagnosis}` : cls.diagnosis;
  const usd = fmtMoney(cls.amountUSD, 'USD');
  const thr = fmtMoney(s.settings.managerThreshold, 'USD', { noCents: true });

  if (after.status === 'On hold') {
    if (before.status !== 'On hold') {
      logAudit(s, inv.id, AGENT, `${prefix}Placed on hold (likely duplicate)`, reason, ts);
      if (inv.draft) logAudit(s, inv.id, AGENT, 'Draft created', `${s.settings.templates.duplicate.name} → ${inv.draft.toName}`, ts + 1);
      if (!opts.quiet) addFeed(s, 'duplicate', `Held ${inv.id}: likely duplicate of ${cls.duplicateOf} (${vendor.name})`, inv.id, 'Agent', ts);
    }
  } else if (after.status === 'Exception') {
    if (before.status !== 'Exception' || before.exceptionType !== after.exceptionType) {
      logAudit(s, inv.id, AGENT, `${prefix}Exception raised: ${cls.exceptionType}`, reason, ts);
      if (inv.draft && !inv.draft.edited) {
        logAudit(s, inv.id, AGENT, 'Draft created', `${s.settings.templates[inv.draft.template].name} → ${inv.draft.toName}`, ts + 1);
      }
      if (!opts.quiet && !after.escalated) {
        const what =
          cls.exceptionType === 'Price variance'
            ? `price query to ${vendor.name}`
            : cls.exceptionType === 'Qty mismatch'
              ? `quantity query to ${vendor.name}`
              : cls.exceptionType === 'Missing GRN'
                ? `delivery confirmation request to ${inv.requester}`
                : `PO request to ${inv.requester}`;
        addFeed(s, 'draft', `Drafted ${what} for ${inv.id}`, inv.id, 'Agent', ts);
      }
    }
  } else if (after.status === 'Matched') {
    if (after.approval === 'auto' && before.approval !== 'auto') {
      logAudit(s, inv.id, AGENT, `${prefix}Auto-approved for payment release`, `${reason}; autonomy: Auto-act on low-risk (agent never pays: finance releases payment)`, ts);
      if (!opts.quiet) {
        const within = cls.matchLines.find((l) => l.withinTolerance);
        const detail = within
          ? `${fmtPct(within.priceVariancePct ?? 0)}, within ${s.settings.priceTolPct}% tolerance`
          : cls.diagnosis.startsWith('Minor')
            ? `variance accepted under ${fmtMoney(s.settings.autoApproveUnder, 'USD', { noCents: true })} limit`
            : 'exact 3-way match';
        addFeed(s, 'auto', `Auto-approved ${inv.id} (${detail})`, inv.id, 'Agent', ts);
      }
    } else if (after.approval === null && (before.status !== 'Matched' || before.approval !== null)) {
      logAudit(
        s,
        inv.id,
        AGENT,
        `${prefix}Matched: ready for approval`,
        `${reason}${s.settings.autonomy === 'suggest' ? '; Suggest only mode: waiting for a human click' : cls.isLowRisk ? '' : '; not low-risk, needs a human'}`,
        ts,
      );
      if (!opts.quiet && !after.escalated) addFeed(s, 'process', `${inv.id} matched: one-click approval ready`, inv.id, 'Agent', ts);
    }
  }

  if (after.escalated && !before.escalated) {
    logAudit(s, inv.id, AGENT, 'Escalated to manager', `Amount ${usd} is above the ${thr} manager threshold`, ts + 2);
    if (!opts.quiet) {
      addFeed(s, 'escalate', `Escalated ${inv.id} to manager (${fmtMoney(inv.total, inv.currency)})`, inv.id, 'Agent', ts + 2);
      notify(s, 'escalation', `${inv.id} escalated for approval`, `${vendor.name} · ${fmtMoney(inv.total, inv.currency)} is above the ${thr} threshold`, `/invoice/${inv.id}`, ts + 2);
    }
  } else if (!after.escalated && before.escalated && before.status !== 'Processing') {
    logAudit(s, inv.id, AGENT, `${prefix}Escalation withdrawn`, reason, ts + 2);
  }

  const wasOpenException = before.status === 'Exception' || before.status === 'On hold';
  const isException = after.status === 'Exception' || after.status === 'On hold';
  if (before.status === 'Processing') return 'none';
  if (wasOpenException && !isException) return 'resolved';
  if (!wasOpenException && isException) return 'new_exception';
  if (before.status !== after.status || before.exceptionType !== after.exceptionType || before.escalated !== after.escalated || before.approval !== after.approval) return 'updated';
  return 'none';
}

export interface ReclassifyResult {
  evaluated: number;
  resolved: number;
  newExceptions: number;
  updated: number;
  changedIds: string[];
}

export function reclassifyAll(s: AppData, byName: string, now: number): ReclassifyResult {
  const res: ReclassifyResult = { evaluated: 0, resolved: 0, newExceptions: 0, updated: 0, changedIds: [] };
  const list = Object.values(s.invoices).sort((a, b) => a.receivedAt - b.receivedAt);
  for (const inv of list) {
    if (isLocked(inv, now)) continue;
    res.evaluated++;
    const k = runAgent(s, inv, now, { reason: `Rules changed by ${byName}`, quiet: true });
    if (k === 'resolved') res.resolved++;
    if (k === 'new_exception') res.newExceptions++;
    if (k === 'updated') res.updated++;
    if (k !== 'none') res.changedIds.push(inv.id);
  }
  return res;
}
