import { useMemo, useRef } from 'react';
import { Area, AreaChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis } from 'recharts';
import {
  AlertTriangle,
  ArrowRight,
  BadgeDollarSign,
  Bot,
  CheckCircle2,
  Copy,
  FileInput,
  FileText,
  Gauge,
  Hand,
  Inbox,
  ListChecks,
  Mail,
  MailCheck,
  PenLine,
  Settings2,
  ShieldCheck,
  Timer,
  Undo2,
  XCircle,
  Zap,
} from 'lucide-react';
import { useStore } from '../store/store';
import { computeKpis, exceptionsByType, needsAttention, resolvedPerDay } from '../store/selectors';
import { navigate } from '../router';
import { USERS } from '../data/people';
import { Button, Card, Glow, MonoLabel, Term, Tooltip, cx, useNow } from '../components/ui';
import { fmtMoney, fmtNum, fmtTime, fmtRelative } from '../agent/format';
import type { FeedKind } from '../types';

export const CHART = ['#2F5BEA', '#7C93F5', '#F59E0B', '#EF6F6C', '#22A06B'];

const FEED_ICON: Record<FeedKind, { icon: JSX.Element; cls: string }> = {
  auto: { icon: <Zap size={14} />, cls: 'bg-ok-bg text-ok-fg' },
  draft: { icon: <PenLine size={14} />, cls: 'bg-primary-soft text-primary' },
  escalate: { icon: <AlertTriangle size={14} />, cls: 'bg-warn-bg text-warn-fg' },
  email: { icon: <Mail size={14} />, cls: 'bg-primary-soft text-primary' },
  reply: { icon: <MailCheck size={14} />, cls: 'bg-ok-bg text-ok-fg' },
  approve: { icon: <CheckCircle2 size={14} />, cls: 'bg-ok-bg text-ok-fg' },
  reject: { icon: <XCircle size={14} />, cls: 'bg-bad-bg text-bad-fg' },
  hold: { icon: <Hand size={14} />, cls: 'bg-bad-bg text-bad-fg' },
  rules: { icon: <Settings2 size={14} />, cls: 'bg-[#F3F0FF] text-[#6D4AE0]' },
  duplicate: { icon: <Copy size={14} />, cls: 'bg-bad-bg text-bad-fg' },
  process: { icon: <Bot size={14} />, cls: 'bg-primary-soft text-primary' },
  override: { icon: <Undo2 size={14} />, cls: 'bg-warn-bg text-warn-fg' },
  resolve: { icon: <ShieldCheck size={14} />, cls: 'bg-ok-bg text-ok-fg' },
  receive: { icon: <FileInput size={14} />, cls: 'bg-neutral-bg text-neutral-fg' },
};

function Delta({ value, good, text }: { value: number; good: 'up' | 'down' | 'neutral'; text: string }) {
  const positive = value > 0.0001;
  const negative = value < -0.0001;
  const isGood = good === 'neutral' ? null : good === 'up' ? positive : negative;
  const tone = !positive && !negative ? 'bg-neutral-bg text-neutral-fg' : isGood === null ? 'bg-primary-soft text-primary' : isGood ? 'bg-ok-bg text-ok-fg' : 'bg-bad-bg text-bad-fg';
  return <span className={cx('whitespace-nowrap rounded-full px-2 py-0.5 font-mono text-[11px] font-medium', tone)}>{text}</span>;
}

function Kpi({ icon, label, value, delta, hint }: { icon: JSX.Element; label: string; value: string; delta: JSX.Element; hint: string }) {
  return (
    <Tooltip content={hint} className="block w-full">
      <div className="card flex w-full items-center gap-4 px-4 py-4 transition-shadow duration-150 hover:shadow-pop">
        <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary-soft text-primary">{icon}</span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-[12.5px] font-medium text-muted">{label}</div>
          <div className="font-display text-[28px] font-bold leading-tight tracking-[-0.01em] text-ink tabular-nums">{value}</div>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1 text-[11px] text-muted">
          {delta}
          <span className="whitespace-nowrap">vs yesterday</span>
        </div>
      </div>
    </Tooltip>
  );
}

