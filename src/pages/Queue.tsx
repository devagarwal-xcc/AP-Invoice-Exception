import { useMemo, useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { ArrowUpRight, CheckCheck, CheckCircle2, Mail, Pencil, Pin, ShieldCheck, Sparkles, XCircle, Lock, Inbox } from 'lucide-react';
import { useStore } from '../store/store';
import { queueItems, type QueueItem } from '../store/selectors';
import { navigate, useRoute } from '../router';
import { Badge, Button, Checkbox, ConfidenceBadge, EmptyState, Money, MonoLabel, SlaAge, StatusBadge, Term, Tooltip, TypeBadge, cx, useNow } from '../components/ui';
import { ConfirmDialog, RejectDialog } from '../components/Dialogs';
import { slaLevel } from '../agent/engine';
import { fmtMoney } from '../agent/format';
import type { Invoice } from '../types';

const TABS = ['All', 'Price variance', 'Qty mismatch', 'Missing GRN', 'Missing PO', 'Duplicate', 'Escalated to manager'] as const;
type Tab = (typeof TABS)[number];

const selectable = (q: QueueItem) => !q.action.disabled && q.action.kind !== 'manual' && q.action.kind !== 'none';

function QueueRow({ q, now, selected, onSelect, onReject, pinned }: { q: QueueItem; now: number; selected: boolean; onSelect: (v: boolean) => void; onReject: (inv: Invoice) => void; pinned?: boolean }) {
  const approve = useStore((s) => s.approve);
  const vendors = useStore((s) => s.vendors);
  const threads = useStore((s) => s.threads);
  const role = useStore((s) => s.role);
  const [why, setWhy] = useState(false);
  const { inv, action } = q;
  const cls = inv.cls!;
  const sla = slaLevel(inv, now);
  const thread = threads.find((t) => t.invoiceId === inv.id && t.status !== 'Closed');
  const border = sla === 'red' ? 'border-l-[#C2312F]' : sla === 'amber' ? 'border-l-[#F59E0B]' : 'border-l-transparent';

  return (
    <div
      className={cx(
        'card group flex items-stretch border-l-4 transition-all duration-150 hover:shadow-pop anim-fade-in',
        border,
        selected && 'bg-[#F7F9FF] ring-1 ring-primary-soft-border',
        pinned && 'ring-1 ring-[#F8DDAE]',
      )}
    >
      <div className="flex w-[64px] shrink-0 flex-col items-center gap-2 border-r border-line py-4">
        <Checkbox checked={selected} onChange={onSelect} disabled={!selectable(q)} />
        <Tooltip content="Priority rank = amount (USD) × age (hours)">
          <span className="font-mono text-[12px] font-semibold text-label">#{q.rank}</span>
        </Tooltip>
      </div>

      <div role="link" tabIndex={0} className="min-w-0 flex-1 cursor-pointer px-4 py-3.5 text-left" onClick={() => navigate(`/invoice/${inv.id}`)} onKeyDown={(e) => e.key === 'Enter' && navigate(`/invoice/${inv.id}`)}>
        <div className="flex flex-wrap items-center gap-2">
          {inv.exceptionType ? <TypeBadge type={inv.exceptionType} /> : <Badge tone="green">Ready for approval</Badge>}
          <ConfidenceBadge level={cls.confidenceLevel} value={cls.confidence} compact />
          {inv.escalated && <Badge tone="amber">Escalated to manager</Badge>}
          {inv.awaitingReply && <Badge tone="blue">Awaiting reply</Badge>}
          {inv.manualReview && <Badge tone="grey">Manual review</Badge>}
          {inv.status === 'On hold' && <StatusBadge inv={inv} />}
          <span className="ml-auto">
            <SlaAge inv={inv} now={now} />
          </span>
        </div>
        <div className="mt-2 flex items-baseline gap-2">
          <span className="truncate text-[15px] font-semibold text-ink">{vendors[inv.vendorId].name}</span>
          <span className="font-mono text-[12px] text-label">{inv.id}</span>
          <span className="ml-auto shrink-0 text-[15px]">
            <Money amount={inv.total} currency={inv.currency} strong />
          </span>
        </div>
        <p className="mt-1.5 text-[13.5px] leading-snug text-body">{cls.diagnosis}</p>
        <p className="mt-1 flex items-center gap-1.5 text-[12.5px] text-muted">
          <Sparkles size={13} className="shrink-0 text-primary" />
          <span>
            Recommended: <b className="font-semibold text-ink">{inv.manualReview ? 'Resolve manually (recommendation rejected)' : inv.awaitingReply ? 'Wait for reply, then let the agent process it' : cls.recommendedAction}</b>
          </span>
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              setWhy(!why);
            }}
            className="ml-1 inline-flex shrink-0 items-center gap-0.5 rounded-md px-1.5 py-0.5 text-[12px] font-medium text-primary hover:bg-primary-soft"
          >
            Why? <ChevronDown size={12} className={cx('transition-transform', why && 'rotate-180')} />
          </button>
        </p>
        {why && (
          <ol className="mt-2 space-y-1.5 rounded-ctl border border-line bg-[#FCFCFD] px-3 py-2.5 anim-fade-in" onClick={(e) => e.stopPropagation()}>
            {cls.reasoningSteps.map((s, i) => (
              <li key={i} className="flex gap-2 text-[12.5px] leading-snug text-body">
                <span className="mt-[1px] flex h-[17px] w-[17px] shrink-0 items-center justify-center rounded-full bg-primary-soft font-mono text-[10px] font-semibold text-primary">{i + 1}</span>
                <span>{s}</span>
              </li>
            ))}
            <li className="pt-1 text-[11.5px] text-muted">Confidence {cls.confidence}% ({cls.confidenceLevel})</li>
          </ol>
        )}
      </div>

      <div className="flex w-[260px] shrink-0 flex-col justify-center gap-2 border-l border-line px-4 py-3">
        {inv.awaitingReply ? (
          <Button variant="secondary" icon={<Mail size={14} />} onClick={() => navigate(thread ? `/communications/${thread.id}` : '/communications')}>
            View thread
          </Button>
        ) : action.kind === 'manual' ? (
          <Button variant="secondary" icon={<ArrowUpRight size={14} />} onClick={() => navigate(`/invoice/${inv.id}`)}>
            Resolve manually
          </Button>
        ) : action.kind === 'none' && inv.status === 'On hold' ? (
          <Button variant="secondary" icon={<ArrowUpRight size={14} />} onClick={() => navigate(`/invoice/${inv.id}`)}>
            Review hold
          </Button>
        ) : (
          <>
            <Tooltip content={action.disabled ? action.tooltip : action.kind === 'manager_approve' ? 'Approve for payment release as AP Manager' : cls.recommendedAction} className="w-full">
              <Button
                variant="primary"
                className="w-full"
                disabled={action.disabled}
                icon={action.disabled ? <Lock size={14} /> : <CheckCircle2 size={15} />}
                onClick={() => approve(inv.id)}
              >
                {action.disabled ? action.label : role === 'manager' && action.kind === 'manager_approve' ? 'Approve (manager)' : 'Approve'}
              </Button>
            </Tooltip>
            <div className="grid grid-cols-2 gap-2">
              <Button size="sm" icon={<Pencil size={13} />} onClick={() => navigate(`/invoice/${inv.id}?edit=1`)}>
                Edit
              </Button>
              <Button size="sm" variant="destructive" icon={<XCircle size={13} />} onClick={() => onReject(inv)}>
                Reject
              </Button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

export function QueuePage() {
  const st = useStore();
  const route = useRoute();
  const now = useNow(30_000);
  const bulkApprove = useStore((s) => s.bulkApprove);
  const initialTab = (route.query.get('type') as Tab) ?? 'All';
  const [tab, setTab] = useState<Tab>(TABS.includes(initialTab) ? initialTab : 'All');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [rejecting, setRejecting] = useState<Invoice | null>(null);
  const [confirm, setConfirm] = useState<null | { ids: string[]; title: string }>(null);

  const all = useMemo(() => queueItems(st, st.role, Date.now()), [st.invoices, st.role, st.settings]); // eslint-disable-line react-hooks/exhaustive-deps

  const matchesTab = (q: QueueItem, t: Tab) => {
    if (t === 'All') return true;
    if (t === 'Escalated to manager') return q.inv.escalated;
    return q.inv.exceptionType === t;
  };
  const counts = Object.fromEntries(TABS.map((t) => [t, all.filter((q) => matchesTab(q, t)).length])) as Record<Tab, number>;
  const list = all.filter((q) => matchesTab(q, tab));
  const pinned = st.role === 'manager' ? list.filter((q) => q.inv.escalated) : [];
  const rest = st.role === 'manager' ? list.filter((q) => !q.inv.escalated) : list;

  const selectableIds = list.filter(selectable).map((q) => q.inv.id);
  const selIds = [...selected].filter((id) => selectableIds.includes(id));
  const allSelected = selectableIds.length > 0 && selIds.length === selectableIds.length;

  const lowRisk = all.filter((q) => q.inv.cls?.isLowRisk && selectable(q) && q.action.kind !== 'manager_approve' && !q.inv.escalated && q.inv.exceptionType !== 'Duplicate');

  const toggle = (id: string, v: boolean) => {
    const n = new Set(selected);
    if (v) n.add(id);
    else n.delete(id);
    setSelected(n);
  };

  const describe = (ids: string[]) => {
    const items = ids.map((id) => st.invoices[id]);
    const emails = items.filter((i) => i.cls?.actionKind === 'send_email' && !i.escalated).length;
    const releases = items.filter((i) => i.status === 'Matched').length;
    return (
      <div>
        <p className="text-[13.5px] text-body">
          <b className="text-ink">{ids.length}</b> item{ids.length === 1 ? '' : 's'} will be approved. The agent will execute each recommended action{emails ? `: ${emails} drafted email${emails === 1 ? '' : 's'} sent` : ''}
          {releases ? `${emails ? ',' : ':'} ${releases} approved for payment release` : ''}. Nothing is paid from this tool.
        </p>
        <ul className="thin-scroll mt-3 max-h-[240px] space-y-1.5 overflow-y-auto">
          {items.map((i) => (
            <li key={i.id} className="flex items-center justify-between gap-3 rounded-ctl border border-line px-3 py-2 text-[12.5px]">
              <span className="font-mono font-semibold text-ink">{i.id}</span>
              <span className="flex-1 truncate text-muted">{st.vendors[i.vendorId].name} · {i.cls?.recommendedAction}</span>
              <span className="font-medium text-ink">{fmtMoney(i.total, i.currency)}</span>
            </li>
          ))}
        </ul>
      </div>
    );
  };

  return (
    <div className="px-8 pb-28 pt-7">
      <div className="flex items-end justify-between gap-4">
        <div>
          <MonoLabel>Exception Queue</MonoLabel>
          <h1 className="mt-1 text-[28px] font-extrabold">Work the queue</h1>
          <p className="mt-1 text-[13.5px] text-muted">
            Open <Term k="Exception">exceptions</Term>, sorted by priority = amount (USD) × age (hours). The agent proposes; you approve, edit or reject.
          </p>
        </div>
        <Tooltip content="Low-risk = High confidence AND under the manager threshold AND not a duplicate">
          <Button variant="soft" icon={<ShieldCheck size={15} />} disabled={!lowRisk.length} onClick={() => setConfirm({ ids: lowRisk.map((q) => q.inv.id), title: 'Approve all low-risk items' })}>
            Approve all low-risk ({lowRisk.length})
          </Button>
        </Tooltip>
      </div>

      <div className="mt-5 flex items-center gap-1 overflow-x-auto border-b border-line">
        {TABS.map((t) => (
          <button
            type="button"
            key={t}
            onClick={() => {
              setTab(t);
              setSelected(new Set());
            }}
            className={cx('-mb-px flex shrink-0 items-center gap-1.5 border-b-2 px-3 py-2.5 text-[13.5px] font-medium transition-colors', tab === t ? 'border-primary text-ink' : 'border-transparent text-muted hover:text-ink')}
          >
            {t}
            <span className={cx('rounded-full px-1.5 font-mono text-[11px]', tab === t ? 'bg-primary-soft text-primary' : 'bg-subtle text-muted')}>{counts[t]}</span>
          </button>
        ))}
      </div>

      <div className="mt-4 flex items-center gap-3 text-[13px] text-muted">
        <label className="flex cursor-pointer items-center gap-2">
          <Checkbox checked={allSelected} indeterminate={selIds.length > 0 && !allSelected} disabled={!selectableIds.length} onChange={(v) => setSelected(v ? new Set(selectableIds) : new Set())} />
          Select all actionable ({selectableIds.length})
        </label>
        <span className="ml-auto flex items-center gap-4">
          <span className="flex items-center gap-1.5"><span className="h-3 w-1 rounded bg-[#F59E0B]" /> SLA &gt; 48h</span>
          <span className="flex items-center gap-1.5"><span className="h-3 w-1 rounded bg-[#C2312F]" /> SLA &gt; 5 days</span>
        </span>
      </div>

      <div className="mt-3 space-y-3">
        {pinned.length > 0 && (
          <div className="rounded-card border border-[#F8DDAE] bg-[#FFFAF0] p-3">
            <div className="mb-2 flex items-center gap-2 px-1">
              <Pin size={14} className="text-warn-fg" />
              <span className="mono-label !text-warn-fg">Awaiting your approval</span>
              <span className="text-[12px] text-muted">· escalated items above the manager threshold or flagged by the clerk</span>
            </div>
            <div className="space-y-3">
              {pinned.map((q) => (
                <QueueRow key={q.inv.id} q={q} now={now} pinned selected={selected.has(q.inv.id)} onSelect={(v) => toggle(q.inv.id, v)} onReject={setRejecting} />
              ))}
            </div>
          </div>
        )}
        {rest.map((q) => (
          <QueueRow key={q.inv.id} q={q} now={now} selected={selected.has(q.inv.id)} onSelect={(v) => toggle(q.inv.id, v)} onReject={setRejecting} />
        ))}
        {list.length === 0 && (
          <EmptyState
            icon={tab === 'All' ? <CheckCheck size={20} /> : <Inbox size={20} />}
            title={tab === 'All' ? 'Queue is clear' : `No open ${tab.toLowerCase()} items`}
            body={tab === 'All' ? 'Every exception has been handled. New invoices will appear here as the agent processes them.' : 'Nothing in this category right now. Try another tab.'}
            action={tab !== 'All' ? <Button onClick={() => setTab('All')}>Show all</Button> : <Button onClick={() => navigate('/inbox')}>Go to Inbox</Button>}
          />
        )}
      </div>

      {selIds.length > 0 && (
        <div className="fixed bottom-6 left-1/2 z-50 flex -translate-x-1/2 items-center gap-3 rounded-card border border-line bg-surface px-4 py-3 shadow-pop anim-slide-up" style={{ marginLeft: 140 }}>
          <span className="text-[13.5px] font-semibold text-ink">{selIds.length} selected</span>
          <span className="h-5 w-px bg-line" />
          <Button variant="primary" icon={<CheckCircle2 size={15} />} onClick={() => setConfirm({ ids: selIds, title: `Approve ${selIds.length} selected item${selIds.length === 1 ? '' : 's'}` })}>
            Approve selected
          </Button>
          <Button variant="ghost" onClick={() => setSelected(new Set())}>
            Clear
          </Button>
        </div>
      )}

      <RejectDialog inv={rejecting} open={!!rejecting} onClose={() => setRejecting(null)} />
      <ConfirmDialog
        open={!!confirm}
        onClose={() => setConfirm(null)}
        title={confirm?.title ?? ''}
        confirmLabel={`Approve ${confirm?.ids.length ?? 0} item${confirm?.ids.length === 1 ? '' : 's'}`}
        body={confirm ? describe(confirm.ids) : null}
        onConfirm={() => {
          if (confirm) bulkApprove(confirm.ids);
          setSelected(new Set());
        }}
      />
    </div>
  );
}
