/**
 * Dashboard "Ask about an invoice" assistant.
 *
 * Deliberately deterministic (see design doc: the LLM interprets/explains, Python-style rules own state):
 * every answer is read straight from the Invoice Inbox data (invoices, threads, audit trail), so it can
 * never invent a status. A real LLM gateway could later rephrase these facts, not replace them.
 */
import type { AppData } from '../store/state';
import type { Invoice, Message, Thread } from '../types';
import { fmtMoney, fmtRelative } from './format';
import { isOpen } from './engine';

export interface ChatFact {
  label: string;
  value: string;
  tone?: 'ok' | 'warn' | 'bad';
}
export interface ChatUpdate {
  who: string;
  kind: 'Buyer' | 'Supplier' | 'AP';
  when: number;
  text: string;
}
export interface ChatAnswer {
  text: string;
  invoiceId?: string;
  facts?: ChatFact[];
  updates?: ChatUpdate[];
  updatesTitle?: string;
  suggestions?: string[];
}

const clip = (s: string, n = 220) => {
  const t = s.replace(/\s+/g, ' ').trim();
  return t.length > n ? `${t.slice(0, n - 1)}…` : t;
};

/** Finds an invoice from "INV-2207", "inv 2207", "2207", a PO number or a vendor invoice reference. */
export function findInvoice(q: string, invoices: Record<string, Invoice>): Invoice | null {
  const all = Object.values(invoices);
  const inv = q.match(/\bINV[-\s_]?(\d{3,})\b/i);
  if (inv) return invoices[`INV-${inv[1]}`] ?? null;
  const po = q.match(/\bPO[-\s_]?(\d{3,})\b/i);
  if (po) return all.find((i) => i.poNo === `PO-${po[1]}`) ?? null;
  const bare = q.match(/\b(\d{4,})\b/);
  if (bare) {
    const hit = invoices[`INV-${bare[1]}`] ?? all.find((i) => i.vendorRef.toLowerCase().includes(bare[1]));
    if (hit) return hit;
  }
  const ref = all.find((i) => i.vendorRef && q.toLowerCase().includes(i.vendorRef.toLowerCase()));
  return ref ?? null;
}

function statusLine(inv: Invoice): ChatFact {
  switch (inv.status) {
    case 'Matched':
      return { label: 'Status', value: inv.approval ? `Matched · approved (${inv.approval === 'auto' ? 'automatically' : `by ${inv.approvedBy ?? inv.approval}`})` : 'Matched · ready for approval', tone: 'ok' };
    case 'Resolved':
      return { label: 'Status', value: 'Resolved', tone: 'ok' };
    case 'Rejected':
      return { label: 'Status', value: 'Rejected', tone: 'bad' };
    case 'On hold':
      return { label: 'Status', value: `On hold${inv.holdReason ? ` · ${inv.holdReason}` : ''}`, tone: 'warn' };
    case 'Exception':
      return { label: 'Status', value: `Exception · ${inv.exceptionType ?? 'needs review'}${inv.escalated ? ' · escalated to manager' : ''}`, tone: 'warn' };
    default:
      return { label: 'Status', value: 'Processing' };
  }
}

function buyerUpdates(inv: Invoice, threads: Thread[], audit: AppData['audit']): ChatUpdate[] {
  const out: ChatUpdate[] = [];
  for (const t of threads.filter((x) => x.invoiceId === inv.id)) {
    for (const m of t.messages as Message[]) {
      if (m.direction === 'in') out.push({ who: m.fromName, kind: t.counterpartType === 'requester' ? 'Buyer' : 'Supplier', when: m.ts, text: clip(m.body) });
      else if (t.counterpartType === 'requester') out.push({ who: 'AP → ' + m.toName, kind: 'AP', when: m.ts, text: `Asked: ${clip(m.subject, 120)}` });
    }
  }
  for (const a of audit.filter((x) => x.invoiceId === inv.id && x.role === 'Requester')) out.push({ who: a.actor, kind: 'Buyer', when: a.timestamp, text: clip(`${a.action}${a.reason ? ` — ${a.reason}` : ''}`) });
  return out.sort((a, b) => b.when - a.when);
}

