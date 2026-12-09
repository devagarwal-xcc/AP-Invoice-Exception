import { create } from 'zustand';
import { immer } from 'zustand/middleware/immer';
import type { AppData, Speed } from './state';
import type { DocType, DraftEmail, EmailTemplate, Invoice, Message, Notice, RequesterRequest, Role, Settings, TemplateKey, Thread, UploadResult } from '../types';
import { confirmDocumentDraft, newDocRecord, type ConfirmResult, type DocForm } from './documents';
import { buildLines, netDays, totals } from './invoiceMath';
import { emptyData, type PersistedData } from './persist';
import { ApiError, isRemote, setRoleSource, syncFlags, v1, type Answer } from './api';
import { AGENT, addFeed, logAudit, notify, pushToast, reclassifyAll, requesterActor, runAgent, supplierActor, uid, userActor, type ActorRef } from './ops';
import { primaryAction } from '../agent/engine';
import { DAY, HOUR, fmtMoney, fmtNum, fmtUnit, fmtDate, round2 } from '../agent/format';
import { AP_MAILBOX, PEOPLE, USERS } from '../data/people';

export type OverrideAlt = 'approve' | 'reject' | 'resolve';
/** Audit entries that belong to rule/template changes rather than to one invoice. */
export const RULES_LOG_ID = 'RULES';

export interface Actions {
  setRole: (role: Role) => void;
  setSpeed: (speed: Speed) => void;
  reset: () => Promise<void>;
  /** Replace the persisted part of the state with data from the backend. */
  hydrate: (data: PersistedData, version: number, opts?: { newEpoch?: boolean }) => void;
  toast: (tone: 'success' | 'info' | 'warning' | 'error', title: string, message?: string) => void;
  dismissToast: (id: string) => void;
  markAllNotificationsRead: () => void;
  markNotificationRead: (id: string) => void;
  markThreadRead: (id: string) => void;
  dismissProcessing: () => void;

  processNewInvoice: () => Promise<void>;
  completeSeedProcessing: (invoiceId: string) => void;

  // Command actions return a promise (resolved once the backend answered, in remote mode). In local mode the
  // change is applied before the call returns, which the store-level tests rely on.
  approve: (invoiceId: string) => Promise<void>;
  bulkApprove: (invoiceIds: string[]) => Promise<void>;
  sendDraft: (invoiceId: string) => Promise<void>;
  escalate: (invoiceId: string, note: string) => Promise<void>;
  hold: (invoiceId: string, reason: string) => Promise<void>;
  releaseHold: (invoiceId: string) => Promise<void>;
  reject: (invoiceId: string, reason: string) => Promise<void>;
  override: (invoiceId: string, alt: OverrideAlt, reason: string) => Promise<void>;
  notDuplicate: (invoiceId: string, reason: string) => Promise<void>;
  updateDraft: (invoiceId: string, patch: Partial<Pick<DraftEmail, 'to' | 'cc' | 'subject' | 'body'>>) => void;
  regenerateDraft: (invoiceId: string) => Promise<void>;

  sendFollowUp: (threadId: string) => Promise<void>;
  simulateReply: (threadId: string) => Promise<void>;
  /** Sophie (Requester view) answers a request herself; same agent processing as Simulate reply. */
  requesterReply: (threadId: string, note: string) => Promise<void>;

  updateSettings: (patch: Partial<Omit<Settings, 'templates'>>, label: string) => Promise<void>;
  updateTemplate: (key: TemplateKey, tpl: EmailTemplate) => Promise<void>;

  /** Upload page: store and read a file, and register it as a document to review. Returns the new document id. */
  uploadDocument: (file: Blob, name: string, type?: DocType) => Promise<string>;
  /** Local mode (tests): register a file someone already read. Returns the new document id. */
  addUploadedDocument: (res: UploadResult, type?: DocType) => string;
  /** Upload page: confirm a reviewed document; creates the PO / goods receipt / invoice and runs the agent. */
  confirmDocument: (docId: string, form: DocForm) => Promise<ConfirmResult>;
  discardDocument: (docId: string, reason: string) => Promise<void>;

  /** Remote mode: reload what this role may see from the backend (the workspace, or the requester's requests). */
  refresh: () => Promise<void>;
}

export interface SyncState {
  /** True once the backend has answered (or a test has hydrated the store). */
  loaded: boolean;
  loadError: string | null;
  /** Version of the backend database this tab last saw or wrote. */
  serverVersion: number;
  syncStatus: 'idle' | 'saving' | 'error';
  /** Remote mode, requester view: her requests as GET /my-requests returns them (no prices). */
  myRequests: RequesterRequest[];
}

export type Store = AppData & SyncState & Actions;

/** Actions that become backend commands in remote mode; their local versions may return anything. */
type CommandKey =
  | 'approve' | 'bulkApprove' | 'sendDraft' | 'escalate' | 'hold' | 'releaseHold' | 'reject' | 'override' | 'notDuplicate'
  | 'regenerateDraft' | 'sendFollowUp' | 'updateSettings' | 'updateTemplate' | 'uploadDocument' | 'confirmDocument' | 'discardDocument';
type LocalStore = Omit<Store, CommandKey> & { [K in CommandKey]: (...args: Parameters<Store[K]>) => unknown };

const MIN = 60_000;

const actorFor = (s: AppData): ActorRef => userActor(s.role);
const firstName = (s: AppData) => USERS[s.role].first;

/* ---------------------------------------------------------------------- */
/* Mutators (operate on immer drafts)                                     */
/* ---------------------------------------------------------------------- */

function mSendDraft(s: AppData, inv: Invoice, now: number, accepted: boolean, quietToast = false) {
  const d = inv.draft;
  if (!d) return false;
  const actor = actorFor(s);
  const v = s.vendors[inv.vendorId];
  const msg: Message = {
    id: uid('msg'),
    direction: 'out',
    fromName: 'Accounts Payable · Northwind',
    fromEmail: AP_MAILBOX,
    toName: d.toName,
    toEmail: d.to,
    cc: d.cc,
    ts: now,
    subject: d.subject,
    body: d.body,
    draftedByAgent: true,
    approvedBy: firstName(s),
    kind: 'query',
  };
  let t = s.threads.find((x) => x.invoiceId === inv.id && x.counterpartEmail === d.to && x.status !== 'Closed');
  if (!t) {
    t = {
      id: uid('th'),
      invoiceId: inv.id,
      counterpartName: d.toName,
      counterpartEmail: d.to,
      counterpartType: d.recipientType,
      subject: d.subject,
      status: 'Awaiting reply',
      messages: [msg],
      unread: false,
      lastOutboundAt: now,
    };
    s.threads.push(t);
  } else {
    t.messages.push(msg);
    t.status = 'Awaiting reply';
    t.lastOutboundAt = now;
  }
  inv.awaitingReply = true;
  inv.humanLocked = true;
  inv.manualReview = false;
  inv.milestones.email = now;
  if (accepted) logAudit(s, inv.id, actor, 'Recommendation approved', inv.cls?.recommendedAction ?? 'Send drafted email', now - 1, 'accepted');
  logAudit(s, inv.id, actor, `Email sent to ${d.toName}`, `${d.subject}${d.edited ? ` (edited by ${d.editedBy})` : ''}`, now);
  const what: Record<TemplateKey, string> = {
    price: 'price query',
    qty: 'quantity query',
    grn: 'delivery confirmation request',
    po: 'PO request',
    duplicate: 'duplicate notice',
  };
  addFeed(s, 'email', `${firstName(s)} sent ${what[d.template]} to ${d.recipientType === 'supplier' ? v.name : d.toName} for ${inv.id}`, inv.id, actor.name, now);
  if (!quietToast) pushToast(s, 'success', `Email sent to ${d.toName}`, `${inv.id} is now awaiting reply · see Communications`);
  return true;
}

