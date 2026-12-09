import { useEffect, useMemo, useState } from 'react';
import { CheckCircle2, Eye, Inbox, Mail, PackageCheck, Send } from 'lucide-react';
import { useStore } from '../store/store';
import { Badge, Button, Card, EmptyState, Glow, MonoLabel, cx, useNow, type Tone } from '../components/ui';
import { StepList } from '../components/Overlays';
import { EmailCard, REPLY_STEPS } from './Communications';
import { USERS } from '../data/people';
import { fmtDate, fmtNum, fmtRelative } from '../agent/format';
import { isRemote } from '../store/api';
import type { RequesterRequest } from '../types';

const ME = USERS.requester.name;

function defaultReply(kind: 'grn' | 'po') {
  return kind === 'grn'
    ? 'Yes, confirmed: everything on this order arrived in full and in good condition. Please go ahead and post the receipt.'
    : 'The PO has now been raised and approved. The work was completed and I have signed it off as received.';
}

const lastTs = (r: RequesterRequest) => r.thread.messages[r.thread.messages.length - 1].ts;

/**
 * The requester's requests. Remote mode: as the backend gives them (GET /my-requests, never prices). Local mode
 * (tests): built the same way from the store.
 */
function useMyRequests(): RequesterRequest[] {
  const fromServer = useStore((s) => s.myRequests);
  const threads = useStore((s) => s.threads);
  const invoices = useStore((s) => s.invoices);
  const vendors = useStore((s) => s.vendors);
  return useMemo(() => {
    const list: RequesterRequest[] = isRemote()
      ? [...fromServer]
      : threads
          .filter((t) => t.counterpartType === 'requester' && t.counterpartName === ME && invoices[t.invoiceId])
          .map((t) => {
            const inv = invoices[t.invoiceId];
            return {
              thread: t,
              invoiceId: inv.id,
              vendorName: vendors[inv.vendorId].name,
              vendorRef: inv.vendorRef,
              invoiceDate: inv.invoiceDate,
              poNo: inv.poNo,
              kind: inv.exceptionType === 'Missing PO' ? 'po' : 'grn',
              status: inv.awaitingReply ? 'Action needed' : 'Answered',
              needsAnswer: inv.awaitingReply && t.status !== 'Closed',
              items: inv.lines.map((l) => ({ description: l.description, qty: l.qty })),
            };
          });
    return list.sort((a, b) => lastTs(b) - lastTs(a));
  }, [fromServer, threads, invoices, vendors]);
}