export function answerQuestion(q: string, s: Pick<AppData, 'invoices' | 'threads' | 'audit' | 'vendors'>, now: number = Date.now()): ChatAnswer {
  const text = q.trim();
  const inv = findInvoice(text, s.invoices);

  if (inv) {
    const vendor = s.vendors[inv.vendorId]?.name ?? inv.vendorId;
    const updates = buyerUpdates(inv, s.threads, s.audit);
    const buyer = updates.filter((u) => u.kind === 'Buyer');
    const wantsBuyer = /buyer|requester|reply|replied|update|response|said|confirm/i.test(text);
    const facts: ChatFact[] = [
      statusLine(inv),
      { label: 'Supplier', value: `${vendor} · ${inv.vendorRef}` },
      { label: 'Amount', value: fmtMoney(inv.total, inv.currency) },
      { label: 'PO', value: inv.poNo ?? 'None found', tone: inv.poNo ? undefined : 'bad' },
    ];
    if (inv.cls?.diagnosis && inv.status !== 'Matched') facts.push({ label: 'Agent diagnosis', value: clip(inv.cls.diagnosis, 260) });
    if (inv.cls?.recommendedAction && isOpen(inv)) facts.push({ label: 'Next step', value: inv.cls.recommendedAction });
    if (inv.awaitingReply) facts.push({ label: 'Waiting on', value: 'A reply to the email AP sent', tone: 'warn' });
    if (inv.resolution) facts.push({ label: 'Resolution', value: inv.resolution, tone: 'ok' });

    const heading = buyer.length
      ? `${inv.id}: the buyer has updated this invoice ${fmtRelative(buyer[0].when, now)}.`
      : wantsBuyer
        ? `${inv.id}: no buyer update has been recorded yet.`
        : `Here is where ${inv.id} stands.`;
    return {
      text: heading,
      invoiceId: inv.id,
      facts,
      updates: updates.slice(0, 4),
      updatesTitle: updates.length ? 'Latest updates from the Invoice Inbox' : undefined,
      suggestions: [`Open ${inv.id}`],
    };
  }

  if (/\b(INV|PO)[-\s_]?\d+|\b\d{4,}\b/i.test(text)) {
    return { text: 'I could not find that invoice in the Invoice Inbox. Check the number (for example INV-2207) or try a PO number.', suggestions: ['Which invoices are open?'] };
  }

  const all = Object.values(s.invoices);
  if (/open|exception|pending|need|attention|queue/i.test(text)) {
    const open = all.filter(isOpen).sort((a, b) => b.receivedAt - a.receivedAt);
    return {
      text: open.length ? `${open.length} invoice${open.length === 1 ? ' is' : 's are'} open. Ask about any of them by number:` : 'No invoices are open right now.',
      facts: open.slice(0, 6).map((i) => ({ label: i.id, value: `${s.vendors[i.vendorId]?.name ?? ''} · ${i.exceptionType ?? i.status}`, tone: 'warn' as const })),
    };
  }
  if (/awaiting|waiting|reply|replied/i.test(text)) {
    const w = all.filter((i) => i.awaitingReply);
    return { text: w.length ? `${w.length} invoice${w.length === 1 ? ' is' : 's are'} waiting for a reply.` : 'Nothing is waiting for a reply.', facts: w.slice(0, 6).map((i) => ({ label: i.id, value: s.vendors[i.vendorId]?.name ?? '' })) };
  }
  return { text: 'Give me an invoice number (like INV-2207) or a PO number and I will tell you its status and any updates from the buyer.', suggestions: ['Which invoices are open?', 'Which invoices are awaiting a reply?'] };
}