function mApproveRelease(s: AppData, inv: Invoice, now: number, quietToast = false) {
  const actor = actorFor(s);
  inv.status = 'Matched';
  inv.approval = s.role === 'manager' ? 'manager' : 'clerk';
  inv.approvedAt = now;
  inv.approvedBy = actor.name;
  inv.humanLocked = true;
  inv.milestones.resolved = now;
  logAudit(s, inv.id, actor, 'Approved for payment release', `${inv.cls?.diagnosis ?? ''}; agent recommendation accepted. Finance releases payment outside this tool`, now, 'accepted');
  addFeed(s, 'approve', `${firstName(s)} approved ${inv.id} for payment release`, inv.id, actor.name, now);
  if (!quietToast) pushToast(s, 'success', `${inv.id} approved for payment release`, 'Finance releases the payment outside this tool');
}

function mManagerApprove(s: AppData, inv: Invoice, now: number, quietToast = false) {
  const actor = userActor('manager');
  const v = s.vendors[inv.vendorId];
  inv.approval = 'manager';
  inv.approvedAt = now;
  inv.approvedBy = actor.name;
  inv.humanLocked = true;
  inv.awaitingReply = false;
  inv.manualReview = false;
  if (inv.status === 'Matched') {
    // stays Matched, approved
  } else {
    inv.status = 'Resolved';
    inv.resolution = 'Approved by manager';
    inv.resolvedAt = now;
  }
  inv.milestones.resolved = now;
  logAudit(
    s,
    inv.id,
    actor,
    'Approved by manager: approved for payment release',
    `${inv.cls?.diagnosis ?? ''}. Accepted by AP Manager (${fmtMoney(inv.total, inv.currency)})`,
    now,
    'accepted',
  );
  addFeed(s, 'approve', `Daniel approved ${inv.id} (${fmtMoney(inv.total, inv.currency)}, ${v.name}) as manager`, inv.id, actor.name, now);
  notify(s, 'approval', `${inv.id} approved by Daniel Weber`, `${v.name} · ${fmtMoney(inv.total, inv.currency)} approved for payment release`, `/invoice/${inv.id}`, now);
  if (!quietToast) pushToast(s, 'success', `${inv.id} approved by manager`, 'Approved for payment release · Priya has been notified');
}

function mConfirmDuplicate(s: AppData, inv: Invoice, now: number, quietToast = false) {
  const actor = actorFor(s);
  const v = s.vendors[inv.vendorId];
  const orig = inv.duplicateOf ?? inv.cls?.duplicateOf;
  inv.status = 'Rejected';
  inv.duplicateOf = orig;
  inv.resolution = `Duplicate of ${orig}`;
  inv.resolvedAt = now;
  inv.humanLocked = true;
  inv.manualReview = false;
  inv.milestones.resolved = now;
  logAudit(s, inv.id, actor, 'Duplicate confirmed', `Rejected as duplicate of ${orig}; ${fmtMoney(inv.total, inv.currency)} double payment prevented`, now, 'accepted');
  const d = inv.draft;
  if (d) {
    s.threads.push({
      id: uid('th'),
      invoiceId: inv.id,
      counterpartName: d.toName,
      counterpartEmail: d.to,
      counterpartType: 'supplier',
      subject: d.subject,
      status: 'Closed',
      unread: false,
      lastOutboundAt: now,
      messages: [
        {
          id: uid('msg'),
          direction: 'out',
          fromName: 'Accounts Payable · Northwind',
          fromEmail: AP_MAILBOX,
          toName: d.toName,
          toEmail: d.to,
          cc: d.cc,
          ts: now,
          subject: d.subject,
          body: d.body,
          draftedByAgent: true,
          approvedBy: firstName(s),
          kind: 'notice',
        },
      ],
    });
    inv.milestones.email = now;
    logAudit(s, inv.id, actor, `Duplicate notice sent to ${d.toName}`, d.subject, now + 1);
  }
  addFeed(s, 'duplicate', `${firstName(s)} confirmed ${inv.id} as duplicate of ${orig}: ${fmtMoney(inv.total, inv.currency)} double payment prevented (${v.name})`, inv.id, actor.name, now);
  if (!quietToast) pushToast(s, 'success', `${inv.id} rejected as duplicate`, `Duplicate of ${orig} · supplier notified · Duplicates prevented +1`);
}

function mEscalate(s: AppData, inv: Invoice, note: string, now: number, accepted: boolean, quietToast = false) {
  const actor = actorFor(s);
  const v = s.vendors[inv.vendorId];
  const was = inv.escalated;
  inv.escalated = true;
  inv.escalatedBy = actor.name;
  inv.escalationNote = note || undefined;
  inv.humanLocked = true;
  inv.manualReview = false;
  logAudit(s, inv.id, actor, was ? 'Escalation note added' : 'Escalated to manager', note ? `Note: ${note}` : 'Assigned to Daniel Weber (AP Manager)', now, accepted ? 'accepted' : undefined);
  addFeed(s, 'escalate', `${firstName(s)} escalated ${inv.id} to Daniel Weber (${fmtMoney(inv.total, inv.currency)})`, inv.id, actor.name, now);
  notify(s, 'escalation', `${inv.id} escalated by ${actor.name}`, `${v.name} · ${fmtMoney(inv.total, inv.currency)}${note ? ` · "${note}"` : ''}`, `/invoice/${inv.id}`, now);
  if (!quietToast) pushToast(s, 'info', `${inv.id} escalated to Daniel Weber`, 'Assigned to the AP Manager for approval');
}

function mApprove(s: AppData, inv: Invoice, now: number, quietToast = false): string | null {
  const pa = primaryAction(inv, s.role);
  if (pa.disabled) return null;
  switch (pa.kind) {
    case 'send_email':
      return mSendDraft(s, inv, now, true, quietToast) ? 'email' : null;
    case 'approve_release':
      mApproveRelease(s, inv, now, quietToast);
      return 'release';
    case 'confirm_duplicate':
      mConfirmDuplicate(s, inv, now, quietToast);
      return 'duplicate';
    case 'escalate':
      mEscalate(s, inv, '', now, true, quietToast);
      return 'escalate';
    case 'manager_approve':
      mManagerApprove(s, inv, now, quietToast);
      return 'manager';
    default:
      return null;
  }
}