export function RequesterInbox() {
  const mine = useMyRequests();
  const rp = useStore((s) => s.replyProcessing);
  const requesterReply = useStore((s) => s.requesterReply);
  const setRole = useStore((s) => s.setRole);
  const now = useNow(30_000);

  const [selectedId, setSelectedId] = useState<string | undefined>(mine[0]?.thread.id);
  const req: RequesterRequest | undefined = mine.find((r) => r.thread.id === selectedId) ?? mine[0];
  const selected = req?.thread;
  const kind: 'grn' | 'po' = req?.kind ?? 'grn';
  const needsAnswer = !!req?.needsAnswer;
  const [reply, setReply] = useState(defaultReply(kind));
  useEffect(() => setReply(defaultReply(kind)), [selected?.id, kind]);

  const processingHere = rp && selected && rp.threadId === selected.id;
  const busy = !!rp && rp.phase !== 'done';
  const statusOf = (r: RequesterRequest): { tone: Tone; label: string } =>
    r.status === 'Action needed' ? { tone: 'amber', label: 'Action needed' } : { tone: 'green', label: 'Answered' };

  return (
    <div className="pb-10">
      <section className="glow-wrap relative overflow-hidden border-b border-line/60 px-8 pb-7 pt-8">
        <Glow intensity={0.7} />
        <MonoLabel>Requester mailbox · view only</MonoLabel>
        <h1 className="mt-2 text-[32px] font-extrabold leading-tight">
          Hi {USERS.requester.first}, here is what <span className="text-primary">Accounts Payable</span> needs from you
        </h1>
        <p className="mt-2 max-w-[720px] text-[14px] leading-relaxed text-muted">
          The AP agent asks you to confirm deliveries for orders you requested, so suppliers get paid on time. You can only read and answer these requests. Approvals stay with the AP team.
        </p>
      </section>

      <div className="px-8 pt-6">
        {mine.length === 0 ? (
          <div className="card overflow-hidden">
            <EmptyState
              icon={<Inbox size={20} />}
              title="No requests from Accounts Payable right now"
              body="Requests appear here when the AP team sends one. Demo tip: as Priya, open INV-2209 (Nordic Office Supplies, missing GRN) and click Approve & Send, then switch back to Sophie."
              action={
                <Button variant="primary" onClick={() => setRole('clerk')}>
                  Switch to Priya (AP Clerk)
                </Button>
              }
            />
          </div>
        ) : (
          <div className="grid grid-cols-[320px_minmax(0,1fr)] gap-4">
            <section className="card overflow-hidden self-start">
              <div className="border-b border-line px-4 py-3">
                <MonoLabel>Requests · {mine.length}</MonoLabel>
              </div>
              {mine.map((r) => {
                const t = r.thread;
                const st = statusOf(r);
                const active = selected?.id === t.id;
                return (
                  <button
                    type="button"
                    key={t.id}
                    onClick={() => setSelectedId(t.id)}
                    className={cx('relative block w-full border-b border-line px-4 py-3 text-left transition-colors last:border-b-0', active ? 'bg-primary-soft/60' : 'hover:bg-subtle')}
                  >
                    {active && <span className="absolute left-0 top-0 h-full w-[3px] bg-primary" />}
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-[13.5px] font-semibold text-ink">{r.vendorName}</span>
                      <span className="shrink-0 font-mono text-[10.5px] text-label">{fmtRelative(t.messages[t.messages.length - 1].ts, now)}</span>
                    </div>
                    <div className="mt-0.5 truncate text-[12.5px] text-body">{t.subject}</div>
                    <div className="mt-1.5">
                      <Badge tone={st.tone}>{st.label}</Badge>
                    </div>
                  </button>
                );
              })}
            </section>

            {selected && req && (
              <div className="space-y-4">
                <Card
                  label={`Order details · ${req.poNo ?? 'no PO yet'}`}
                  title={
                    <span className="flex items-center gap-2">
                      <PackageCheck size={16} className="text-primary" /> {req.vendorName}
                    </span>
                  }
                  action={<Badge tone={needsAnswer ? 'amber' : 'green'}>{needsAnswer ? 'Your confirmation is needed' : 'Answered · thank you'}</Badge>}
                >
                  <div className="overflow-hidden rounded-ctl border border-line">
                    <table className="w-full border-collapse text-[13px]">
                      <thead>
                        <tr>
                          <th className="th">Item</th>
                          <th className="th text-right">Qty ordered</th>
                        </tr>
                      </thead>
                      <tbody>
                        {req.items.map((l, k) => (
                          <tr key={k}>
                            <td className="td">{l.description}</td>
                            <td className="td text-right font-mono">{fmtNum(l.qty)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <p className="mt-2 text-[12px] text-muted">
                    Supplier invoice {req.vendorRef} dated {fmtDate(req.invoiceDate)}. Line prices are hidden in the requester view.
                  </p>
                </Card>

                <div className="flex items-center gap-2 rounded-ctl border border-dashed border-line-strong bg-surface px-3 py-2 text-[12px] text-muted">
                  <Eye size={14} className="shrink-0 text-primary" />
                  <span>View only: you can read this conversation and reply to Accounts Payable. You cannot approve or pay invoices.</span>
                </div>

                <div className="space-y-3">
                  {selected.messages.map((m) => (
                    <EmailCard key={m.id} m={m} thread={selected} />
                  ))}
                </div>

                {processingHere && rp ? (
                  <div className="rounded-card border border-primary-soft-border bg-surface p-4 shadow-card anim-slide-up">
                    <div className="mb-2 flex items-center gap-2">
                      <span className={cx('flex h-7 w-7 items-center justify-center rounded-lg', rp.phase === 'done' ? 'bg-ok-bg text-ok-fg' : 'bg-primary-soft text-primary')}>
                        {rp.phase === 'done' ? <CheckCircle2 size={15} /> : <Mail size={15} />}
                      </span>
                      <span className="text-[13px] font-semibold text-ink">
                        {rp.phase === 'waiting' ? 'Sending your reply…' : rp.phase === 'processing' ? 'Reply sent. The AP agent is processing it' : 'Done: Accounts Payable has what it needs. Thank you!'}
                      </span>
                    </div>
                    {rp.phase !== 'waiting' && <StepList steps={REPLY_STEPS} current={rp.step} done={rp.phase === 'done'} />}
                  </div>
                ) : needsAnswer ? (
                  <Card label="Your reply" title={kind === 'grn' ? 'Confirm the delivery' : 'Send the PO details'}>
                    <textarea className="input h-24 resize-none py-2 leading-relaxed" value={reply} onChange={(e) => setReply(e.target.value)} aria-label="Reply" />
                    <div className="mt-3 flex items-center justify-between gap-3">
                      <span className="text-[12px] text-muted">
                        Goes to <span className="font-mono">ap@northwind-mfg.com</span>. The agent reads it and updates the invoice automatically.
                      </span>
                      <Button variant="primary" icon={kind === 'grn' ? <CheckCircle2 size={15} /> : <Send size={15} />} disabled={busy || !reply.trim()} onClick={() => void requesterReply(selected.id, reply)}>
                        {kind === 'grn' ? 'Confirm delivery' : 'Send reply'}
                      </Button>
                    </div>
                  </Card>
                ) : (
                  <div className="flex items-center gap-2 rounded-ctl border border-[#BFE6CF] bg-ok-bg px-4 py-2.5 text-[13px] text-ok-fg">
                    <CheckCircle2 size={15} />
                    <span>Nothing else needed from you on this request.</span>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
