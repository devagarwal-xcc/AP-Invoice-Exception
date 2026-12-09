import { useEffect, useMemo, useState } from 'react';
import { ArrowUpRight, Bot, CheckCircle2, Eye, Inbox, Mail, MailOpen, Send, Wand2 } from 'lucide-react';
import { useStore } from '../store/store';
import { navigate } from '../router';
import { Badge, Button, EmptyState, MonoLabel, StatusBadge, Tooltip, cx, useNow, type Tone } from '../components/ui';
import { StepList } from '../components/Overlays';
import { HOUR, fmtDateTime, fmtRelative, fmtMoney } from '../agent/format';
import { PEOPLE } from '../data/people';
import type { Message, Thread, ThreadStatus } from '../types';

const STATUS_TONE: Record<ThreadStatus, Tone> = { 'Awaiting reply': 'amber', Replied: 'green', 'Follow-up sent': 'blue', Closed: 'grey' };
const FILTERS: (ThreadStatus | 'All')[] = ['All', 'Awaiting reply', 'Replied', 'Follow-up sent', 'Closed'];
export const REPLY_STEPS = ['Reading reply', 'Extracting commitment', 'Updating records', 'Re-running 3-way match'];

const lastTs = (t: Thread) => t.messages[t.messages.length - 1]?.ts ?? 0;

export function EmailCard({ m, thread }: { m: Message; thread: Thread }) {
  const isIn = m.direction === 'in';
  const retry = useStore((s) => s.retryDelivery);
  const delivery = m.delivery;
  const requester = thread.counterpartType === 'requester';
  return (
    <article className={cx('rounded-card border bg-surface shadow-card anim-slide-up', isIn ? (requester ? 'border-dashed border-[#BFE6CF]' : 'border-line') : 'border-line')}>
      <header className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="flex min-w-0 items-start gap-3">
          <span className={cx('flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-[12px] font-semibold', isIn ? 'bg-neutral-bg text-neutral-fg' : 'bg-primary text-white')}>
            {isIn ? m.fromName.split(' ').map((p) => p[0]).slice(0, 2).join('') : 'AP'}
          </span>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[13.5px] font-semibold text-ink">{m.fromName}</span>
              <span className="font-mono text-[11px] text-label">&lt;{m.fromEmail}&gt;</span>
              {m.draftedByAgent && (
                <span className="inline-flex items-center gap-1 rounded-full bg-primary-soft px-2 py-0.5 font-mono text-[10px] text-primary">
                  <Bot size={10} /> Drafted by Agent · Approved by {m.approvedBy}
                </span>
              )}
              {isIn && requester && (
                <span className="inline-flex items-center gap-1 rounded-full bg-ok-bg px-2 py-0.5 font-mono text-[10px] text-ok-fg">
                  <Eye size={10} /> Requester · view only
                </span>
              )}
              {m.kind === 'followup' && <Badge tone="blue" dot={false}>Follow-up</Badge>}
              {delivery?.status === 'queued' && <Badge tone="blue" dot={false}>Sending…</Badge>}
              {delivery?.status === 'failed' && (
                <span className="inline-flex items-center gap-2 rounded-full bg-bad-bg px-2 py-0.5 font-mono text-[10px] text-bad-fg">
                  Not sent · {delivery.error ?? 'delivery failed'}
                  <button type="button" className="font-semibold underline" onClick={() => retry(thread.id, m.id)}>Retry</button>
                </span>
              )}
            </div>
            <div className="mt-0.5 text-[12px] text-muted">
              to {m.toName} &lt;{m.toEmail}&gt;
              {m.cc ? ` · cc ${m.cc}` : ''}
            </div>
          </div>
        </div>
        <span className="shrink-0 font-mono text-[11px] text-label">{fmtDateTime(m.ts)}</span>
      </header>
      <div className="px-4 py-3">
        <div className="text-[13.5px] font-semibold text-ink">{m.subject}</div>
        <div className="mt-2 whitespace-pre-wrap text-[13px] leading-relaxed text-body">{m.body}</div>
      </div>
    </article>
  );
}