function replyFor(s: AppData, inv: Invoice, t: Thread): { body: string; summary: string } {
  const v = s.vendors[inv.vendorId];
  const cls = inv.cls;
  const cur = inv.currency;
  if (t.counterpartType === 'requester') {
    const p = PEOPLE[t.counterpartName] ?? { name: t.counterpartName, department: '' };
    const first = p.name.split(' ')[0];
    if (inv.exceptionType === 'Missing GRN') {
      const items = inv.lines.map((l) => `${fmtNum(l.qty)} × ${l.description}`).join(', ');
      return {
        body: `Hi,\n\nYes, confirmed: everything arrived on ${fmtDate(Date.now() - 2 * DAY)} in good condition (${items}). Please go ahead and post the receipt.\n\nThanks,\n${first}\n${p.department}`,
        summary: 'Delivery confirmed in full',
      };
    }
    return {
      body: `Hi,\n\nThe PO has now been approved: ${`PO-${s.counters.po}`}. The work was completed on site and I've signed it off as received.\n\nThanks,\n${first}\n${p.department}`,
      summary: `PO-${s.counters.po} raised and service confirmed`,
    };
  }
  if (inv.exceptionType === 'Price variance' || (inv.exceptionType === 'Qty mismatch' && cls?.matchLines.some((l) => !l.priceOk) && !cls?.matchLines.some((l) => !l.qtyOk))) {
    const bad = cls?.matchLines.filter((l) => !l.priceOk) ?? [];
    const amt = round2(bad.reduce((x, l) => x + Math.max(0, l.priceVarianceAmt ?? 0), 0));
    const line = bad[0];
    const cn = inv.id === 'INV-2207' ? 'CN-0912' : `CN-0${s.counters.cn}`;
    return {
      body: `Dear Accounts Payable,\n\nThank you for flagging this. You are right: ${bad.length === 1 && line ? `the PO price of ${fmtUnit(line.pricePO ?? 0, cur)} for ${line.description} applies` : 'the PO prices apply'}. We have issued credit note ${cn} for ${fmtMoney(amt, cur)} to cover the difference; please find it attached.\n\nKind regards,\n${v.contact}\n${v.name}`,
      summary: `Credit note ${cn} for ${fmtMoney(amt, cur)}`,
    };
  }
  if (inv.exceptionType === 'Qty mismatch') {
    const bad = cls?.matchLines.filter((l) => !l.qtyOk || !l.priceOk) ?? [];
    const amt = round2(
      bad.reduce((x, l) => x + Math.max(0, l.qtyVariance ?? 0) * l.priceInv + (l.priceOk ? 0 : Math.max(0, l.priceVarianceAmt ?? 0)), 0),
    );
    const cn = `CN-0${s.counters.cn}`;
    const l = bad[0];
    return {
      body: `Dear Accounts Payable,\n\nApologies: we invoiced the full order but only ${fmtNum(l?.qtyGRN ?? 0)} × ${l?.description} were shipped. The balance is on back-order and will be invoiced separately when delivered. We have issued a partial credit note ${cn} for ${fmtMoney(amt, cur)}.\n\nKind regards,\n${v.contact}\n${v.name}`,
      summary: `Partial credit note ${cn} for ${fmtMoney(amt, cur)}`,
    };
  }
  return {
    body: `Dear Accounts Payable,\n\nThank you, we have noted this and updated our records.\n\nKind regards,\n${v.contact}\n${v.name}`,
    summary: 'Acknowledged',
  };
}

function mApplyReply(s: AppData, inv: Invoice, t: Thread, now: number) {
  const v = s.vendors[inv.vendorId];
  inv.awaitingReply = false;
  if (t.counterpartType === 'requester') {
    const who = t.counterpartName;
    if (inv.exceptionType === 'Missing GRN' && inv.poNo) {
      const grnNo = `GRN-${s.counters.grn++}`;
      s.grns[inv.poNo] = { no: grnNo, poNo: inv.poNo, receivedAt: now, postedBy: `Agent (confirmed by ${who})`, lines: inv.lines.map((l) => ({ description: l.description, qtyReceived: l.qty })) };
      logAudit(s, inv.id, AGENT, `${grnNo} posted`, `Delivery confirmed by ${who} (Requester); goods receipt posted against ${inv.poNo}`, now);
      addFeed(s, 'resolve', `Posted ${grnNo} for ${inv.id} after ${who} confirmed delivery`, inv.id, 'Agent', now);
    } else {
      const poNo = `PO-${s.counters.po++}`;
      s.pos[poNo] = { no: poNo, vendorId: inv.vendorId, requester: who, createdAt: now, lines: inv.lines.map((l) => ({ description: l.description, qty: l.qty, unitPrice: l.unitPrice })) };
      const grnNo = `GRN-${s.counters.grn++}`;
      s.grns[poNo] = { no: grnNo, poNo, receivedAt: now, postedBy: `Agent (service confirmed by ${who})`, lines: inv.lines.map((l) => ({ description: l.description, qtyReceived: l.qty })) };
      inv.poNo = poNo;
      logAudit(s, inv.id, AGENT, `${poNo} linked`, `PO raised by ${who}; linked to ${inv.id}`, now);
      logAudit(s, inv.id, AGENT, `${grnNo} posted`, `Service completion confirmed by ${who}`, now + 1);
      addFeed(s, 'resolve', `Linked ${poNo} and posted ${grnNo} for ${inv.id}`, inv.id, 'Agent', now);
    }
    inv.humanLocked = false;
    runAgent(s, inv, now + 2, { quiet: false });
    pushToast(
      s,
      'success',
      `${inv.id} re-matched: ${inv.status === 'Matched' ? (inv.approval === 'auto' ? 'Matched · auto-approved' : 'Matched · ready for approval') : inv.status}`,
      '3-way match re-run with the new documents',
    );
    return;
  }
  // Supplier credit note
  const bad = inv.cls?.matchLines ?? [];
  let amt = 0;
  if (inv.exceptionType === 'Qty mismatch') {
    amt = round2(bad.reduce((x, l) => x + (l.qtyOk ? 0 : Math.max(0, l.qtyVariance ?? 0) * l.priceInv) + (l.priceOk ? 0 : Math.max(0, l.priceVarianceAmt ?? 0)), 0));
  } else {
    amt = round2(bad.reduce((x, l) => x + (l.priceOk ? 0 : Math.max(0, l.priceVarianceAmt ?? 0)), 0));
  }
  const cn = inv.id === 'INV-2207' ? 'CN-0912' : `CN-0${s.counters.cn++}`;
  inv.creditNote = { no: cn, amount: amt, recordedAt: now };
  logAudit(s, inv.id, AGENT, 'Credit note recorded', `${cn} for ${fmtMoney(amt, inv.currency)} from ${v.name}; net invoice now matches PO${inv.exceptionType === 'Qty mismatch' ? ' and GRN' : ''}`, now);
  inv.status = 'Resolved';
  inv.resolution = `Credit note ${cn}`;
  inv.resolvedAt = now + 1;
  inv.milestones.resolved = now + 1;
  logAudit(s, inv.id, AGENT, 'Resolved', `Exception closed with credit note ${cn}; ready for payment release by finance`, now + 1);
  addFeed(s, 'resolve', `Resolved ${inv.id}: credit note ${cn} (${fmtMoney(amt, inv.currency)}) recorded from ${v.name}`, inv.id, 'Agent', now + 1);
  pushToast(s, 'success', `${inv.id} resolved`, `Credit note ${cn} recorded · savings +${fmtMoney(amt * (inv.currency === 'USD' ? 1 : inv.currency === 'EUR' ? 1.08 : 1.27), 'USD')}`);
}

/* ---------------------------------------------------------------------- */
/* Store                                                                  */
/* ---------------------------------------------------------------------- */