export function Dashboard() {
  const st = useStore();
  const now = useNow(15_000);
  const user = USERS[st.role];
  const k = useMemo(() => computeKpis(st, Date.now()), [st.invoices, st.history]); // eslint-disable-line react-hooks/exhaustive-deps
  const na = useMemo(() => needsAttention(st, st.role, Date.now()), [st.invoices, st.role, st.settings]); // eslint-disable-line react-hooks/exhaustive-deps
  const byType = useMemo(() => exceptionsByType(st), [st.invoices]); // eslint-disable-line react-hooks/exhaustive-deps
  const perDay = useMemo(() => resolvedPerDay(st, Date.now()), [st.invoices, st.history]); // eslint-disable-line react-hooks/exhaustive-deps
  const seen = useRef<Set<string> | null>(null);
  if (seen.current === null) seen.current = new Set(st.feed.map((f) => f.id));

  const hour = new Date(now).getHours();
  const greeting = hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening';
  const totalOpen = byType.reduce((s, x) => s + x.value, 0);

  return (
    <div className="pb-10">
      {/* Hero */}
      <section className="glow-wrap relative overflow-hidden border-b border-line/60 px-8 pb-8 pt-9">
        <Glow />
        <div className="flex items-end justify-between gap-6">
          <div className="max-w-[760px]">
            <MonoLabel>
              Dashboard · {new Date(now).toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric' })}
            </MonoLabel>
            <p className="mt-3 text-[15px] font-medium text-body">
              {greeting}, {user.first}
            </p>
            <h1 className="mt-1 text-[38px] font-extrabold leading-[1.12]">
              What needs your attention in <span className="whitespace-nowrap text-primary">Accounts Payable</span>?
            </h1>
            <p className="mt-3 max-w-[640px] text-[14.5px] leading-relaxed text-muted">
              The agent reads every supplier invoice, runs a <Term k="3-way match" />, drafts supplier queries and escalates high-value or low-confidence items. A human approves every action (<Term k="HITL" />). The agent never pays.
            </p>
          </div>
          <div className="flex shrink-0 flex-col items-end gap-2">
            <span className="inline-flex items-center gap-2 rounded-full border border-line bg-surface/80 px-3 py-1.5 text-[12.5px] font-medium text-ink shadow-card backdrop-blur">
              <span className="h-2 w-2 animate-pulse rounded-full bg-ok-fg" />
              Agent online · {st.settings.autonomy === 'auto' ? 'Auto-act on low-risk' : 'Suggest only'}
            </span>
            <span className="inline-flex items-center gap-2 rounded-full border border-line bg-surface/80 px-3 py-1.5 font-mono text-[11px] text-muted shadow-card backdrop-blur">
              <ShieldCheck size={13} className="text-primary" /> Proposes · holds · escalates · never pays
            </span>
          </div>
        </div>
      </section>

      <div className="space-y-6 px-8 pt-6">
        {/* KPIs */}
        <div className="grid grid-cols-3 gap-4">
          <Kpi
            icon={<Inbox size={16} />}
            label="Invoices today"
            value={fmtNum(k.invoicesToday)}
            delta={<Delta value={k.invoicesToday - k.invoicesYesterday} good="neutral" text={`${k.invoicesToday - k.invoicesYesterday >= 0 ? '+' : ''}${k.invoicesToday - k.invoicesYesterday}`} />}
            hint="Supplier invoices received in the last 24 hours"
          />
          <Kpi
            icon={<Gauge size={16} />}
            label="Auto-matched %"
            value={`${k.autoMatchedPct.toFixed(1)}%`}
            delta={<Delta value={k.autoMatchedPct - st.yesterday.autoMatchedPct} good="up" text={`${k.autoMatchedPct - st.yesterday.autoMatchedPct >= 0 ? '+' : ''}${(k.autoMatchedPct - st.yesterday.autoMatchedPct).toFixed(1)} pts`} />}
            hint="Share of processed invoices that passed the 3-way match without raising an exception"
          />
          <Kpi
            icon={<ListChecks size={16} />}
            label="Open exceptions"
            value={fmtNum(k.openExceptions)}
            delta={<Delta value={k.openExceptions - st.yesterday.openExceptions} good="down" text={`${k.openExceptions - st.yesterday.openExceptions >= 0 ? '+' : ''}${k.openExceptions - st.yesterday.openExceptions}`} />}
            hint="Invoices in Exception or On hold status"
          />
          <Kpi
            icon={<Timer size={16} />}
            label="Avg days to resolve"
            value={k.avgDays.toFixed(1)}
            delta={<Delta value={k.avgDays - st.yesterday.avgDays} good="down" text={`${k.avgDays - st.yesterday.avgDays >= 0 ? '+' : ''}${(k.avgDays - st.yesterday.avgDays).toFixed(2)}d`} />}
            hint="Average time from receipt to resolution for exceptions (rolling)"
          />
          <Kpi
            icon={<BadgeDollarSign size={16} />}
            label="Discounts captured ($)"
            value={fmtMoney(k.savings, 'USD', { noCents: true })}
            delta={<Delta value={k.savingsToday} good="up" text={`+${fmtMoney(k.savingsToday, 'USD', { noCents: true })}`} />}
            hint={`Early-payment discounts captured (${fmtMoney(k.discounts, 'USD', { noCents: true })}) plus credit notes recovered (${fmtMoney(k.credits, 'USD', { noCents: true })}), in USD at fixed demo rates`}
          />
          <Kpi
            icon={<Copy size={16} />}
            label="Duplicates prevented"
            value={fmtNum(k.duplicates)}
            delta={<Delta value={k.duplicates - st.yesterday.duplicates} good="up" text={`+${k.duplicates - st.yesterday.duplicates}`} />}
            hint="Invoices confirmed as duplicates and rejected before payment"
          />
        </div>

        {/* Attention + charts */}
        <div className="grid grid-cols-12 gap-4">
          <section className="card glow-wrap relative col-span-4 flex flex-col overflow-hidden p-5">
            <Glow intensity={0.45} />
            <MonoLabel>Needs your attention</MonoLabel>
            <div className="mt-3 flex items-end gap-3">
              <span className="font-display text-[56px] font-extrabold leading-none text-ink tabular-nums">{na.count}</span>
              <span className="pb-2 text-[13.5px] leading-snug text-muted">
                exception{na.count === 1 ? '' : 's'} awaiting
                <br />
                human action
              </span>
            </div>
            <div className="mt-4 grid grid-cols-2 gap-2">
              <div className="rounded-ctl border border-line bg-surface/80 px-3 py-2">
                <div className="flex items-center gap-1.5 text-[12px] text-muted">
                  <span className="h-1.5 w-1.5 rounded-full bg-bad-fg" /> High priority
                </div>
                <div className="font-display text-[20px] font-bold text-ink">{na.high}</div>
              </div>
              <div className="rounded-ctl border border-line bg-surface/80 px-3 py-2">
                <div className="flex items-center gap-1.5 text-[12px] text-muted">
                  <span className="h-1.5 w-1.5 rounded-full bg-warn-fg" /> {st.role === 'manager' ? 'Awaiting you' : 'With manager'}
                </div>
                <div className="font-display text-[20px] font-bold text-ink">
                  {st.role === 'manager' ? na.managerPending : Object.values(st.invoices).filter((i) => i.escalated && i.status !== 'Resolved' && !(i.status === 'Matched' && i.approval)).length}
                </div>
              </div>
            </div>
            <p className="mt-3 text-[12.5px] text-muted">High priority = over the manager threshold or older than 48h.</p>
            <div className="mt-auto pt-4">
              <Button variant="primary" size="lg" className="w-full" icon={<ArrowRight size={16} />} onClick={() => navigate('/queue')}>
                Open Exception Queue
              </Button>
            </div>
          </section>

          <Card className="col-span-4" label="Open exceptions" title="Exceptions by type">
            <div className="flex items-center gap-3">
              <div className="relative h-[170px] w-[160px] shrink-0">
                <ResponsiveContainer>
                  <PieChart>
                    <Pie data={byType} dataKey="value" nameKey="name" innerRadius={52} outerRadius={78} paddingAngle={2} stroke="none" isAnimationActive>
                      {byType.map((_, i) => (
                        <Cell key={i} fill={CHART[i]} />
                      ))}
                    </Pie>
                    <RTooltip contentStyle={{ borderRadius: 10, border: '1px solid #E6E7EC', fontSize: 12 }} />
                  </PieChart>
                </ResponsiveContainer>
                <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
                  <span className="font-display text-[26px] font-bold text-ink">{totalOpen}</span>
                  <span className="font-mono text-[10px] uppercase tracking-[0.1em] text-label">open</span>
                </div>
              </div>
              <ul className="min-w-0 flex-1 space-y-1.5">
                {byType.map((t, i) => (
                  <li key={t.name}>
                    <button type="button" onClick={() => navigate(`/queue?type=${encodeURIComponent(t.name)}`)} className="flex w-full items-center gap-2 rounded-md px-1 py-0.5 text-left text-[13px] hover:bg-subtle">
                      <span className="h-2.5 w-2.5 rounded-sm" style={{ background: CHART[i] }} />
                      <span className="flex-1 whitespace-nowrap text-[12.5px] text-body">{t.name}</span>
                      <span className="font-mono text-[12px] font-semibold text-ink">{t.value}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </Card>

          <Card className="col-span-4" label="Last 14 days" title="Exceptions resolved per day">
            <div className="h-[190px]">
              <ResponsiveContainer>
                <AreaChart data={perDay} margin={{ top: 8, right: 8, left: -24, bottom: 0 }}>
                  <defs>
                    <linearGradient id="resolvedFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#2F5BEA" stopOpacity={0.18} />
                      <stop offset="100%" stopColor="#2F5BEA" stopOpacity={0.04} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid stroke="#EEEFF3" vertical={false} />
                  <XAxis dataKey="label" tick={{ fill: '#6B6F80', fontSize: 10.5 }} tickLine={false} axisLine={false} interval={3} />
                  <YAxis tick={{ fill: '#6B6F80', fontSize: 10.5 }} tickLine={false} axisLine={false} allowDecimals={false} />
                  <RTooltip contentStyle={{ borderRadius: 10, border: '1px solid #E6E7EC', fontSize: 12 }} />
                  <Area type="monotone" dataKey="resolved" name="Resolved" stroke="#2F5BEA" strokeWidth={2.2} fill="url(#resolvedFill)" dot={false} activeDot={{ r: 4 }} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
            <div className="mt-1 flex items-center justify-between text-[12px] text-muted">
              <span>Today: <b className="text-ink">{perDay[13]?.resolved ?? 0}</b> resolved</span>
              <span>14-day total: <b className="text-ink">{perDay.reduce((s, d) => s + d.resolved, 0)}</b></span>
            </div>
          </Card>
        </div>

        {/* Feed + agent card */}
        <div className="grid grid-cols-12 gap-4">
          <Card
            className="col-span-8"
            label="Live"
            title="Agent activity feed"
            action={
              <span className="inline-flex items-center gap-1.5 rounded-full bg-ok-bg px-2 py-0.5 text-[11.5px] font-medium text-ok-fg">
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-ok-fg" /> Live
              </span>
            }
          >
            <ul className="thin-scroll -mx-2 max-h-[420px] overflow-y-auto">
              {st.feed.slice(0, 30).map((f) => {
                const ic = FEED_ICON[f.kind];
                const isNew = !seen.current!.has(f.id);
                return (
                  <li key={f.id} className={cx(isNew && 'anim-slide-in anim-flash', 'rounded-ctl')}>
                    <button
                      type="button"
                      disabled={!f.invoiceId}
                      onClick={() => f.invoiceId && navigate(`/invoice/${f.invoiceId}`)}
                      className="flex w-full items-start gap-3 rounded-ctl px-2 py-2.5 text-left transition-colors enabled:hover:bg-subtle disabled:cursor-default"
                    >
                      <span className={cx('mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full', ic.cls)}>{ic.icon}</span>
                      <span className="min-w-0 flex-1">
                        <span className="block text-[13.5px] leading-snug text-ink">{f.text}</span>
                        <span className="mt-0.5 block text-[12px] text-muted">{f.actor === 'Agent' ? 'Agent' : f.actor}</span>
                      </span>
                      <span className="shrink-0 text-right">
                        <span className="block font-mono text-[11px] text-label">{fmtTime(f.ts)}</span>
                        <span className="block font-mono text-[10.5px] text-label">{fmtRelative(f.ts, now)}</span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </Card>

          <Card className="col-span-4" label="Guardrails" title="How the agent works">
            <ol className="space-y-3">
              {[
                { icon: <FileText size={14} />, t: 'Reads every invoice', d: 'Extracts header, lines, PO reference and terms' },
                { icon: <ListChecks size={14} />, t: 'Runs the 3-way match', d: `PO vs GRN vs invoice, ±${st.settings.priceTolPct}% or $${st.settings.priceTolAmt} price tolerance` },
                { icon: <PenLine size={14} />, t: 'Diagnoses and drafts', d: 'Explains why, drafts the supplier or requester email' },
                { icon: <AlertTriangle size={14} />, t: 'Escalates when needed', d: `Over ${fmtMoney(st.settings.managerThreshold, 'USD', { noCents: true })} or low confidence goes to the manager` },
                { icon: <ShieldCheck size={14} />, t: 'Never pays', d: 'Strongest action: “Approved for payment release”' },
              ].map((s) => (
                <li key={s.t} className="flex gap-3">
                  <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-primary-soft text-primary">{s.icon}</span>
                  <span>
                    <span className="block text-[13.5px] font-semibold text-ink">{s.t}</span>
                    <span className="block text-[12.5px] text-muted">{s.d}</span>
                  </span>
                </li>
              ))}
            </ol>
            <div className="mt-4 flex gap-2">
              <Button size="sm" onClick={() => navigate('/reports')}>
                View reports
              </Button>
              <Button size="sm" variant="ghost" onClick={() => navigate('/settings')}>
                {st.role === 'manager' ? 'Edit rules' : 'View rules'}
              </Button>
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
