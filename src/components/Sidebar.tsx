import { BarChart3, Eye, Inbox, LayoutDashboard, ListChecks, Lock, LogOut, Mail, Menu, Settings as SettingsIcon, UploadCloud, UserCheck } from 'lucide-react';
import type { ReactNode } from 'react';
import { useStore } from '../store/store';
import { navigate } from '../router';
import { USERS } from '../data/people';
import { canAccess } from '../permissions';
import { Avatar, MonoLabel, Tooltip, cx } from './ui';
import { useLogout } from '../auth/hooks';
import { useAccounts } from '../auth/hooks';
import { isOpen } from '../agent/engine';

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

export function Sidebar({ path, collapsed, onToggle }: { path: string; collapsed: boolean; onToggle: () => void }) {
  const role = useStore((s) => s.role);
  const openCount = useStore((s) => Object.values(s.invoices).filter(isOpen).length);
  const unread = useStore((s) => s.threads.filter((t) => t.unread).length);

  const toReview = useStore((s) => s.documents.filter((d) => d.status === 'needs_review').length);
  const logout = useLogout();
  const pendingClerks = (useAccounts(role === 'manager').data ?? []).filter((u) => u.role === 'clerk' && u.status === 'pending').length;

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

      {role === 'requester' && (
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
          {canAccess(role, 'queue') && <NavItem collapsed={collapsed} icon={<ListChecks size={17} />} label="Exception Queue" active={is('/queue')} badge={openCount} onClick={() => navigate('/queue')} />}
          {canAccess(role, 'communications') && <NavItem collapsed={collapsed} icon={<Mail size={17} />} label="Communications" active={is('/communications')} badge={unread} badgeTone="red" onClick={() => navigate('/communications')} />}
          {canAccess(role, 'upload') && <NavItem collapsed={collapsed} icon={<UploadCloud size={17} />} label="Upload documents" badge={toReview} active={is('/upload')} onClick={() => navigate('/upload')} />}
          {canAccess(role, 'reports') && <NavItem collapsed={collapsed} icon={<BarChart3 size={17} />} label="Reports" active={is('/reports')} onClick={() => navigate('/reports')} />}
          {canAccess(role, 'approvals') && <NavItem collapsed={collapsed} icon={<UserCheck size={17} />} label="Access requests" active={is('/approvals')} badge={pendingClerks} badgeTone="red" onClick={() => navigate('/approvals')} />}
          {canAccess(role, 'settings') ? (
            <NavItem collapsed={collapsed} icon={<SettingsIcon size={17} />} label="Settings" active={is('/settings')} onClick={() => navigate('/settings')} />
          ) : (
            // Clerk: shown locked (not clickable); direct URL access is still blocked in App.tsx.
            <NavItem collapsed={collapsed} icon={<Lock size={16} />} label="Settings" active={false} onClick={() => undefined} disabled tooltip="Managed by manager" />
          )}
        </div>
        )}
      </nav>

      <div className={cx('mt-auto shrink-0 border-t border-line px-4 py-4', collapsed && 'flex justify-center px-2')}>
        {collapsed ? (
          <Tooltip content="Sign out" side="right">
            <button type="button" className="rounded-ctl border border-line bg-surface p-2 text-body hover:text-primary" onClick={logout} aria-label="Sign out">
              <LogOut size={16} />
            </button>
          </Tooltip>
        ) : (
          <div className="flex items-center gap-3">
            <Avatar initials={USERS[role].initials} size={34} />
            <div className="min-w-0 flex-1">
              <div className="truncate text-[13px] font-semibold text-ink">{USERS[role].name}</div>
              <div className="truncate text-[12px] text-muted">{USERS[role].title.replace(' (view only)', '')}</div>
            </div>
            <Tooltip content="Sign out">
              <button type="button" className="rounded-ctl p-2 text-muted hover:bg-white hover:text-ink" onClick={logout} aria-label="Sign out">
                <LogOut size={16} />
              </button>
            </Tooltip>
          </div>
        )}
      </div>
    </aside>
  );
}