export const useStore = create<Store>()(
  immer((set, get) => {
    const wait = (ms: number) => new Promise<void>((r) => setTimeout(r, ms / get().speed));
    const withInv = (id: string, fn: (s: AppData, inv: Invoice, now: number) => void) =>
      set((s) => {
        const inv = s.invoices[id];
        if (inv) fn(s, inv, Date.now());
      });

    /* ---- remote mode: commands go to the FastAPI backend, then the tab reloads what it may see ---- */

    const showNotice = (n?: Notice | null) => {
      if (n) set((s) => pushToast(s, n.tone, n.title, n.message ?? undefined));
    };

    async function refreshNow() {
      if (get().role === 'requester') {
        const [requests, rev] = await Promise.all([v1.myRequests(), v1.revision()]);
        set((s) => {
          s.myRequests = requests;
          s.serverVersion = rev.revision;
        });
        return;
      }
      const res = await v1.workspace();
      get().hydrate(res.data, res.revision);
    }

    /** Draft edits are applied locally at once and sent after a pause in typing (one PATCH per pause). */
    const pendingDrafts = new Map<string, { timer: ReturnType<typeof setTimeout>; patch: Record<string, string> }>();
    async function flushDraft(invoiceId: string) {
      const p = pendingDrafts.get(invoiceId);
      if (!p) return;
      clearTimeout(p.timer);
      pendingDrafts.delete(invoiceId);
      try {
        await v1.updateDraft(invoiceId, p.patch);
      } catch (e) {
        set((s) => pushToast(s, 'error', 'Draft not saved', (e as Error).message));
      } finally {
        syncFlags.pending = pendingDrafts.size + syncFlags.inflight;
      }
    }
    const flushDrafts = () => Promise.all([...pendingDrafts.keys()].map(flushDraft));

    let queue: Promise<unknown> = Promise.resolve();
    let queued = 0;
    /**
     * Run one command against the backend, one at a time and in order: send pending draft edits first, then the
     * command, reload, and show the backend's notice. A refused command (403 / 409 / 422) shows why and reloads,
     * since the usual cause is that someone else changed the invoice first.
     */
    function remote<T extends Answer | void>(
      fn: () => Promise<T>,
      opts: { quiet?: boolean; reload?: boolean; ignore?: number[]; /** skip the reload when more commands are queued */ coalesce?: boolean } = {},
    ): Promise<T | null> {
      queued++;
      const run = async (): Promise<T | null> => {
        syncFlags.inflight++;
        syncFlags.pending = pendingDrafts.size + syncFlags.inflight;
        try {
          await flushDrafts();
          const r = await fn();
          if (opts.reload !== false && !(opts.coalesce && queued > 1)) await refreshNow();
          if (!opts.quiet) showNotice((r as Answer | undefined)?.notice);
          return r;
        } catch (e) {
          const status = e instanceof ApiError ? e.status : 0;
          if (!opts.ignore?.includes(status)) {
            const title = status === 409 ? 'Not possible any more' : status === 403 ? 'Not allowed for this role' : status ? 'Action refused' : 'Backend not reachable';
            set((s) => pushToast(s, 'error', title, (e as Error).message));
          }
          await refreshNow().catch(() => undefined);
          return null;
        } finally {
          queued--;
          syncFlags.inflight--;
          syncFlags.pending = pendingDrafts.size + syncFlags.inflight;
        }
      };
      const p = queue.then(run, run);
      queue = p.catch(() => undefined);
      return p;
    }

    /** The processing card for an invoice the backend already decided (the steps are shown for the demo). */
    async function animateCard(id: string, epoch: number, notice?: Notice | null) {
      set((s) => {
        s.processing = { invoiceId: id, step: 0, done: false };
      });
      for (let step = 1; step <= 4; step++) {
        await wait(600);
        if (get().epoch !== epoch) return;
        set((s) => {
          if (s.processing) s.processing.step = step;
        });
      }
      set((s) => {
        const inv = s.invoices[id];
        if (!s.processing || !inv?.cls) return;
        s.processing.done = true;
        if (inv.status === 'Matched') {
          s.processing.result = `${inv.approval === 'auto' ? 'Auto-approved' : 'Ready for one-click approval'}: ${inv.cls.diagnosis}`;
          s.processing.tone = 'success';
        } else {
          s.processing.result = `${inv.exceptionType}: ${inv.cls.diagnosis}`;
          s.processing.tone = 'warning';
        }
      });
      showNotice(notice);
      setTimeout(() => {
        const p = get().processing;
        if (p && p.invoiceId === id && p.done && get().epoch === epoch) get().dismissProcessing();
      }, 6000);
    }

    async function runReply(threadId: string, delay: number, note: string) {
        const epoch = get().epoch;
        if (get().replyProcessing && get().replyProcessing!.phase !== 'done') return;
        set((s) => {
          s.replyProcessing = { threadId, phase: 'waiting', step: 0 };
        });
        await wait(delay);
        if (get().epoch !== epoch) return;
        if (isRemote()) {
          const fromRequester = get().role === 'requester';
          const r = await remote(() => (fromRequester ? v1.requesterReply(threadId, note) : v1.simulateReply(threadId)), { quiet: true });
          if (!r) {
            set((s) => {
              s.replyProcessing = null;
            });
            return;
          }
          set((s) => {
            if (s.replyProcessing) s.replyProcessing.phase = 'processing';
          });
          for (let step = 1; step <= 4; step++) {
            await wait(600);
            if (get().epoch !== epoch) return;
            set((s) => {
              if (s.replyProcessing) s.replyProcessing.step = step;
            });
          }
          set((s) => {
            if (s.replyProcessing) s.replyProcessing.phase = 'done';
          });
          showNotice(r.notice);
          await wait(2400);
          if (get().epoch !== epoch) return;
          set((s) => {
            if (s.replyProcessing?.threadId === threadId) s.replyProcessing = null;
          });
          return;
        }
        set((s) => {
          const t = s.threads.find((x) => x.id === threadId);
          if (!t) return;
          const inv = s.invoices[t.invoiceId];
          const v = s.vendors[inv.vendorId];
          const now = Date.now();
          const r = replyFor(s, inv, t);
          const typed = note.trim();
          if (typed) r.body = `${typed}

${t.counterpartName.split(' ')[0]}`;
          const isReq = t.counterpartType === 'requester';
          const fromEmail = isReq ? PEOPLE[t.counterpartName]?.email ?? t.counterpartEmail : v.email;
          t.messages.push({ id: uid('msg'), direction: 'in', fromName: t.counterpartName, fromEmail, toName: 'Accounts Payable', toEmail: AP_MAILBOX, ts: now, subject: `RE: ${t.subject}`, body: r.body, kind: 'reply' });
          t.status = 'Replied';
          t.unread = true;
          inv.milestones.reply = now;
          logAudit(s, inv.id, isReq ? requesterActor(t.counterpartName) : supplierActor(v), 'Reply received', `${r.summary}${typed ? ` · "${typed.slice(0, 80)}"` : ''}${delay < 1000 ? ' (sent from requester mailbox)' : ''}`, now);
          addFeed(s, 'reply', `${isReq ? t.counterpartName : v.name} replied on ${inv.id}: ${r.summary}`, inv.id, isReq ? t.counterpartName : v.name, now);
          notify(s, 'reply', `Reply from ${isReq ? t.counterpartName : v.name} on ${inv.id}`, r.summary, `/communications/${t.id}`, now);
          if (s.replyProcessing) s.replyProcessing.phase = 'processing';
        });
        for (let step = 1; step <= 4; step++) {
          await wait(600);
          if (get().epoch !== epoch) return;
          set((s) => {
            if (s.replyProcessing) s.replyProcessing.step = step;
          });
        }
        set((s) => {
          const t = s.threads.find((x) => x.id === threadId);
          if (!t) return;
          const inv = s.invoices[t.invoiceId];
          mApplyReply(s, inv, t, Date.now());
          if (s.replyProcessing) s.replyProcessing.phase = 'done';
        });
        await wait(2400);
        if (get().epoch !== epoch) return;
        set((s) => {
          if (s.replyProcessing?.threadId === threadId) s.replyProcessing = null;
        });
    }

    /** Agent processing animation for one invoice (Reading invoice → Matching PO → Checking GRN → Diagnosing), then the agent's decision. */
    async function runProcessing(id: string, epoch: number, extractNote?: string) {
      for (let step = 1; step <= 4; step++) {
        await wait(600);
        if (get().epoch !== epoch) return;
        set((s) => {
          if (!s.processing) return;
          s.processing.step = step;
          if (step === 1) {
            const inv = s.invoices[id];
            inv.milestones.extracted = Date.now();
            logAudit(s, id, AGENT, `Extracted ${inv.lines.length} line items`, extractNote ?? `OCR confidence ${inv.extractionConfidence}%; header fields, PO reference, totals and terms captured`);
          }
        });
      }
      set((s) => {
        const inv = s.invoices[id];
        if (!inv) return;
        const now = Date.now();
        runAgent(s, inv, now);
        if (!s.processing) s.processing = { invoiceId: id, step: 4, done: true };
        s.processing.done = true;
        if (inv.status === 'Matched' && inv.approval === 'auto') {
          s.processing.result = `Auto-approved: ${inv.cls!.diagnosis}`;
          s.processing.tone = 'success';
          pushToast(s, 'success', `${inv.id} auto-approved`, inv.cls!.diagnosis);
          notify(s, 'auto', `Auto-approved ${inv.id}`, `${s.vendors[inv.vendorId].name} · ${fmtMoney(inv.total, inv.currency)} · ${inv.cls!.diagnosis}`, `/invoice/${inv.id}`, now);
        } else if (inv.status === 'Matched') {
          s.processing.result = `Ready for one-click approval: ${inv.cls!.diagnosis}`;
          s.processing.tone = 'success';
          pushToast(s, 'info', `${inv.id} matched: ready for approval`, s.settings.autonomy === 'suggest' ? 'Suggest only mode: approve it from the Exception Queue' : inv.cls!.diagnosis);
        } else {
          s.processing.result = `${inv.exceptionType}: ${inv.cls!.diagnosis}`;
          s.processing.tone = 'warning';
          pushToast(s, 'warning', `${inv.id}: ${inv.exceptionType}`, `${inv.cls!.recommendedAction}`);
        }
      });
      setTimeout(() => {
        const p = get().processing;
        if (p && p.invoiceId === id && p.done && get().epoch === epoch) get().dismissProcessing();
      }, 6000);
    }

    const L: LocalStore = {
      ...emptyData(),
      loaded: false,
      loadError: null,
      serverVersion: 0,
      syncStatus: 'idle',
      myRequests: [],
      refresh: () => refreshNow(),

      hydrate: (data, version, opts = {}) =>
        set((s) => {
          Object.assign(s, data);
          s.serverVersion = version;
          s.loaded = true;
          s.loadError = null;
          if (opts.newEpoch) {
            s.epoch += 1;
            s.processing = null;
            s.replyProcessing = null;
          }
        }),

      setRole: (role) =>
        set((s) => {
          s.role = role;
          pushToast(s, 'info', `Viewing as ${USERS[role].name}`, USERS[role].title);
        }),
      setSpeed: (speed) =>
        set((s) => {
          s.speed = speed;
        }),
      // Local mode has no backend to re-seed (the tests hydrate a fresh seed themselves).
      reset: async () =>
        set((s) => {
          pushToast(s, 'error', 'Reset failed', 'No backend connected');
        }),
      toast: (tone, title, message) =>
        set((s) => {
          pushToast(s, tone, title, message);
        }),
      dismissToast: (id) =>
        set((s) => {
          s.toasts = s.toasts.filter((t) => t.id !== id);
        }),
      markAllNotificationsRead: () =>
        set((s) => {
          s.notifications.forEach((n) => (n.read = true));
        }),
      markNotificationRead: (id) =>
        set((s) => {
          const n = s.notifications.find((x) => x.id === id);
          if (n) n.read = true;
        }),
      markThreadRead: (id) =>
        set((s) => {
          const t = s.threads.find((x) => x.id === id);
          if (t) t.unread = false;
        }),
      dismissProcessing: () =>
        set((s) => {
          s.processing = null;
        }),

      processNewInvoice: async () => {
        const st = get();
        if (!st.loaded || !st.catalog.newInvoiceTemplates.length) return;
        if (st.processing && !st.processing.done) {
          get().toast('warning', 'Agent is busy', 'Wait for the current invoice to finish processing');
          return;
        }
        const epoch = st.epoch;
        let id = '';
        set((s) => {
          const now = Date.now();
          const templates = s.catalog.newInvoiceTemplates;
          const tpl = templates[s.counters.newTpl % templates.length];
          const v = s.vendors[tpl.v];
          const meta = s.catalog.vendorMeta[tpl.v];
          id = `INV-${s.counters.invoice++}`;
          const poNo = `PO-${s.counters.po++}`;
          s.pos[poNo] = {
            no: poNo,
            vendorId: v.id,
            requester: tpl.req ?? meta.requester,
            createdAt: now - 12 * DAY,
            lines: tpl.lines.map((l) => ({ description: l[0], qty: l[1], unitPrice: l[3] ?? l[2] })),
          };
          s.grns[poNo] = {
            no: `GRN-${5560 + s.counters.newTpl}`,
            poNo,
            receivedAt: now - 20 * HOUR,
            postedBy: 'Warehouse (SAP MIGO)',
            lines: tpl.lines.map((l) => ({ description: l[0], qtyReceived: l[4] ?? l[1] })),
          };
          s.counters.newTpl++;
          const lines = buildLines(id, tpl.lines);
          const taxRate = tpl.tax ?? meta.tax;
          const t = totals(lines, taxRate);
          const invoiceDate = now - DAY;
          s.invoices[id] = {
            id,
            vendorId: v.id,
            vendorRef: `${v.refPrefix}${50000 + s.counters.invoice}`,
            currency: v.currency,
            invoiceDate,
            receivedAt: now,
            dueDate: invoiceDate + netDays(meta.terms) * DAY,
            terms: meta.terms,
            poNo,
            requester: tpl.req ?? meta.requester,
            lines,
            taxRate,
            ...t,
            extractionConfidence: 97,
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
          logAudit(s, id, AGENT, 'Invoice received', `PDF received via ${AP_MAILBOX} from ${v.email}`, now);
          addFeed(s, 'receive', `Received ${id} from ${v.name} (${fmtMoney(t.total, v.currency)})`, id, 'Agent', now);
          s.processing = { invoiceId: id, step: 0, done: false };
        });
        await runProcessing(id, epoch);
      },

      completeSeedProcessing: (invoiceId) =>
        withInv(invoiceId, (s, inv, now) => {
          if (inv.status !== 'Processing') return;
          logAudit(s, inv.id, AGENT, `Extracted ${inv.lines.length} line item${inv.lines.length > 1 ? 's' : ''}`, `OCR confidence ${inv.extractionConfidence}%`, now - 2000);
          runAgent(s, inv, now);
          const status = inv.status as Invoice['status'];
          const label = status === 'Matched' ? (inv.approval === 'auto' ? 'auto-approved' : 'ready for approval') : `${inv.exceptionType} flagged`;
          pushToast(s, status === 'Matched' ? 'info' : 'warning', `${inv.id} processed: ${label}`, inv.cls?.diagnosis);
        }),

      approve: (invoiceId) =>
        withInv(invoiceId, (s, inv, now) => {
          mApprove(s, inv, now);
        }),

      bulkApprove: (ids) =>
        set((s) => {
          const now = Date.now();
          const counts: Record<string, number> = {};
          let n = 0;
          ids.forEach((id, k) => {
            const inv = s.invoices[id];
            if (!inv) return;
            const r = mApprove(s, inv, now + k, true);
            if (r) {
              counts[r] = (counts[r] ?? 0) + 1;
              n++;
            }
          });
          const parts = [
            counts.email ? `${counts.email} email${counts.email > 1 ? 's' : ''} sent` : '',
            counts.release ? `${counts.release} approved for release` : '',
            counts.duplicate ? `${counts.duplicate} duplicate${counts.duplicate > 1 ? 's' : ''} confirmed` : '',
            counts.escalate ? `${counts.escalate} escalated` : '',
            counts.manager ? `${counts.manager} manager-approved` : '',
          ].filter(Boolean);
          pushToast(s, n ? 'success' : 'warning', n ? `Approved ${n} item${n > 1 ? 's' : ''}` : 'Nothing approved', parts.join(' · ') || 'Selected items need a different role or action');
        }),

      sendDraft: (invoiceId) =>
        withInv(invoiceId, (s, inv, now) => {
          const pa = primaryAction(inv, s.role);
          const accepted = inv.cls?.actionKind === 'send_email' && !inv.manualReview;
          if (s.role === 'clerk' && (inv.escalated || inv.cls?.requiresManager)) {
            pushToast(s, 'error', 'Requires manager approval', 'Items above the manager threshold need Daniel Weber');
            return;
          }
          void pa;
          mSendDraft(s, inv, now, accepted);
        }),

      escalate: (invoiceId, note) =>
        withInv(invoiceId, (s, inv, now) => {
          mEscalate(s, inv, note, now, inv.cls?.actionKind === 'escalate' && !inv.escalated);
        }),

      hold: (invoiceId, reason) =>
        withInv(invoiceId, (s, inv, now) => {
          const actor = actorFor(s);
          inv.status = 'On hold';
          inv.holdReason = reason;
          inv.heldBy = actor.name;
          inv.humanLocked = true;
          inv.manualReview = false;
          logAudit(s, inv.id, actor, 'Put on hold', reason, now);
          addFeed(s, 'hold', `${firstName(s)} put ${inv.id} on hold: ${reason}`, inv.id, actor.name, now);
          pushToast(s, 'warning', `${inv.id} put on hold`, reason);
        }),

      releaseHold: (invoiceId) =>
        withInv(invoiceId, (s, inv, now) => {
          const actor = actorFor(s);
          logAudit(s, inv.id, actor, 'Hold released', 'Returned to the agent for re-evaluation', now);
          inv.humanLocked = false;
          inv.manualReview = false;
          inv.heldBy = undefined;
          inv.holdReason = undefined;
          inv.status = 'Exception';
          runAgent(s, inv, now + 1, { quiet: false });
          addFeed(s, 'process', `${firstName(s)} released hold on ${inv.id}; agent re-evaluated it`, inv.id, actor.name, now + 2);
          pushToast(s, 'info', `Hold released on ${inv.id}`, inv.cls?.diagnosis);
        }),

      reject: (invoiceId, reason) =>
        withInv(invoiceId, (s, inv, now) => {
          const actor = actorFor(s);
          inv.manualReview = true;
          inv.humanLocked = true;
          logAudit(s, inv.id, actor, 'Agent recommendation rejected', `${reason} (was: ${inv.cls?.recommendedAction})`, now, 'rejected');
          addFeed(s, 'reject', `${firstName(s)} rejected the agent's recommendation on ${inv.id}: moved to manual review`, inv.id, actor.name, now);
          pushToast(s, 'warning', `Recommendation rejected · ${inv.id}`, 'Moved to manual review');
        }),

      override: (invoiceId, alt, reason) =>
        withInv(invoiceId, (s, inv, now) => {
          const actor = actorFor(s);
          const labels: Record<OverrideAlt, string> = { approve: 'approve as is', reject: 'reject invoice', resolve: 'mark as resolved' };
          inv.awaitingReply = false;
          inv.manualReview = false;
          inv.humanLocked = true;
          inv.resolvedAt = now;
          inv.milestones.resolved = now;
          if (alt === 'approve') {
            inv.status = 'Resolved';
            inv.resolution = 'Overridden: approved as is';
            inv.approval = s.role === 'manager' ? 'manager' : 'clerk';
            inv.approvedAt = now;
            inv.approvedBy = actor.name;
          } else if (alt === 'reject') {
            inv.status = 'Rejected';
            inv.resolution = `Rejected by ${actor.name}`;
            inv.duplicateOf = inv.exceptionType === 'Duplicate' ? inv.duplicateOf : undefined;
          } else {
            inv.status = 'Resolved';
            inv.resolution = 'Marked as resolved manually';
          }
          logAudit(s, inv.id, actor, `Override: ${labels[alt]}`, `${reason} (agent recommended: ${inv.cls?.recommendedAction})`, now, 'overridden');
          addFeed(s, 'override', `${firstName(s)} overrode the agent on ${inv.id}: ${labels[alt]}`, inv.id, actor.name, now);
          pushToast(s, 'success', `Override applied · ${inv.id}`, `${labels[alt][0].toUpperCase()}${labels[alt].slice(1)} · counts against agent acceptance rate`);
        }),

      notDuplicate: (invoiceId, reason) =>
        withInv(invoiceId, (s, inv, now) => {
          const actor = actorFor(s);
          logAudit(s, inv.id, actor, 'Override: not a duplicate', reason, now, 'overridden');
          inv.notDuplicate = true;
          inv.humanLocked = false;
          inv.manualReview = false;
          runAgent(s, inv, now + 1, { quiet: false });
          addFeed(s, 'override', `${firstName(s)} marked ${inv.id} as not a duplicate; agent re-ran the match`, inv.id, actor.name, now + 2);
          pushToast(s, 'info', `${inv.id} released from duplicate hold`, inv.cls?.diagnosis);
        }),

      updateDraft: (invoiceId, patch) =>
        withInv(invoiceId, (s, inv, now) => {
          if (!inv.draft) return;
          Object.assign(inv.draft, patch);
          if (!inv.draft.edited) {
            const actor = actorFor(s);
            inv.draft.edited = true;
            inv.draft.editedBy = actor.name;
            logAudit(s, inv.id, actor, 'Draft edited', `Edited by ${actor.name}`, now);
          }
        }),

      regenerateDraft: (invoiceId) =>
        withInv(invoiceId, (s, inv, now) => {
          if (!inv.cls?.draftEmail) return;
          inv.draft = { ...inv.cls.draftEmail, edited: false };
          logAudit(s, inv.id, actorFor(s), 'Draft reset to agent version', 'Edits discarded', now);
          pushToast(s, 'info', 'Draft reset', 'Restored the agent-drafted email');
        }),

      sendFollowUp: (threadId) =>
        set((s) => {
          const t = s.threads.find((x) => x.id === threadId);
          if (!t) return;
          const inv = s.invoices[t.invoiceId];
          const now = Date.now();
          const actor = actorFor(s);
          const first = t.counterpartName.split(' ')[0];
          const hours = Math.round((now - t.lastOutboundAt) / HOUR);
          t.messages.push({
            id: uid('msg'),
            direction: 'out',
            fromName: 'Accounts Payable · Northwind',
            fromEmail: AP_MAILBOX,
            toName: t.counterpartName,
            toEmail: t.counterpartEmail,
            ts: now,
            subject: `Follow-up: ${t.subject}`,
            body: `Dear ${first},\n\nFollowing up on our message from ${hours >= 48 ? `${Math.round(hours / 24)} days` : `${hours} hours`} ago about invoice ${inv.vendorRef} (${inv.id}). We are holding the invoice until this is resolved, which may affect your payment date.\n\nCould you please reply at your earliest convenience?\n\nKind regards,\nAccounts Payable\nNorthwind Manufacturing`,
            draftedByAgent: true,
            approvedBy: firstName(s),
            kind: 'followup',
          });
          t.status = 'Follow-up sent';
          t.lastOutboundAt = now;
          logAudit(s, inv.id, actor, 'Follow-up sent', `Drafted by Agent: no reply after ${hours}h (interval ${s.settings.followUpHours}h)`, now);
          addFeed(s, 'email', `${firstName(s)} sent follow-up to ${t.counterpartName} for ${inv.id}`, inv.id, actor.name, now);
          pushToast(s, 'success', `Follow-up sent to ${t.counterpartName}`, `${inv.id} · thread marked Follow-up sent`);
        }),

      simulateReply: (threadId) => runReply(threadId, 1400, ''),
      requesterReply: (threadId, note) => runReply(threadId, 250, note),
      updateSettings: (patch, label) =>
        set((s) => {
          const keys = (Object.keys(patch) as (keyof typeof patch)[]).filter((k) => s.settings[k] !== patch[k]);
          if (!keys.length) return;
          Object.assign(s.settings, patch);
          const now = Date.now();
          const byName = USERS[s.role].name;
          const r = reclassifyAll(s, byName, now);
          const rule = keys.some((k) => k.startsWith('priceTol') || k === 'qtyTolPct')
            ? 'tolerance'
            : keys.includes('dupSensitivity')
              ? 'sensitivity'
              : keys.includes('autonomy')
                ? 'autonomy setting'
                : keys.includes('followUpHours')
                  ? 'interval'
                  : 'threshold';
          const parts: string[] = [];
          parts.push(`${r.resolved} exception${r.resolved === 1 ? '' : 's'} resolved by the new ${rule}`);
          parts.push(`${r.newExceptions} new exception${r.newExceptions === 1 ? '' : 's'}`);
          if (r.updated) parts.push(`${r.updated} other update${r.updated === 1 ? '' : 's'}`);
          const total = Object.keys(s.invoices).length;
          logAudit(s, RULES_LOG_ID, actorFor(s), `Rule changed: ${label}`, `Re-classified ${total} invoices: ${r.evaluated} open re-evaluated, ${r.resolved} resolved, ${r.newExceptions} new exception${r.newExceptions === 1 ? '' : 's'}${r.changedIds.length ? ` (${r.changedIds.join(', ')})` : ''}`, now);
          pushToast(s, 'info', `${label} · re-classified ${total} invoices`, `${r.evaluated} open re-evaluated: ${parts.join(', ')}`);
          addFeed(s, 'rules', `${byName} changed ${label}: re-classified ${total} invoices (${r.resolved} resolved, ${r.newExceptions} new exception${r.newExceptions === 1 ? '' : 's'})`, undefined, byName, now);
          if (r.changedIds.length) notify(s, 'rules', 'Rules changed: invoices re-classified', `${label}: ${r.changedIds.slice(0, 4).join(', ')}${r.changedIds.length > 4 ? '…' : ''}`, '/queue', now);
        }),

      updateTemplate: (key, tpl) =>
        set((s) => {
          s.settings.templates[key] = tpl;
          const now = Date.now();
          let n = 0;
          for (const inv of Object.values(s.invoices)) {
            if (inv.draft && inv.draft.template === key && !inv.draft.edited && !inv.awaitingReply && !inv.humanLocked && inv.status !== 'Resolved' && inv.status !== 'Rejected') {
              runAgent(s, inv, now, { quiet: true });
              n++;
            }
          }
          logAudit(s, RULES_LOG_ID, actorFor(s), `Template updated: ${tpl.name}`, `${n} open draft${n === 1 ? '' : 's'} refreshed with the new wording`, now);
          addFeed(s, 'rules', `${USERS[s.role].name} updated the "${tpl.name}" template (${n} draft${n === 1 ? '' : 's'} refreshed)`, undefined, USERS[s.role].name, now);
          pushToast(s, 'success', 'Template saved', `${n} open draft${n === 1 ? '' : 's'} refreshed with the new wording`);
        }),

      addUploadedDocument: (res, type) => {
        let id = '';
        set((s) => {
          id = newDocRecord(s, res, actorFor(s), Date.now(), type).id;
        });
        return id;
      },

      confirmDocument: (docId, form) => {
        const st = get();
        if (st.role === 'requester') return { ok: false, error: 'Requesters cannot add documents', rechecked: [], summary: '' };
        let result: ConfirmResult = { ok: false, rechecked: [], summary: '' };
        const busy = !!st.processing && !st.processing.done;
        set((s) => {
          const now = Date.now();
          result = confirmDocumentDraft(s, docId, form, actorFor(s), now);
          if (!result.ok) {
            pushToast(s, 'error', 'Cannot confirm document', result.error);
            return;
          }
          if (result.invoiceId) {
            if (busy) {
              // Another invoice is mid-animation: run the agent straight away instead of animating.
              const inv = s.invoices[result.invoiceId];
              logAudit(s, inv.id, AGENT, `Extracted ${inv.lines.length} line item${inv.lines.length === 1 ? '' : 's'}`, `Fields confirmed from upload; confidence ${inv.extractionConfidence}%`, now + 1);
              runAgent(s, inv, now + 2);
              const st2 = inv.status as Invoice['status'];
              pushToast(s, st2 === 'Matched' ? 'success' : 'warning', `${inv.id}: ${st2 === 'Matched' ? (inv.approval === 'auto' ? 'auto-approved' : 'matched') : inv.exceptionType ?? st2}`, inv.cls?.diagnosis);
            } else {
              s.processing = { invoiceId: result.invoiceId, step: 0, done: false };
            }
          } else {
            const re = result.rechecked;
            const outcome = re.map((i) => `${i}: ${s.invoices[i].status === 'Matched' ? (s.invoices[i].approval === 'auto' ? 'matched · auto-approved' : 'matched') : s.invoices[i].exceptionType ?? s.invoices[i].status}`).join(' · ');
            pushToast(s, 'success', result.summary, re.length ? `Agent re-checked ${outcome}` : undefined);
          }
        });
        if (result.ok && result.invoiceId && !busy) {
          const inv = get().invoices[result.invoiceId];
          void runProcessing(result.invoiceId, get().epoch, `Fields read from ${form.type === 'invoice' ? 'the uploaded file' : 'upload'} and confirmed by ${USERS[get().role].first}; confidence ${inv.extractionConfidence}%`);
        }
        return result;
      },

      discardDocument: (docId, reason) =>
        set((s) => {
          const doc = s.documents.find((d) => d.id === docId);
          if (!doc || doc.status !== 'needs_review') return;
          doc.status = 'discarded';
          doc.note = reason || undefined;
          logAudit(s, doc.id, actorFor(s), 'Document discarded', reason || 'No reason given', Date.now());
          pushToast(s, 'info', `${doc.id} discarded`, doc.fileName);
        }),

      // Local mode cannot read files (the tests register read results with addUploadedDocument).
      uploadDocument: async () => {
        throw new Error('No backend connected: files are read by the backend');
      },
    };

    /** Local mode runs the store's own logic (applied before returning); remote mode sends the command. */
    const both =
      <A extends unknown[]>(local: (...a: A) => unknown, rem: (...a: A) => Promise<unknown>) =>
      async (...a: A): Promise<void> => {
        if (isRemote()) await rem(...a);
        else local(...a);
      };

    return {
      ...L,
      approve: both(L.approve, (id) => remote(() => v1.approve(id))),
      bulkApprove: both(L.bulkApprove, (ids) => remote(() => v1.bulkApprove(ids))),
      sendDraft: both(L.sendDraft, (id) => remote(() => v1.sendDraft(id))),
      escalate: both(L.escalate, (id, note) => remote(() => v1.escalate(id, note))),
      hold: both(L.hold, (id, reason) => remote(() => v1.hold(id, reason))),
      releaseHold: both(L.releaseHold, (id) => remote(() => v1.releaseHold(id))),
      reject: both(L.reject, (id, reason) => remote(() => v1.reject(id, reason))),
      override: both(L.override, (id, alt, reason) => remote(() => v1.override(id, alt, reason))),
      notDuplicate: both(L.notDuplicate, (id, reason) => remote(() => v1.notDuplicate(id, reason))),
      regenerateDraft: both(L.regenerateDraft, (id) => {
        pendingDrafts.delete(id);
        return remote(() => v1.regenerateDraft(id));
      }),
      sendFollowUp: both(L.sendFollowUp, (threadId) => remote(() => v1.followUp(threadId))),
      updateTemplate: both(L.updateTemplate, (key, tpl) => remote(() => v1.updateTemplate(key, tpl))),
      updateSettings: both(L.updateSettings, (patch, label) => {
        const st = get().settings;
        const changed = (Object.keys(patch) as (keyof typeof patch)[]).some((k) => st[k] !== patch[k]);
        if (!changed) return Promise.resolve();
        // Show the new value at once (a second click on a stepper builds on it); the re-classification comes back
        // from the backend with the reload.
        set((s) => {
          Object.assign(s.settings, patch);
        });
        return remote(() => v1.updateSettings(patch, label), { coalesce: true });
      }),
      discardDocument: both(L.discardDocument, (docId, reason) => remote(() => v1.discardDocument(docId, reason))),

      updateDraft: (invoiceId, patch) => {
        L.updateDraft(invoiceId, patch); // shown at once (the backend writes the same "Draft edited" audit entry)
        if (!isRemote()) return;
        const prev = pendingDrafts.get(invoiceId);
        if (prev) clearTimeout(prev.timer);
        const merged = { ...(prev?.patch ?? {}), ...(patch as Record<string, string>) };
        pendingDrafts.set(invoiceId, { patch: merged, timer: setTimeout(() => void flushDraft(invoiceId), 700) });
        syncFlags.pending = pendingDrafts.size + syncFlags.inflight;
        syncFlags.localRev++;
      },

      markThreadRead: (id) => {
        L.markThreadRead(id);
        if (isRemote()) void remote(() => v1.markThreadRead(id), { quiet: true, reload: false, ignore: [404] });
      },
      markNotificationRead: (id) => {
        L.markNotificationRead(id);
        if (isRemote()) void remote(() => v1.markNotificationRead(id) as Promise<void>, { quiet: true, reload: false, ignore: [404] });
      },
      markAllNotificationsRead: () => {
        L.markAllNotificationsRead();
        if (isRemote()) void remote(() => v1.markAllNotificationsRead() as Promise<void>, { quiet: true, reload: false });
      },

      setRole: (role) => {
        L.setRole(role);
        if (isRemote()) void remote(async () => undefined, { quiet: true });
      },

      reset: async () => {
        if (!isRemote()) return L.reset();
        try {
          const r = await v1.reset();
          const res = get().role === 'requester' ? null : await v1.workspace();
          if (res) get().hydrate(res.data, res.revision, { newEpoch: true });
          else await refreshNow();
          showNotice(r.notice);
        } catch (e) {
          set((s) => pushToast(s, 'error', 'Reset failed', `Backend not reachable (${(e as Error).message})`));
        }
      },

      processNewInvoice: async () => {
        if (!isRemote()) return L.processNewInvoice();
        const st = get();
        if (!st.loaded) return;
        if (st.processing && !st.processing.done) {
          get().toast('warning', 'Agent is busy', 'Wait for the current invoice to finish processing');
          return;
        }
        const epoch = st.epoch;
        const r = await remote(() => v1.newInvoice(), { quiet: true });
        if (r) await animateCard(r.invoice.invoice.id, epoch, r.notice);
      },

      completeSeedProcessing: (invoiceId) => {
        if (!isRemote()) return L.completeSeedProcessing(invoiceId);
        if (get().invoices[invoiceId]?.status !== 'Processing' || get().role === 'requester') return;
        void remote(() => v1.completeProcessing(invoiceId), { ignore: [409, 404] }); // another tab may have done it
      },

      uploadDocument: async (file, name, type) => {
        if (!isRemote()) return (await L.uploadDocument(file, name, type)) as string;
        const r = await v1.upload(file, name, type); // errors go to the Upload page, which shows them per file
        await refreshNow();
        return r.document.id;
      },

      confirmDocument: async (docId, form) => {
        if (!isRemote()) return L.confirmDocument(docId, form) as ConfirmResult;
        const epoch = get().epoch;
        const busy = !!get().processing && !get().processing!.done;
        const r = await remote(() => v1.confirmDocument(docId, form), { quiet: true });
        if (!r) return { ok: false, error: 'The backend refused the document', rechecked: [], summary: '' };
        const invoiceId = r.invoice?.invoice.id;
        if (invoiceId && !busy) void animateCard(invoiceId, epoch, r.notice);
        else showNotice(r.notice);
        return { ok: true, invoiceId, rechecked: r.rechecked, summary: r.summary };
      },
    };
  }),
);

setRoleSource(() => useStore.getState().role);

export const MIN_MS = MIN;
