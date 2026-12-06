import { Bot, Building2, Check, UserRound, Truck } from 'lucide-react';
import type { AuditEntry, Invoice, Milestone } from '../types';
import { fmtDateTime } from '../agent/format';
import { isClosed } from '../agent/engine';
import { Badge, cx } from './ui';

const ORDER: { key: Milestone; label: string }[] = [
  { key: 'received', label: 'Received' },
  { key: 'extracted', label: 'Extracted' },
  { key: 'matched', label: 'Matched' },
  { key: 'exception', label: 'Exception raised' },
  { key: 'email', label: 'Email sent' },
  { key: 'reply', label: 'Reply received' },
  { key: 'resolved', label: 'Resolved' },
];

export function Stepper({ inv }: { inv: Invoice }) {
  const m = inv.milestones;
  const closed = isClosed(inv);
  const lastIdx = ORDER.reduce((acc, o, i) => (m[o.key] ? i : acc), -1);
  let currentAssigned = false;
  const states = ORDER.map((o, i) => {
    if (m[o.key]) return 'done';
    if (i < lastIdx) return 'skipped';
    if (closed) return 'skipped';
    if (!currentAssigned) {
      currentAssigned = true;
      return 'current';
    }
    return 'future';
  });
  return (
    <div className="flex items-start">
      {ORDER.map((o, i) => {
        const st = states[i];
        return (
          <div key={o.key} className="relative flex flex-1 flex-col items-center text-center">
            {i > 0 && <div className={cx('absolute right-1/2 top-[13px] h-[2px] w-full', states[i] === 'done' || (states[i] === 'skipped' && i < lastIdx) ? 'bg-primary' : 'bg-line')} />}
            <span
              className={cx(
                'relative z-10 flex h-7 w-7 items-center justify-center rounded-full border-2 text-[11px] font-semibold transition-all',
                st === 'done' && 'border-primary bg-primary text-white',
                st === 'current' && 'pulse-ring border-primary bg-surface text-primary',
                st === 'future' && 'border-line-strong bg-surface text-label',
                st === 'skipped' && 'border-dashed border-line-strong bg-subtle text-label',
              )}
            >
              {st === 'done' ? <Check size={13} strokeWidth={3} /> : st === 'skipped' ? '–' : i + 1}
            </span>
            <span className={cx('mt-2 text-[12px] font-medium', st === 'done' || st === 'current' ? 'text-ink' : 'text-muted')}>{o.label}</span>
            <span className="mt-0.5 font-mono text-[10px] text-label">{m[o.key] ? fmtDateTime(m[o.key]!) : st === 'skipped' ? 'n/a' : st === 'current' ? 'in progress' : '—'}</span>
          </div>
        );
      })}
    </div>
  );
}

const ROLE_ICON: Record<AuditEntry['role'], JSX.Element> = {
  Agent: <Bot size={14} />,
  Clerk: <UserRound size={14} />,
  Manager: <UserRound size={14} />,
  Requester: <Building2 size={14} />,
  Supplier: <Truck size={14} />,
};
const ROLE_CLS: Record<AuditEntry['role'], string> = {
  Agent: 'bg-primary-soft text-primary',
  Clerk: 'bg-[#F3F0FF] text-[#6D4AE0]',
  Manager: 'bg-warn-bg text-warn-fg',
  Requester: 'bg-ok-bg text-ok-fg',
  Supplier: 'bg-neutral-bg text-neutral-fg',
};

export function actorLabel(a: AuditEntry) {
  if (a.role === 'Clerk' || a.role === 'Manager' || a.role === 'Requester') return `${a.actor} (${a.role})`;
  return a.actor;
}

export function AuditLog({ entries }: { entries: AuditEntry[] }) {
  return (
    <ol className="relative">
      {entries.map((a, i) => (
        <li key={a.id} className="relative flex gap-3 pb-4 last:pb-0">
          {i < entries.length - 1 && <span className="absolute left-[13px] top-7 h-[calc(100%-20px)] w-px bg-line" />}
          <span className={cx('relative z-10 flex h-7 w-7 shrink-0 items-center justify-center rounded-full', ROLE_CLS[a.role])}>{ROLE_ICON[a.role]}</span>
          <div className="min-w-0 flex-1 pt-0.5">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="text-[13.5px] font-semibold text-ink">{a.action}</span>
              {a.outcome === 'accepted' && <Badge tone="green" dot={false}>Accepted</Badge>}
              {a.outcome === 'overridden' && <Badge tone="amber" dot={false}>Overridden</Badge>}
              {a.outcome === 'rejected' && <Badge tone="red" dot={false}>Rejected</Badge>}
              <span className="ml-auto font-mono text-[11px] text-label">{fmtDateTime(a.timestamp)}</span>
            </div>
            <div className="mt-0.5 text-[12.5px] text-muted">
              <span className="font-medium text-body">{actorLabel(a)}</span>
              {a.reason && <> · {a.reason}</>}
            </div>
          </div>
        </li>
      ))}
    </ol>
  );
}
