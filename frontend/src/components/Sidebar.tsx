import { BarChart3, BookOpen, Eye, FileUp, Inbox, LayoutDashboard, ListChecks, Lock, Mail, Menu, RotateCcw, Settings as SettingsIcon, Sparkles } from 'lucide-react';
import type { ReactNode } from 'react';
import { useStore } from '../store/store';
import { navigate } from '../router';
import { USERS } from '../data/people';
import { canAccess } from '../permissions';
import { Button, MonoLabel, Segmented, Tooltip, cx } from './ui';
import { isOpen } from '../agent/engine';
import type { Role } from '../types';
import type { Speed } from '../store/state';

export function Wordmark({ collapsed }: { collapsed?: boolean }) {
  if (collapsed) return <img src="/brand/xccelera-mark.svg" alt="Xccelera AI" className="h-[22px] w-auto" />;
  return <img src="/brand/xccelera-logo.svg" alt="Xccelera AI" className="block h-[26px] w-auto" />;
}

function NavItem({ icon, label, active, badge, badgeTone = 'blue', onClick, disabled, tooltip, collapsed }: { icon: ReactNode; label: string; active: boolean; badge?: number; badgeTone?: 'blue' | 'red'; onClick: () => void; disabled?: boolean; tooltip?: string; collapsed: boolean }) {
  const inner = (
    <button
      type="button"
      onClick={disabled ? undefined : onClick}
      aria-disabled={disabled}
      className={cx(
        'group flex w-full items-center gap-3 rounded-ctl px-3 py-1.5 text-left text-[14px] transition-all duration-150',
        active ? 'bg-surface font-semibold text-ink shadow-card' : 'text-body hover:bg-white/70',
        disabled && 'cursor-not-allowed opacity-60 hover:bg-transparent',
        collapsed && 'justify-center px-2',
      )}
    >
      <span className={cx('flex h-7 w-7 items-center justify-center rounded-lg transition-colors', active ? 'bg-primary-soft text-primary' : 'text-muted group-hover:text-ink')}>{icon}</span>
      {!collapsed && <span className="flex-1">{label}</span>}
      {!collapsed && disabled && <Lock size={14} className="text-muted" />}
      {!collapsed && !!badge && (
        <span className={cx('min-w-[22px] rounded-full px-1.5 py-0.5 text-center font-mono text-[11px] font-semibold', badgeTone === 'red' ? 'bg-[#C2312F] text-white' : 'border border-primary-soft-border bg-primary-soft text-primary')}>{badge}</span>
      )}
    </button>
  );
  if (tooltip || collapsed)
    return (
      <Tooltip content={tooltip ?? label} side="right" className="w-full">
        {inner}
      </Tooltip>
    );
  return inner;
}

