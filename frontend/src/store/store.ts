import { create } from 'zustand';
import { immer } from 'zustand/middleware/immer';
import type { AppData, Speed } from './state';
import type { DocType, DraftEmail, EmailTemplate, Invoice, Message, Role, Settings, TemplateKey, Thread } from '../types';
import { buildLines, netDays, totals } from './invoiceMath';
import { emptyData, type PersistedData } from './persist';
import { api, syncFlags, v1 } from './api';
import type { CommandResult } from './api';
import { mConfirmDocument, mDiscardDocument, type DocForm } from './documents';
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
  /** Stores a file on the server, reads it, and adds it to the review list. Resolves to the document id. */
  uploadDocument: (blob: Blob, name: string, typeHint?: DocType) => Promise<string>;
  confirmDocument: (id: string, form: DocForm) => Promise<{ ok: boolean; invoiceId?: string }>;
  discardDocument: (id: string, reason: string) => void;
  completeSeedProcessing: (invoiceId: string) => void;

  approve: (invoiceId: string) => void;
  bulkApprove: (invoiceIds: string[]) => void;
  sendDraft: (invoiceId: string) => void;
  escalate: (invoiceId: string, note: string) => void;
  hold: (invoiceId: string, reason: string) => void;
  releaseHold: (invoiceId: string) => void;
  reject: (invoiceId: string, reason: string) => void;
  override: (invoiceId: string, alt: OverrideAlt, reason: string) => void;
  notDuplicate: (invoiceId: string, reason: string) => void;
  updateDraft: (invoiceId: string, patch: Partial<Pick<DraftEmail, 'to' | 'cc' | 'subject' | 'body'>>) => void;
  regenerateDraft: (invoiceId: string) => void;

  sendFollowUp: (threadId: string) => void;
  /** Server mode only: try again to deliver an email that failed to send. */
  retryDelivery: (threadId: string, messageId: string) => void;
  simulateReply: (threadId: string) => Promise<void>;
  /** Sophie (Requester view) answers a request herself; same agent processing as Simulate reply. */
  requesterReply: (threadId: string, note: string) => Promise<void>;

  updateSettings: (patch: Partial<Omit<Settings, 'templates'>>, label: string) => void;
  updateTemplate: (key: TemplateKey, tpl: EmailTemplate) => void;
}

export interface SyncState {
  /** True once the backend has answered (or a test has hydrated the store). */
  loaded: boolean;
  loadError: string | null;
  /** Version of the backend database this tab last saw or wrote. */
  serverVersion: number;
  syncStatus: 'idle' | 'saving' | 'error';
  /** True once connected to the backend: decisions then run on the server under the signed-in user's role. */
  serverMode: boolean;
}