export function Communications({ threadId }: { threadId?: string }) {
  const threads = useStore((s) => s.threads);
  const invoices = useStore((s) => s.invoices);
  const vendors = useStore((s) => s.vendors);
  const settings = useStore((s) => s.settings);
  const rp = useStore((s) => s.replyProcessing);
  const markRead = useStore((s) => s.markThreadRead);
  const simulateReply = useStore((s) => s.simulateReply);
  const sendFollowUp = useStore((s) => s.sendFollowUp);
  const now = useNow(20_000);
  const [filter, setFilter] = useState<ThreadStatus | 'All'>('All');

  const sorted = useMemo(() => [...threads].sort((a, b) => lastTs(b) - lastTs(a)), [threads]);
  const visible = sorted.filter((t) => filter === 'All' || t.status === filter);
  const groups = useMemo(() => {
    const g: { invoiceId: string; threads: Thread[] }[] = [];
    for (const t of visible) {
      let e = g.find((x) => x.invoiceId === t.invoiceId);
      if (!e) {
        e = { invoiceId: t.invoiceId, threads: [] };
        g.push(e);
      }
      e.threads.push(t);
    }
    return g;
  }, [visible]);

  const selected = threads.find((t) => t.id === threadId) ?? sorted[0];

  useEffect(() => {
    if (selected?.unread) markRead(selected.id);
  }, [selected?.id, selected?.unread, markRead]);

  const counts = Object.fromEntries(FILTERS.map((f) => [f, f === 'All' ? threads.length : threads.filter((t) => t.status === f).length]));

  const inv = selected ? invoices[selected.invoiceId] : undefined;
  const vendor = inv ? vendors[inv.vendorId] : undefined;
  const canSimulate = !!inv && inv.awaitingReply && selected!.status !== 'Closed';
  const sinceOut = selected ? now - selected.lastOutboundAt : 0;
  const followDue = canSimulate && sinceOut > settings.followUpHours * HOUR;
  const busy = rp && rp.phase !== 'done';
  const processingHere = rp && selected && rp.threadId === selected.id;

  return (
    <div className="flex h-[calc(100vh-64px)] flex-col px-8 pb-6 pt-7">
      <div className="flex items-end justify-between">
        <div>
          <MonoLabel>Communications</MonoLabel>
          <h1 className="mt-1 text-[28px] font-extrabold">Supplier &amp; requester threads</h1>
          <p className="mt-1 text-[13.5px] text-muted">Every email the agent drafted and a human approved, grouped by invoice. Replies are processed by the agent automatically.</p>
        </div>
      </div>

      <div className="mt-5 grid min-h-0 flex-1 grid-cols-[370px_1fr] gap-4">
        {/* Thread list */}
        <section className="card flex min-h-0 flex-col overflow-hidden">
          <div className="flex flex-wrap gap-1 border-b border-line p-2">
            {FILTERS.map((f) => (
              <button
                type="button"
                key={f}
                onClick={() => setFilter(f)}
                className={cx('rounded-full px-2.5 py-1 text-[12px] font-medium transition-colors', filter === f ? 'bg-primary-soft text-primary' : 'text-muted hover:bg-subtle hover:text-ink')}
              >
                {f} <span className="font-mono text-[10.5px] opacity-70">{counts[f]}</span>
              </button>
            ))}
          </div>
          <div className="thin-scroll flex-1 overflow-y-auto">
            {groups.map((g) => {
              const i = invoices[g.invoiceId];
              return (
                <div key={g.invoiceId}>
                  <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-subtle/95 px-4 py-1.5 backdrop-blur">
                    <span className="font-mono text-[11px] font-semibold text-ink">{g.invoiceId}</span>
                    <span className="truncate pl-2 text-[11.5px] text-muted">{vendors[i.vendorId].name}</span>
                  </div>
                  {g.threads.map((t) => {
                    const last = t.messages[t.messages.length - 1];
                    const active = selected?.id === t.id;
                    return (
                      <button
                        type="button"
                        key={t.id}
                        onClick={() => navigate(`/communications/${t.id}`)}
                        className={cx('relative block w-full border-b border-line px-4 py-3 text-left transition-colors', active ? 'bg-primary-soft/60' : 'hover:bg-subtle')}
                      >
                        {active && <span className="absolute left-0 top-0 h-full w-[3px] bg-primary" />}
                        <div className="flex items-center justify-between gap-2">
                          <span className={cx('flex items-center gap-1.5 truncate text-[13.5px]', t.unread ? 'font-bold text-ink' : 'font-semibold text-ink')}>
                            {t.unread && <span className="h-2 w-2 shrink-0 rounded-full bg-primary" />}
                            {t.counterpartName}
                            {t.counterpartType === 'requester' && <span className="font-mono text-[10px] font-normal text-label">REQUESTER</span>}
                          </span>
                          <span className="shrink-0 font-mono text-[10.5px] text-label">{fmtRelative(lastTs(t), now)}</span>
                        </div>
                        <div className="mt-0.5 truncate text-[12.5px] text-body">{t.subject}</div>
                        <div className="mt-0.5 truncate text-[12px] text-muted">
                          {last.direction === 'in' ? '' : 'You: '}
                          {last.body.replace(/\s+/g, ' ').slice(0, 90)}
                        </div>
                        <div className="mt-1.5">
                          <Badge tone={STATUS_TONE[t.status]}>{t.status}</Badge>
                        </div>
                      </button>
                    );
                  })}
                </div>
              );
            })}
            {groups.length === 0 && <div className="px-4 py-10 text-center text-[13px] text-muted">No threads with this status.</div>}
          </div>
        </section>

        {/* Thread view */}
        <section className="card flex min-h-0 flex-col overflow-hidden">
          {!selected || !inv || !vendor ? (
            <EmptyState icon={<Inbox size={20} />} title="No conversations yet" body="Approve a drafted email from the Exception Queue and the thread will appear here." action={<Button onClick={() => navigate('/queue')}>Open Exception Queue</Button>} />
          ) : (
            <>
              <header className="border-b border-line px-5 py-4">
                <div className="flex items-start justify-between gap-4">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={STATUS_TONE[selected.status]}>{selected.status}</Badge>
                      <button type="button" onClick={() => navigate(`/invoice/${inv.id}`)} className="chip-mono hover:border-primary">
                        {inv.id} <ArrowUpRight size={11} className="ml-0.5" />
                      </button>
                      <StatusBadge inv={inv} />
                    </div>
                    <h2 className="mt-2 truncate text-[17px] font-bold">{selected.subject}</h2>
                    <div className="mt-0.5 text-[12.5px] text-muted">
                      With {selected.counterpartName} ({selected.counterpartType === 'requester' ? `${PEOPLE[selected.counterpartName]?.department ?? 'Requester'}, internal` : vendor.name}) · {vendor.name} · {fmtMoney(inv.total, inv.currency)}
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    {canSimulate && (
                      <Tooltip content={followDue ? `No reply for ${Math.floor(sinceOut / HOUR)}h (interval ${settings.followUpHours}h)` : `Available ${settings.followUpHours}h after the last email · ${Math.max(0, Math.ceil((settings.followUpHours * HOUR - sinceOut) / HOUR))}h to go`}>
                        <Button icon={<Send size={14} />} disabled={!followDue || !!busy} onClick={() => sendFollowUp(selected.id)}>
                          Send follow-up
                        </Button>
                      </Tooltip>
                    )}
                    {canSimulate && (
                      <Tooltip content="Demo helper: inject a realistic reply, then the agent processes it">
                        <Button variant="dashed" icon={<Wand2 size={14} />} disabled={!!busy} onClick={() => void simulateReply(selected.id)}>
                          Simulate reply
                        </Button>
                      </Tooltip>
                    )}
                  </div>
                </div>
              </header>
              <div className="thin-scroll flex-1 space-y-3 overflow-y-auto bg-[#FCFCFD] px-5 py-4">
                {selected.counterpartType === 'requester' && (
                  <div className="flex items-center gap-2 rounded-ctl border border-dashed border-line-strong bg-surface px-3 py-2 text-[12px] text-muted">
                    <MailOpen size={14} className="shrink-0 text-primary" />
                    <span>
                      Simulated mailbox for <b className="text-ink">{selected.counterpartName}</b> (Requester). View only: replies are triggered with “Simulate reply”.
                    </span>
                  </div>
                )}
                {selected.messages.map((m) => (
                  <EmailCard key={m.id} m={m} thread={selected} />
                ))}
                {processingHere && rp && (
                  <div className="rounded-card border border-primary-soft-border bg-surface p-4 shadow-card anim-slide-up">
                    <div className="mb-2 flex items-center gap-2">
                      <span className={cx('flex h-7 w-7 items-center justify-center rounded-lg', rp.phase === 'done' ? 'bg-ok-bg text-ok-fg' : 'bg-primary-soft text-primary')}>
                        {rp.phase === 'done' ? <CheckCircle2 size={15} /> : rp.phase === 'waiting' ? <Mail size={15} /> : <Bot size={15} />}
                      </span>
                      <span className="text-[13px] font-semibold text-ink">
                        {rp.phase === 'waiting' ? `Waiting for ${selected.counterpartName} to reply…` : rp.phase === 'processing' ? 'Agent is processing the reply' : `Processed: ${inv.id} is now ${inv.status === 'Resolved' ? `Resolved (${inv.resolution})` : inv.status}`}
                      </span>
                    </div>
                    {rp.phase === 'waiting' ? (
                      <div className="flex gap-1 pl-9">
                        {[0, 1, 2].map((d) => (
                          <span key={d} className="h-2 w-2 animate-bounce rounded-full bg-primary/50" style={{ animationDelay: `${d * 120}ms` }} />
                        ))}
                      </div>
                    ) : (
                      <StepList steps={REPLY_STEPS} current={rp.step} done={rp.phase === 'done'} />
                    )}
                  </div>
                )}
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
