import { useMemo, useState, type ReactNode } from 'react';
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, ChevronsUpDown, Filter, Search, X } from 'lucide-react';
import { useStore } from '../store/store';
import { navigate } from '../router';
import { Button, Checkbox, Money, MonoLabel, StatusBadge, Term, cx, usePopover } from '../components/ui';
import { amountUSD } from '../agent/engine';
import { fmtDate, fmtTime, fmtMoney, isoDay, DAY } from '../agent/format';
import type { Invoice, InvoiceStatus } from '../types';

const STATUSES: InvoiceStatus[] = ['Matched', 'Exception', 'Processing', 'On hold', 'Resolved', 'Rejected'];
type SortKey = 'id' | 'vendor' | 'amount' | 'currency' | 'received' | 'po' | 'status';

export function agentActionText(inv: Invoice): string {
  if (inv.status === 'Processing') return 'Reading invoice…';
  if (inv.status === 'Matched') {
    if (inv.approval === 'auto') return 'Auto-approved for release';
    if (inv.approval) return `Approved by ${inv.approvedBy?.split(' ')[0]}`;
    return inv.escalated ? 'Escalated to manager' : 'Recommend: approve for release';
  }
  if (inv.status === 'Resolved') return inv.creditNote ? `Credit note ${inv.creditNote.no} recorded` : inv.resolution ?? 'Resolved';
  if (inv.status === 'Rejected') return inv.duplicateOf ? `Duplicate of ${inv.duplicateOf} rejected` : 'Rejected';
  if (inv.status === 'On hold') return inv.heldBy === 'Agent' ? `Held: duplicate of ${inv.duplicateOf}?` : `Held by ${inv.heldBy?.split(' ')[0]}`;
  if (inv.awaitingReply) return 'Query sent · awaiting reply';
  if (inv.manualReview) return 'Manual review';
  if (inv.escalated) return 'Escalated to manager';
  return inv.cls?.recommendedAction ?? '';
}

function StatusFilter({ value, onChange }: { value: Set<InvoiceStatus>; onChange: (v: Set<InvoiceStatus>) => void }) {
  const { open, setOpen, ref } = usePopover();
  return (
    <div ref={ref} className="relative">
      <Button icon={<Filter size={14} />} onClick={() => setOpen(!open)} className={cx(value.size > 0 && 'border-primary text-primary')}>
        Status{value.size > 0 && <span className="rounded-full bg-primary px-1.5 font-mono text-[10.5px] text-white">{value.size}</span>}
      </Button>
      {open && (
        <div className="absolute left-0 top-11 z-30 w-[220px] rounded-card border border-line bg-surface p-2 shadow-pop anim-slide-in">
          {STATUSES.map((s) => (
            <label key={s} className="flex cursor-pointer items-center gap-2.5 rounded-md px-2 py-1.5 text-[13px] hover:bg-subtle">
              <Checkbox
                checked={value.has(s)}
                onChange={(c) => {
                  const n = new Set(value);
                  if (c) n.add(s);
                  else n.delete(s);
                  onChange(n);
                }}
              />
              {s}
            </label>
          ))}
        </div>
      )}
    </div>
  );
}