export type Store = AppData & SyncState & Actions;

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

    async function runReply(threadId: string, delay: number, note: string) {
        const epoch = get().epoch;
        if (get().replyProcessing && get().replyProcessing!.phase !== 'done') return;
        set((s) => {
          s.replyProcessing = { threadId, phase: 'waiting', step: 0 };
        });
        await wait(delay);
        if (get().epoch !== epoch) return;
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

    const base: Store = {
      ...emptyData(),
      loaded: false,
      loadError: null,
      serverVersion: 0,
      syncStatus: 'idle',
      serverMode: false,

      hydrate: (data, version, opts = {}) => {
        syncFlags.applyingRemote = true;
        try {
          set((s) => {
            Object.assign(s, data);
            s.documents = data.documents ?? [];
            s.serverVersion = version;
            s.loaded = true;
            s.loadError = null;
            if (opts.newEpoch) {
              s.epoch += 1;
              s.processing = null;
              s.replyProcessing = null;
            }
          });
        } finally {
          syncFlags.applyingRemote = false;
        }
      },

      setRole: (role) =>
        set((s) => {
          s.role = role;
          pushToast(s, 'info', `Viewing as ${USERS[role].name}`, USERS[role].title);
        }),
      setSpeed: (speed) =>
        set((s) => {
          s.speed = speed;
        }),
      reset: async () => {
        try {
          const res = await api.reset();
          get().hydrate(res.data, res.version, { newEpoch: true });
          set((s) => {
            pushToast(s, 'success', 'Demo reset', 'The backend re-seeded the database: all invoices, threads and settings are back to the seed data');
          });
        } catch (e) {
          set((s) => {
            pushToast(s, 'error', 'Reset failed', `Backend not reachable (${(e as Error).message})`);
          });
        }
      },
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

      uploadDocument: async (blob, name, typeHint) => {
        const r = await v1.uploadDocument(blob, name, typeHint);
        const type: DocType = typeHint ?? r.extraction.detectedType ?? 'invoice';
        const me = USERS[get().role];
        set((s) => {
          s.documents.unshift({
            id: r.id,
            type,
            status: 'needs_review',
            fileName: r.fileName,
            mime: r.mime,
            size: r.size,
            sha256: r.sha256,
            uploadedBy: me.name,
            uploadedAt: Date.now(),
            extraction: r.extraction,
          });
          logAudit(s, r.id, userActor(s.role), 'Document uploaded', `${r.fileName}${r.duplicateOf ? ` · identical file already uploaded as ${r.duplicateOf}` : ''}`);
          if (r.duplicateOf) pushToast(s, 'warning', 'Duplicate file', `${r.fileName} is identical to ${r.duplicateOf}`);
        });
        return r.id;
      },

      confirmDocument: async (id, form) => {
        let res: { ok: boolean; invoiceId?: string } = { ok: false };
        set((s) => {
          res = mConfirmDocument(s, id, form, Date.now());
          if (!res.ok) pushToast(s, 'error', 'Could not confirm', 'Fix the issues listed under Checks');
        });
        return res;
      },

      discardDocument: (id, reason) =>
        set((s) => {
          mDiscardDocument(s, id, reason, Date.now());
          pushToast(s, 'info', 'Document discarded');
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
        for (let step = 1; step <= 4; step++) {
          await wait(600);
          if (get().epoch !== epoch) return;
          set((s) => {
            if (!s.processing) return;
            s.processing.step = step;
            if (step === 1) {
              const inv = s.invoices[id];
              inv.milestones.extracted = Date.now();
              logAudit(s, id, AGENT, `Extracted ${inv.lines.length} line items`, `OCR confidence ${inv.extractionConfidence}%; header fields, PO reference, totals and terms captured`);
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

      retryDelivery: () => undefined, // needs the backend (server mode)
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
    };

    // Server mode: every human decision is a REST command applied by the backend (real role, audited, versioned).
    // Without a backend (tests, the golden-data exporter) the local implementations above run unchanged.
    const runRemote = async (fn: () => Promise<CommandResult>) => {
      try {
        const r = await fn();
        get().hydrate(r.data, r.version);
        set((s) => {
          for (const t of r.toasts) pushToast(s, t.tone, t.title, t.message);
        });
      } catch (e) {
        set((s) => pushToast(s, 'error', 'That could not be done', (e as Error).message));
      }
    };
    // The server applies the reply and its outcome in one step; the UI keeps the same staged "processing" animation.
    const serverReply = async (threadId: string, delay: number, call: () => Promise<CommandResult>) => {
      const epoch = get().epoch;
      if (get().replyProcessing && get().replyProcessing!.phase !== 'done') return;
      set((s) => {
        s.replyProcessing = { threadId, phase: 'waiting', step: 0 };
      });
      await wait(delay);
      if (get().epoch !== epoch) return;
      try {
        const r = await call();
        get().hydrate(r.data, r.version);
        set((s) => {
          for (const t of r.toasts) pushToast(s, t.tone, t.title, t.message);
          if (s.replyProcessing) s.replyProcessing.phase = 'processing';
        });
      } catch (e) {
        set((s) => {
          s.replyProcessing = null;
          pushToast(s, 'error', 'That could not be done', (e as Error).message);
        });
        return;
      }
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
      await wait(2400);
      if (get().epoch !== epoch) return;
      set((s) => {
        if (s.replyProcessing?.threadId === threadId) s.replyProcessing = null;
      });
    };
    const draftQueue: Record<string, Partial<Pick<DraftEmail, 'to' | 'cc' | 'subject' | 'body'>>> = {};
    const draftTimers: Record<string, ReturnType<typeof setTimeout>> = {};
    const viaServer = <K extends keyof Actions>(k: K, remote: Actions[K]): Actions[K] =>
      ((...a: unknown[]) => ((get().serverMode ? remote : base[k]) as (...x: unknown[]) => unknown)(...a)) as Actions[K];
    const decide = (id: string, body: Parameters<typeof api.invoiceAction>[1]) => void runRemote(() => api.invoiceAction(id, body));

    return {
      ...base,
      approve: viaServer('approve', (id) => decide(id, { action: 'approve' })),
      bulkApprove: viaServer('bulkApprove', (ids) => void runRemote(() => api.bulkApprove(ids))),
      sendDraft: viaServer('sendDraft', (id) => decide(id, { action: 'send' })),
      escalate: viaServer('escalate', (id, note) => decide(id, { action: 'escalate', note })),
      hold: viaServer('hold', (id, reason) => decide(id, { action: 'hold', reason })),
      releaseHold: viaServer('releaseHold', (id) => decide(id, { action: 'release' })),
      reject: viaServer('reject', (id, reason) => decide(id, { action: 'reject', reason })),
      override: viaServer('override', (id, alt, reason) => decide(id, { action: 'override', alt, reason })),
      notDuplicate: viaServer('notDuplicate', (id, reason) => decide(id, { action: 'not_duplicate', reason })),
      uploadDocument: viaServer('uploadDocument', async (blob, name, typeHint) => {
        const r = await v1.uploadDocument(blob, name, typeHint);
        if (r.data && r.version !== undefined) {
          get().hydrate(r.data, r.version);
          set((s) => {
            for (const t of r.toasts ?? []) pushToast(s, t.tone, t.title, t.message);
          });
        }
        return r.id;
      }),
      confirmDocument: viaServer('confirmDocument', async (id, form) => {
        try {
          const r = await api.confirmDocument(id, { ...form, lines: form.lines.map((l) => ({ description: l.description, qty: Number(l.qty) || 0, unitPrice: Number(l.unitPrice) || 0 })) });
          get().hydrate(r.data, r.version);
          set((s) => {
            for (const t of r.toasts) pushToast(s, t.tone, t.title, t.message);
          });
          return { ok: r.ok, invoiceId: r.invoiceId };
        } catch (e) {
          set((s) => pushToast(s, 'error', 'Could not confirm', (e as Error).message));
          return { ok: false };
        }
      }),
      discardDocument: viaServer('discardDocument', (id, reason) => void runRemote(() => api.discardDocument(id, reason))),
      processNewInvoice: viaServer('processNewInvoice', async () => {
        const st = get();
        if (!st.loaded) return;
        if (st.processing && !st.processing.done) {
          get().toast('warning', 'Agent is busy', 'Wait for the current invoice to finish processing');
          return;
        }
        const epoch = st.epoch;
        let id: string;
        try {
          const r = await api.demoInvoice();
          id = r.invoiceId;
          get().hydrate(r.data, r.version);
        } catch (e) {
          get().toast('error', 'That could not be done', (e as Error).message);
          return;
        }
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
        try {
          const r = await api.processInvoice(id);
          get().hydrate(r.data, r.version);
          set((s) => {
            for (const t of r.toasts) pushToast(s, t.tone, t.title, t.message);
            s.processing = { invoiceId: id, step: 4, done: true, result: r.result, tone: r.tone };
          });
        } catch (e) {
          set((s) => {
            s.processing = null;
            pushToast(s, 'error', 'That could not be done', (e as Error).message);
          });
          return;
        }
        setTimeout(() => {
          const p = get().processing;
          if (p && p.invoiceId === id && p.done && get().epoch === epoch) get().dismissProcessing();
        }, 6000);
      }),
      markThreadRead: (id) => {
        base.markThreadRead(id);
        if (get().serverMode) void api.markThreadRead(id).then((r) => set((s) => void (s.serverVersion = r.version))).catch(() => undefined);
      },
      markNotificationRead: (id) => {
        base.markNotificationRead(id);
        if (get().serverMode) void api.markNotificationsRead([id]).then((r) => set((s) => void (s.serverVersion = r.version))).catch(() => undefined);
      },
      markAllNotificationsRead: () => {
        base.markAllNotificationsRead();
        if (get().serverMode) void api.markNotificationsRead().then((r) => set((s) => void (s.serverVersion = r.version))).catch(() => undefined);
      },
      // Typing in a draft stays instant; the server gets the accumulated edit shortly after the last keystroke.
      updateDraft: (id, patch) => {
        base.updateDraft(id, patch);
        if (!get().serverMode) return;
        if (!draftQueue[id]) syncFlags.pendingWrites++;
        draftQueue[id] = { ...draftQueue[id], ...patch };
        clearTimeout(draftTimers[id]);
        draftTimers[id] = setTimeout(() => {
          const body = draftQueue[id];
          delete draftQueue[id];
          void api
            .patchDraft(id, body as Record<string, string>)
            .then((r) => set((s) => void (s.serverVersion = r.version)))
            .catch((e: Error) => get().toast('error', 'Draft not saved', e.message))
            .finally(() => void (syncFlags.pendingWrites = Math.max(0, syncFlags.pendingWrites - 1)));
        }, 600);
      },
      sendFollowUp: viaServer('sendFollowUp', (threadId) => void runRemote(() => api.followUp(threadId))),
      retryDelivery: (threadId, messageId) => void runRemote(() => api.retryDelivery(threadId, messageId)),
      simulateReply: viaServer('simulateReply', (threadId) => serverReply(threadId, 1400, () => api.simulatedReply(threadId))),
      requesterReply: viaServer('requesterReply', (threadId, note) => serverReply(threadId, 250, () => api.requesterReply(threadId, note))),
      regenerateDraft: viaServer('regenerateDraft', (id) => void runRemote(() => api.resetDraft(id))),
      updateSettings: viaServer('updateSettings', (patch, label) => void runRemote(() => api.putSettings({ ...patch, label }))),
      updateTemplate: viaServer('updateTemplate', (key, tpl) => void runRemote(() => api.putTemplate(key, tpl))),
    };
  }),
);

export const MIN_MS = MIN;