export function Sidebar({ path, collapsed, onToggle, onOpenGuide }: { path: string; collapsed: boolean; onToggle: () => void; onOpenGuide: () => void }) {
  const role = useStore((s) => s.role);
  const setRole = useStore((s) => s.setRole);
  const speed = useStore((s) => s.speed);
  const setSpeed = useStore((s) => s.setSpeed);
  const reset = useStore((s) => s.reset);
  const syncStatus = useStore((s) => s.syncStatus);
  const serverVersion = useStore((s) => s.serverVersion);
  const processNewInvoice = useStore((s) => s.processNewInvoice);
  const openCount = useStore((s) => Object.values(s.invoices).filter(isOpen).length);
  const unread = useStore((s) => s.threads.filter((t) => t.unread).length);
  const toReview = useStore((s) => s.documents.filter((d) => d.status === 'needs_review').length);

  const is = (p: string) => (p === '/' ? path === '/' : path.startsWith(p));

  return (
    <aside className={cx('thin-scroll flex h-full shrink-0 flex-col overflow-y-auto overflow-x-hidden border-r border-line bg-sidebar transition-[width] duration-200', collapsed ? 'w-[76px]' : 'w-[280px]')}>
      <div className={cx('flex h-[60px] items-center gap-3 px-5', collapsed && 'justify-center px-0')}>
        <button type="button" onClick={onToggle} className="rounded-md p-1.5 text-body hover:bg-white" aria-label="Toggle sidebar">
          <Menu size={18} />
        </button>
        {!collapsed && (
          <button type="button" onClick={() => navigate('/')}>
            <Wordmark />
          </button>
        )}
      </div>

      {role === 'requester' ? (
        <div className={cx('px-4 pb-2 pt-1', collapsed && 'px-3')}>
          <div className={cx('flex items-center gap-3 rounded-card border border-dashed border-line-strong bg-surface/70 px-3.5 py-3', collapsed && 'justify-center px-0')}>
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-ok-bg text-ok-fg">
              <Eye size={17} />
            </span>
            {!collapsed && (
              <span>
                <span className="block text-[14px] font-semibold text-ink">Requester view</span>
                <span className="block text-[12px] text-muted">Read and answer AP requests only</span>
              </span>
            )}
          </div>
        </div>
      ) : (
      <div className={cx('px-4 pb-2 pt-1', collapsed && 'px-3')}>
        <Tooltip content={collapsed ? 'Process new invoice' : 'Simulates a new supplier invoice arriving in the AP mailbox (flow F1)'} side="right" className="w-full">
          <button
            type="button"
            onClick={() => {
              navigate('/inbox');
              void processNewInvoice();
            }}
            className={cx(
              'group flex w-full items-center gap-3 rounded-card border border-line bg-surface px-3.5 py-2.5 text-left shadow-card transition-all duration-150 hover:border-primary-soft-border hover:shadow-pop',
              collapsed && 'justify-center px-0',
            )}
          >
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary-soft text-primary transition-transform group-hover:scale-105">
              <Sparkles size={17} />
            </span>
            {!collapsed && (
              <span>
                <span className="block text-[14px] font-semibold text-ink">Process new invoice</span>
                <span className="block text-[12px] text-muted [@media(max-height:820px)]:hidden">Run the agent on an incoming PDF</span>
              </span>
            )}
          </button>
        </Tooltip>
      </div>
      )}

      <nav className={cx('shrink-0 px-4 pt-3', collapsed && 'px-3')}>
        {!collapsed && <MonoLabel className="mb-2 px-1">Workspace</MonoLabel>}
        {role === 'requester' ? (
        <div className="space-y-1">
          <NavItem collapsed={collapsed} icon={<Mail size={17} />} label="My requests" active onClick={() => navigate('/')} />
        </div>
        ) : (
        <div className="space-y-1">
          {canAccess(role, 'dashboard') && <NavItem collapsed={collapsed} icon={<LayoutDashboard size={17} />} label="Dashboard" active={is('/')} onClick={() => navigate('/')} />}
          {canAccess(role, 'inbox') && <NavItem collapsed={collapsed} icon={<Inbox size={17} />} label="Invoice Inbox" active={is('/inbox')} onClick={() => navigate('/inbox')} />}
          {canAccess(role, 'upload') && <NavItem collapsed={collapsed} icon={<FileUp size={17} />} label="Upload documents" active={is('/upload')} badge={toReview} onClick={() => navigate('/upload')} />}
          {canAccess(role, 'queue') && <NavItem collapsed={collapsed} icon={<ListChecks size={17} />} label="Exception Queue" active={is('/queue')} badge={openCount} onClick={() => navigate('/queue')} />}
          {canAccess(role, 'communications') && <NavItem collapsed={collapsed} icon={<Mail size={17} />} label="Communications" active={is('/communications')} badge={unread} badgeTone="red" onClick={() => navigate('/communications')} />}
          {canAccess(role, 'reports') && <NavItem collapsed={collapsed} icon={<BarChart3 size={17} />} label="Reports" active={is('/reports')} onClick={() => navigate('/reports')} />}
          {canAccess(role, 'settings') ? (
            <NavItem collapsed={collapsed} icon={<SettingsIcon size={17} />} label="Settings" active={is('/settings')} onClick={() => navigate('/settings')} />
          ) : (
            // Clerk: shown locked (not clickable); direct URL access is still blocked in App.tsx.
            <NavItem collapsed={collapsed} icon={<Lock size={16} />} label="Settings" active={false} onClick={() => undefined} disabled tooltip="Managed by manager" />
          )}
        </div>
        )}
      </nav>

      {!collapsed ? (
        <div className="mt-auto shrink-0 space-y-3 border-t border-line px-4 pb-3 pt-3">
          <div>
            <MonoLabel className="mb-1.5 px-1">Organisation</MonoLabel>
            <select className="input cursor-pointer" defaultValue="nw" aria-label="Organisation">
              <option value="nw">Northwind Manufacturing · AP</option>
            </select>
          </div>
          <div>
            <MonoLabel className="mb-1.5 px-1">Viewing as</MonoLabel>
            <select className="input cursor-pointer" value={role} onChange={(e) => setRole(e.target.value as Role)} aria-label="Viewing as">
              <option value="clerk">Priya Sharma · AP Clerk</option>
              <option value="manager">Daniel Weber · AP Manager</option>
              <option value="requester">Sophie Martin · Requester</option>
            </select>
            <p className="mt-1.5 px-1 text-[12px] leading-snug text-muted [@media(max-height:940px)]:hidden">{USERS[role].description}</p>
          </div>
          <div className="flex items-center justify-between gap-2 px-1">
            <Tooltip content="Scales every simulated agent delay">
              <span className="mono-label">Agent speed</span>
            </Tooltip>
            <Segmented<Speed>
              size="sm"
              value={speed}
              onChange={setSpeed}
              options={[
                { value: 1, label: '1x' },
                { value: 2, label: '2x' },
                { value: 4, label: '4x' },
              ]}
            />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <Button size="sm" icon={<BookOpen size={14} />} onClick={onOpenGuide}>
              Demo guide
            </Button>
            <Button size="sm" icon={<RotateCcw size={14} />} onClick={() => void reset()}>
              Reset demo
            </Button>
          </div>
          <Tooltip content="Data is stored by the prototype backend (server/data/db.json) and survives a page refresh" className="w-full">
            <div className="flex w-full items-center gap-1.5 px-1 font-mono text-[10.5px] text-label">
              <span className={cx('h-1.5 w-1.5 rounded-full', syncStatus === 'error' ? 'bg-bad-fg' : syncStatus === 'saving' ? 'animate-pulse bg-warn-fg' : 'bg-ok-fg')} />
              {syncStatus === 'error' ? 'Backend offline: changes not saved' : syncStatus === 'saving' ? 'Saving to backend…' : `Saved to backend · v${serverVersion}`}
            </div>
          </Tooltip>
        </div>
      ) : (
        <div className="mt-auto flex shrink-0 flex-col items-center gap-2 border-t border-line py-4">
          <Tooltip content="Demo guide" side="right">
            <button type="button" className="rounded-ctl border border-line bg-surface p-2 text-body hover:text-primary" onClick={onOpenGuide} aria-label="Demo guide">
              <BookOpen size={16} />
            </button>
          </Tooltip>
          <Tooltip content="Reset demo" side="right">
            <button type="button" className="rounded-ctl border border-line bg-surface p-2 text-body hover:text-primary" onClick={() => void reset()} aria-label="Reset demo">
              <RotateCcw size={16} />
            </button>
          </Tooltip>
        </div>
      )}
    </aside>
  );
}