export function InboxPage() {
  const invoices = useStore((s) => s.invoices);
  const vendors = useStore((s) => s.vendors);
  const [q, setQ] = useState('');
  const [statuses, setStatuses] = useState<Set<InvoiceStatus>>(new Set());
  const [vendor, setVendor] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [minAmt, setMinAmt] = useState('');
  const [maxAmt, setMaxAmt] = useState('');
  const [sort, setSort] = useState<{ key: SortKey; dir: 'asc' | 'desc' }>({ key: 'received', dir: 'desc' });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);

  const rows = useMemo(() => {
    const t = q.trim().toLowerCase();
    const fromTs = from ? new Date(`${from}T00:00:00`).getTime() : null;
    const toTs = to ? new Date(`${to}T00:00:00`).getTime() + DAY : null;
    const min = minAmt ? parseFloat(minAmt) : null;
    const max = maxAmt ? parseFloat(maxAmt) : null;
    const list = Object.values(invoices).filter((i) => {
      const v = vendors[i.vendorId];
      if (t && !(i.id.toLowerCase().includes(t) || v.name.toLowerCase().includes(t) || (i.poNo ?? '').toLowerCase().includes(t) || i.vendorRef.toLowerCase().includes(t))) return false;
      if (statuses.size && !statuses.has(i.status)) return false;
      if (vendor && i.vendorId !== vendor) return false;
      if (fromTs && i.receivedAt < fromTs) return false;
      if (toTs && i.receivedAt >= toTs) return false;
      const usd = amountUSD(i);
      if (min !== null && !isNaN(min) && usd < min) return false;
      if (max !== null && !isNaN(max) && usd > max) return false;
      return true;
    });
    const dir = sort.dir === 'asc' ? 1 : -1;
    const val = (i: Invoice): string | number => {
      switch (sort.key) {
        case 'id':
          return i.id;
        case 'vendor':
          return vendors[i.vendorId].name;
        case 'amount':
          return amountUSD(i);
        case 'currency':
          return i.currency;
        case 'received':
          return i.receivedAt;
        case 'po':
          return i.poNo ?? '';
        case 'status':
          return i.status;
      }
    };
    return list.sort((a, b) => {
      const x = val(a);
      const y = val(b);
      return (x < y ? -1 : x > y ? 1 : 0) * dir;
    });
  }, [invoices, vendors, q, statuses, vendor, from, to, minAmt, maxAmt, sort]);

  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  const cur = Math.min(page, pages);
  const shown = rows.slice((cur - 1) * pageSize, cur * pageSize);

  const chips: { label: string; clear: () => void }[] = [];
  if (q) chips.push({ label: `Search: “${q}”`, clear: () => setQ('') });
  statuses.forEach((s) =>
    chips.push({
      label: `Status: ${s}`,
      clear: () => {
        const n = new Set(statuses);
        n.delete(s);
        setStatuses(n);
      },
    }),
  );
  if (vendor) chips.push({ label: `Vendor: ${vendors[vendor].name}`, clear: () => setVendor('') });
  if (from) chips.push({ label: `From ${from}`, clear: () => setFrom('') });
  if (to) chips.push({ label: `To ${to}`, clear: () => setTo('') });
  if (minAmt) chips.push({ label: `Min ${fmtMoney(parseFloat(minAmt) || 0, 'USD', { noCents: true })}`, clear: () => setMinAmt('') });
  if (maxAmt) chips.push({ label: `Max ${fmtMoney(parseFloat(maxAmt) || 0, 'USD', { noCents: true })}`, clear: () => setMaxAmt('') });
  const clearAll = () => {
    setQ('');
    setStatuses(new Set());
    setVendor('');
    setFrom('');
    setTo('');
    setMinAmt('');
    setMaxAmt('');
  };

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    Object.values(invoices).forEach((i) => (c[i.status] = (c[i.status] ?? 0) + 1));
    return c;
  }, [invoices]);

  const Th = ({ k, children, className }: { k: SortKey; children: ReactNode; className?: string }) => (
    <th className={cx('th cursor-pointer select-none whitespace-nowrap hover:text-ink', className)} onClick={() => setSort((s) => ({ key: k, dir: s.key === k && s.dir === 'desc' ? 'asc' : 'desc' }))}>
      <span className="inline-flex items-center gap-1">
        {children}
        {sort.key === k ? sort.dir === 'asc' ? <ArrowUp size={12} /> : <ArrowDown size={12} /> : <ChevronsUpDown size={12} className="opacity-40" />}
      </span>
    </th>
  );

  return (
    <div className="px-8 pb-10 pt-7">
      <div className="flex items-end justify-between">
        <div>
          <MonoLabel>Invoice Inbox</MonoLabel>
          <h1 className="mt-1 text-[28px] font-extrabold">All supplier invoices</h1>
          <p className="mt-1 text-[13.5px] text-muted">Every invoice the agent has received in the last 14 days. Click a row to open it.</p>
        </div>
        <div className="flex gap-2">
          {STATUSES.map((s) => (
            <button
              type="button"
              key={s}
              onClick={() => {
                setStatuses(new Set([s]));
                setPage(1);
              }}
              className="rounded-ctl border border-line bg-surface px-3 py-1.5 text-left shadow-card transition-colors hover:border-primary-soft-border"
            >
              <div className="font-mono text-[10px] uppercase tracking-[0.1em] text-label">{s}</div>
              <div className="font-display text-[17px] font-bold text-ink">{counts[s] ?? 0}</div>
            </button>
          ))}
        </div>
      </div>

      <div className="card mt-5">
        <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-3">
          <div className="relative w-[210px]">
            <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
            <input
              className="input pl-9"
              placeholder="Search invoice, vendor, PO, ref"
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setPage(1);
              }}
            />
          </div>
          <StatusFilter
            value={statuses}
            onChange={(v) => {
              setStatuses(v);
              setPage(1);
            }}
          />
          <select
            className="input w-[170px] cursor-pointer"
            value={vendor}
            onChange={(e) => {
              setVendor(e.target.value);
              setPage(1);
            }}
            aria-label="Vendor"
          >
            <option value="">All vendors</option>
            {Object.values(vendors)
              .sort((a, b) => a.name.localeCompare(b.name))
              .map((v) => (
                <option key={v.id} value={v.id}>
                  {v.name}
                </option>
              ))}
          </select>
          <div className="flex items-center gap-1.5">
            <input type="date" className="input w-[136px] px-2" value={from} max={to || undefined} onChange={(e) => { setFrom(e.target.value); setPage(1); }} aria-label="Received from" />
            <span className="text-muted">–</span>
            <input type="date" className="input w-[136px] px-2" value={to} min={from || undefined} max={isoDay(Date.now())} onChange={(e) => { setTo(e.target.value); setPage(1); }} aria-label="Received to" />
          </div>
          <div className="flex items-center gap-1.5">
            <input className="input w-[80px]" inputMode="decimal" placeholder="Min $" value={minAmt} onChange={(e) => { setMinAmt(e.target.value.replace(/[^\d.]/g, '')); setPage(1); }} aria-label="Minimum amount (USD)" />
            <span className="text-muted">–</span>
            <input className="input w-[80px]" inputMode="decimal" placeholder="Max $" value={maxAmt} onChange={(e) => { setMaxAmt(e.target.value.replace(/[^\d.]/g, '')); setPage(1); }} aria-label="Maximum amount (USD)" />
          </div>
        </div>

        {chips.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
            {chips.map((c) => (
              <span key={c.label} className="inline-flex items-center gap-1 rounded-full border border-primary-soft-border bg-primary-soft py-0.5 pl-2.5 pr-1 text-[12px] text-primary">
                {c.label}
                <button type="button" onClick={() => { c.clear(); setPage(1); }} className="rounded-full p-0.5 hover:bg-white" aria-label={`Remove ${c.label}`}>
                  <X size={12} />
                </button>
              </span>
            ))}
            <button type="button" onClick={clearAll} className="ml-1 text-[12.5px] font-medium text-primary hover:underline">
              Clear all
            </button>
          </div>
        )}

        <div className="overflow-x-auto">
          <table className="w-full min-w-[980px] border-collapse">
            <thead>
              <tr>
                <Th k="id">Invoice #</Th>
                <Th k="vendor">Vendor</Th>
                <Th k="amount" className="text-right">Amount</Th>
                <Th k="currency">Currency</Th>
                <Th k="received">Received</Th>
                <Th k="po">
                  <Term k="PO">PO</Term> #
                </Th>
                <Th k="status">Match status</Th>
                <th className="th">Agent action</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((i) => (
                <tr key={i.id} onClick={() => navigate(`/invoice/${i.id}`)} className={cx('cursor-pointer transition-colors hover:bg-subtle', i.status === 'Processing' && 'bg-[#F7F9FF]')}>
                  <td className="td whitespace-nowrap font-mono text-[12.5px] font-semibold text-ink">{i.id}</td>
                  <td className="td max-w-[220px]">
                    <div className="truncate font-medium text-ink">{vendors[i.vendorId].name}</div>
                    <div className="font-mono text-[11px] text-label">{i.vendorRef}</div>
                  </td>
                  <td className="td whitespace-nowrap text-right">
                    <Money amount={i.total} currency={i.currency} strong />
                  </td>
                  <td className="td">
                    <span className="rounded bg-subtle px-1.5 py-0.5 font-mono text-[11px] text-body">{i.currency}</span>
                  </td>
                  <td className="td whitespace-nowrap">
                    <div className="text-ink">{fmtDate(i.receivedAt)}</div>
                    <div className="font-mono text-[11px] text-label">{fmtTime(i.receivedAt)}</div>
                  </td>
                  <td className="td whitespace-nowrap font-mono text-[12px]">{i.poNo ?? <span className="text-bad-fg">none</span>}</td>
                  <td className="td whitespace-nowrap">
                    <StatusBadge inv={i} detailed={i.status !== 'Exception'} />
                  </td>
                  <td className="td max-w-[210px] truncate text-[12.5px] text-muted" title={agentActionText(i)}>
                    {agentActionText(i)}
                  </td>
                </tr>
              ))}
              {shown.length === 0 && (
                <tr>
                  <td colSpan={8} className="td py-14 text-center text-muted">
                    {chips.length > 0 ? (
                      <>
                        No invoices match these filters.{' '}
                        <button type="button" className="font-medium text-primary hover:underline" onClick={clearAll}>
                          Clear all filters
                        </button>
                      </>
                    ) : (
                      'No invoices yet. New invoices appear here as soon as they are received or uploaded.'
                    )}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="flex items-center justify-between border-t border-line px-4 py-3 text-[13px]">
          <span className="text-muted">
            Showing <b className="text-ink">{rows.length ? (cur - 1) * pageSize + 1 : 0}–{Math.min(cur * pageSize, rows.length)}</b> of <b className="text-ink">{rows.length}</b>
          </span>
          <div className="flex items-center gap-3">
            <label className="flex items-center gap-2 text-muted">
              Rows per page
              <select className="input h-8 w-[70px] cursor-pointer" value={pageSize} onChange={(e) => { setPageSize(Number(e.target.value)); setPage(1); }}>
                <option value={10}>10</option>
                <option value={25}>25</option>
              </select>
            </label>
            <div className="flex items-center gap-1">
              <Button size="sm" variant="secondary" disabled={cur <= 1} onClick={() => setPage(cur - 1)} icon={<ChevronLeft size={14} />} aria-label="Previous page" />
              {Array.from({ length: pages }, (_, k) => k + 1).map((p) => (
                <button type="button" key={p} onClick={() => setPage(p)} className={cx('h-8 min-w-[32px] rounded-ctl px-2 font-mono text-[12px]', p === cur ? 'bg-primary text-white' : 'text-body hover:bg-subtle')}>
                  {p}
                </button>
              ))}
              <Button size="sm" variant="secondary" disabled={cur >= pages} onClick={() => setPage(cur + 1)} icon={<ChevronRight size={14} />} aria-label="Next page" />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
