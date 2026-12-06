import { useMemo, useState } from 'react';
import { AlertTriangle, Bell, CheckCircle2, ChevronDown, Folder, Mail, Search, Settings2, UserRound, Zap } from 'lucide-react';
import { useStore } from '../store/store';
import { navigate } from '../router';
import { USERS } from '../data/people';
import { Avatar, StatusBadge, cx, usePopover, MonoLabel, Term } from './ui';
import { fmtMoney, fmtRelative } from '../agent/format';
import type { AppNotification, Role } from '../types';

const NOTIF_ICON: Record<AppNotification['kind'], JSX.Element> = {
  escalation: <AlertTriangle size={15} className="text-warn-fg" />,
  reply: <Mail size={15} className="text-primary" />,
  auto: <Zap size={15} className="text-ok-fg" />,
  approval: <CheckCircle2 size={15} className="text-ok-fg" />,
  rules: <Settings2 size={15} className="text-[#6D4AE0]" />,
};

function GlobalSearch() {
  const invoices = useStore((s) => s.invoices);
  const vendors = useStore((s) => s.vendors);
  const [q, setQ] = useState('');
  const { open, setOpen, ref } = usePopover();
  const [hi, setHi] = useState(0);

  const results = useMemo(() => {
    const t = q.trim().toLowerCase();
    if (!t) return [];
    return Object.values(invoices)
      .filter((i) => i.id.toLowerCase().includes(t) || vendors[i.vendorId].name.toLowerCase().includes(t) || (i.poNo ?? '').toLowerCase().includes(t) || i.vendorRef.toLowerCase().includes(t))
      .sort((a, b) => b.receivedAt - a.receivedAt)
      .slice(0, 8);
  }, [q, invoices, vendors]);

  const go = (id: string) => {
    navigate(`/invoice/${id}`);
    setQ('');
    setOpen(false);
  };

  return (
    <div ref={ref} className="relative w-full min-w-[220px] max-w-[380px]">
      <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
      <input
        className="input h-10 rounded-full pl-9 pr-16"
        placeholder="Search invoice #, vendor or PO #"
        value={q}
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
          setHi(0);
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') setHi((h) => Math.min(h + 1, results.length - 1));
          if (e.key === 'ArrowUp') setHi((h) => Math.max(h - 1, 0));
          if (e.key === 'Enter' && results[hi]) go(results[hi].id);
          if (e.key === 'Escape') setOpen(false);
        }}
      />
      <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 rounded border border-line bg-subtle px-1.5 font-mono text-[10px] text-muted">INV / PO</span>
      {open && q.trim() && (
        <div className="absolute left-0 right-0 top-12 z-50 overflow-hidden rounded-card border border-line bg-surface shadow-pop anim-slide-in">
          {results.length === 0 ? (
            <div className="px-4 py-5 text-center text-[13px] text-muted">No invoices match “{q}”</div>
          ) : (
            <ul className="py-1">
              {results.map((r, idx) => (
                <li key={r.id}>
                  <button
                    type="button"
                    onMouseEnter={() => setHi(idx)}
                    onClick={() => go(r.id)}
                    className={cx('flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left', idx === hi && 'bg-subtle')}
                  >
                    <span className="min-w-0">
                      <span className="block font-mono text-[12px] font-semibold text-ink">
                        {r.id} <span className="font-normal text-muted">· {r.poNo ?? 'no PO'}</span>
                      </span>
                      <span className="block truncate text-[12.5px] text-muted">
                        {vendors[r.vendorId].name} · {fmtMoney(r.total, r.currency)}
                      </span>
                    </span>
                    <StatusBadge inv={r} detailed={false} />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

function Notifications() {
  const notifications = useStore((s) => s.notifications);
  const markRead = useStore((s) => s.markNotificationRead);
  const markAll = useStore((s) => s.markAllNotificationsRead);
  const { open, setOpen, ref } = usePopover();
  const unread = notifications.filter((n) => !n.read).length;
  return (
    <div ref={ref} className="relative">
      <button type="button" onClick={() => setOpen(!open)} className="relative flex h-10 w-10 items-center justify-center rounded-full border border-line bg-surface text-body transition-colors hover:border-line-strong hover:text-ink" aria-label="Notifications">
        <Bell size={17} />
        {unread > 0 && <span className="absolute right-2 top-2 h-2.5 w-2.5 rounded-full border-2 border-white bg-[#C2312F]" />}
      </button>
      {open && (
        <div className="absolute right-0 top-12 z-50 w-[380px] overflow-hidden rounded-card border border-line bg-surface shadow-pop anim-slide-in">
          <div className="flex items-center justify-between border-b border-line px-4 py-3">
            <div>
              <MonoLabel>Notifications</MonoLabel>
              <div className="text-[13px] font-semibold text-ink">{unread} unread</div>
            </div>
            <button type="button" className="text-[12.5px] font-medium text-primary hover:underline disabled:text-muted disabled:no-underline" onClick={markAll} disabled={!unread}>
              Mark all read
            </button>
          </div>
          <ul className="thin-scroll max-h-[420px] overflow-y-auto">
            {notifications.slice(0, 20).map((n) => (
              <li key={n.id}>
                <button
                  type="button"
                  onClick={() => {
                    markRead(n.id);
                    setOpen(false);
                    navigate(n.link);
                  }}
                  className={cx('flex w-full gap-3 border-b border-line px-4 py-3 text-left transition-colors hover:bg-subtle', !n.read && 'bg-[#F7F9FF]')}
                >
                  <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-line bg-surface">{NOTIF_ICON[n.kind]}</span>
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center justify-between gap-2">
                      <span className="truncate text-[13px] font-semibold text-ink">{n.title}</span>
                      <span className="shrink-0 font-mono text-[10.5px] text-label">{fmtRelative(n.ts)}</span>
                    </span>
                    <span className="mt-0.5 block text-[12.5px] leading-snug text-muted">{n.body}</span>
                  </span>
                  {!n.read && <span className="mt-2 h-2 w-2 shrink-0 rounded-full bg-primary" />}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function RoleChip() {
  const role = useStore((s) => s.role);
  const setRole = useStore((s) => s.setRole);
  const { open, setOpen, ref } = usePopover();
  return (
    <div ref={ref} className="relative">
      <button type="button" onClick={() => setOpen(!open)} className="flex h-10 items-center gap-2 rounded-full border border-line bg-surface pl-3 pr-2.5 text-[13px] font-medium text-ink hover:border-line-strong">
        <UserRound size={15} className="text-muted" />
        {USERS[role].title}
        <ChevronDown size={14} className="text-muted" />
      </button>
      {open && (
        <div className="absolute right-0 top-12 z-50 w-[300px] rounded-card border border-line bg-surface p-2 shadow-pop anim-slide-in">
          <MonoLabel className="px-2 pb-1 pt-1">Viewing as</MonoLabel>
          {(['clerk', 'manager', 'requester'] as Role[]).map((r) => (
            <button
              type="button"
              key={r}
              onClick={() => {
                setRole(r);
                setOpen(false);
              }}
              className={cx('flex w-full items-center gap-3 rounded-ctl px-2 py-2 text-left hover:bg-subtle', role === r && 'bg-primary-soft')}
            >
              <Avatar initials={USERS[r].initials} size={30} />
              <span className="min-w-0 flex-1">
                <span className="block text-[13px] font-semibold text-ink">{USERS[r].name}</span>
                <span className="block text-[12px] text-muted">{USERS[r].title}</span>
              </span>
              {role === r && <CheckCircle2 size={16} className="text-primary" />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function UserMenu() {
  const role = useStore((s) => s.role);
  const { open, setOpen, ref } = usePopover();
  const u = USERS[role];
  return (
    <div ref={ref} className="relative">
      <button type="button" onClick={() => setOpen(!open)} className="rounded-full ring-offset-2 transition-shadow hover:ring-2 hover:ring-primary/30" aria-label="Account">
        <Avatar initials={u.initials} size={38} />
      </button>
      {open && (
        <div className="absolute right-0 top-12 z-50 w-[280px] rounded-card border border-line bg-surface p-4 shadow-pop anim-slide-in">
          <div className="flex items-center gap-3">
            <Avatar initials={u.initials} size={40} />
            <div>
              <div className="text-[14px] font-semibold text-ink">{u.name}</div>
              <div className="text-[12.5px] text-muted">{u.title} · Northwind Manufacturing</div>
            </div>
          </div>
          <div className="mt-3 rounded-ctl bg-subtle px-3 py-2 font-mono text-[11px] text-muted">{u.email}</div>
          <p className="mt-3 text-[12px] leading-snug text-muted">Demo mode: no login. Switch roles from the “Viewing as” control.</p>
        </div>
      )}
    </div>
  );
}

function ContextPill() {
  const { open, setOpen, ref } = usePopover();
  return (
    <div ref={ref} className="relative">
      <button type="button" onClick={() => setOpen(!open)} className="flex h-10 items-center gap-2 rounded-full border border-line bg-surface pl-3 pr-2.5 text-[13.5px] font-semibold text-ink shadow-card hover:border-line-strong">
        <Folder size={15} className="text-primary" />
        AP Invoice Exceptions
        <span className="chip-mono hidden min-[1400px]:inline-flex">Finance / Accounts Payable</span>
        <ChevronDown size={14} className="text-muted" />
      </button>
      {open && (
        <div className="absolute left-0 top-12 z-50 w-[340px] rounded-card border border-line bg-surface p-4 shadow-pop anim-slide-in">
          <MonoLabel>Workspace context</MonoLabel>
          <dl className="mt-2 space-y-2 text-[13px]">
            {[
              ['Workspace', 'AP Invoice Exceptions'],
              ['Function', <>Finance / <Term k="AP">Accounts Payable</Term></>],
              ['Entity', 'Northwind Manufacturing (US & EU)'],
              ['Source systems', 'ERP (mock), AP mailbox (mock)'],
              ['Agent mode', 'Human-in-the-loop · never pays'],
            ].map(([k, v]) => (
              <div key={String(k)} className="flex justify-between gap-3">
                <dt className="text-muted">{k}</dt>
                <dd className="text-right font-medium text-ink">{v}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}
    </div>
  );
}

export function TopBar() {
  const role = useStore((s) => s.role);
  return (
    <header className="sticky top-0 z-40 flex h-[64px] shrink-0 items-center justify-between gap-4 border-b border-line bg-surface px-6">
      <div className="flex min-w-0 flex-1 items-center gap-4">
        <ContextPill />
        {role !== 'requester' && <GlobalSearch />}
      </div>
      <div className="flex items-center gap-2.5">
        {role !== 'requester' && <Notifications />}
        <RoleChip />
        <UserMenu />
      </div>
    </header>
  );
}
