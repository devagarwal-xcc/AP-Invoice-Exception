import { useEffect, useLayoutEffect, useRef, useState, type ReactNode, type ButtonHTMLAttributes } from 'react';
import { createPortal } from 'react-dom';
import { Check, Clock, Loader2, X } from 'lucide-react';
import type { ConfidenceLevel, Currency, ExceptionType, Invoice } from '../types';
import { fmtAge, fmtMoney, fxNote, toUSD } from '../agent/format';
import { slaLevel, statusLabel } from '../agent/engine';

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(' ');

/* ---------------- Button ---------------- */
type Variant = 'primary' | 'secondary' | 'ghost' | 'destructive' | 'dashed' | 'soft';
export function Button({
  variant = 'secondary',
  size = 'md',
  icon,
  className,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: 'sm' | 'md' | 'lg'; icon?: ReactNode }) {
  const sizes = { sm: 'h-8 px-3 text-[12.5px] gap-1.5', md: 'h-9 px-3.5 text-[13.5px] gap-2', lg: 'h-11 px-5 text-[14px] gap-2' };
  const variants: Record<Variant, string> = {
    primary: 'bg-primary text-white hover:bg-primary-hover border border-primary hover:border-primary-hover shadow-card disabled:bg-[#9DB0F2] disabled:border-[#9DB0F2]',
    secondary: 'bg-surface text-ink border border-line-strong hover:bg-subtle disabled:text-muted',
    ghost: 'bg-transparent text-body hover:bg-subtle border border-transparent disabled:text-muted',
    destructive: 'bg-surface text-[#C2312F] border border-line-strong hover:border-[#C2312F] hover:bg-bad-bg disabled:text-muted disabled:hover:border-line-strong disabled:hover:bg-surface',
    dashed: 'bg-surface text-primary border border-dashed border-primary-soft-border hover:bg-primary-soft hover:border-primary disabled:text-muted',
    soft: 'bg-primary-soft text-primary border border-primary-soft-border hover:border-primary disabled:text-muted',
  };
  return (
    <button
      type="button"
      className={cx(
        'inline-flex shrink-0 select-none items-center justify-center whitespace-nowrap rounded-ctl font-medium transition-colors duration-150 disabled:cursor-not-allowed [&>svg]:shrink-0',
        sizes[size],
        variants[variant],
        className,
      )}
      {...rest}
    >
      {icon}
      {children}
    </button>
  );
}

/* ---------------- Badge ---------------- */
export type Tone = 'green' | 'amber' | 'blue' | 'red' | 'grey';
const TONES: Record<Tone, string> = {
  green: 'bg-ok-bg text-ok-fg',
  amber: 'bg-warn-bg text-warn-fg',
  blue: 'bg-info-bg text-info-fg',
  red: 'bg-bad-bg text-bad-fg',
  grey: 'bg-neutral-bg text-neutral-fg',
};
const DOTS: Record<Tone, string> = { green: 'bg-ok-fg', amber: 'bg-warn-fg', blue: 'bg-info-fg', red: 'bg-bad-fg', grey: 'bg-neutral-fg' };

export function Badge({ tone = 'grey', dot = true, children, className, spinner }: { tone?: Tone; dot?: boolean; children: ReactNode; className?: string; spinner?: boolean }) {
  return (
    <span className={cx('inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 text-[11.5px] font-medium', TONES[tone], className)}>
      {spinner ? <Loader2 size={11} className="animate-spin" /> : dot ? <span className={cx('h-1.5 w-1.5 rounded-full', DOTS[tone])} /> : null}
      {children}
    </span>
  );
}

export function statusTone(inv: Invoice): Tone {
  switch (inv.status) {
    case 'Matched':
      return 'green';
    case 'Exception':
      return inv.awaitingReply ? 'amber' : 'amber';
    case 'Processing':
      return 'blue';
    case 'On hold':
      return 'red';
    case 'Resolved':
      return 'green';
    case 'Rejected':
      return 'grey';
  }
}

export function StatusBadge({ inv, detailed = true }: { inv: Invoice; detailed?: boolean }) {
  const label = detailed ? statusLabel(inv) : inv.status;
  const main = inv.status;
  const tone = statusTone(inv);
  if (!detailed || label === main) return <Badge tone={tone} spinner={inv.status === 'Processing'}>{main}</Badge>;
  return (
    <Badge tone={tone} spinner={inv.status === 'Processing'}>
      {main === 'Resolved' || main === 'Rejected' ? label : <>{main}<span className="opacity-70">· {label}</span></>}
    </Badge>
  );
}

export function ConfidenceBadge({ level, value, compact }: { level: ConfidenceLevel; value?: number; compact?: boolean }) {
  const tone: Tone = level === 'High' ? 'green' : level === 'Med' ? 'amber' : 'red';
  return (
    <Badge tone={tone}>
      {compact ? level : `${level} confidence`}
      {value !== undefined && <span className="font-mono text-[10.5px] opacity-80">{value}%</span>}
    </Badge>
  );
}

const TYPE_STYLE: Record<ExceptionType, string> = {
  'Price variance': 'bg-[#EEF2FF] text-[#2F5BEA] border-[#C9D5FB]',
  'Qty mismatch': 'bg-[#F3F0FF] text-[#6D4AE0] border-[#DDD6FE]',
  'Missing GRN': 'bg-[#FFF4E0] text-[#B45309] border-[#F8DDAE]',
  'Missing PO': 'bg-[#FFF0EE] text-[#C2412F] border-[#FBD0C9]',
  Duplicate: 'bg-[#FDECEC] text-[#C2312F] border-[#F6C7C6]',
};
export function TypeBadge({ type }: { type: ExceptionType }) {
  return <span className={cx('inline-flex items-center whitespace-nowrap rounded-full border px-2 py-0.5 text-[11.5px] font-semibold', TYPE_STYLE[type])}>{type}</span>;
}

export function SlaAge({ inv, now }: { inv: Invoice; now: number }) {
  const lvl = slaLevel(inv, now);
  const cls = lvl === 'red' ? 'text-bad-fg' : lvl === 'amber' ? 'text-warn-fg' : 'text-muted';
  return (
    <Tooltip content={lvl === 'red' ? 'SLA breached: open for more than 5 days' : lvl === 'amber' ? 'SLA warning: open for more than 48h' : 'Within SLA (under 48h)'}>
      <span className={cx('inline-flex items-center gap-1 font-mono text-[11.5px]', cls)}>
        <Clock size={12} />
        {fmtAge(now - inv.receivedAt)}
      </span>
    </Tooltip>
  );
}

/* ---------------- Money ---------------- */
export function Money({ amount, currency, className, strong }: { amount: number; currency: Currency; className?: string; strong?: boolean }) {
  const text = fmtMoney(amount, currency);
  if (currency === 'USD') return <span className={cx(strong && 'font-semibold text-ink', 'tabular-nums', className)}>{text}</span>;
  return (
    <Tooltip content={`≈ ${fmtMoney(toUSD(amount, currency), 'USD')} · ${fxNote(currency)}`}>
      <span className={cx(strong && 'font-semibold text-ink', 'cursor-help tabular-nums underline decoration-dotted decoration-line-strong underline-offset-4', className)}>{text}</span>
    </Tooltip>
  );
}

/* ---------------- Tooltip (portal, fixed) ---------------- */
export function Tooltip({ content, children, side = 'top', className }: { content: ReactNode; children: ReactNode; side?: 'top' | 'bottom' | 'right'; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null);
  const show = () => {
    const r = ref.current?.getBoundingClientRect();
    if (!r) return;
    if (side === 'bottom') setPos({ x: r.left + r.width / 2, y: r.bottom + 8 });
    else if (side === 'right') setPos({ x: r.right + 8, y: r.top + r.height / 2 });
    else setPos({ x: r.left + r.width / 2, y: r.top - 8 });
  };
  if (!content) return <>{children}</>;
  return (
    <span ref={ref} onMouseEnter={show} onMouseLeave={() => setPos(null)} onFocus={show} onBlur={() => setPos(null)} className={cx('inline-flex', className)}>
      {children}
      {pos &&
        createPortal(
          <div
            className="pointer-events-none fixed z-[100] max-w-[280px] rounded-lg bg-[#0E0F14] px-2.5 py-1.5 text-[12px] font-normal normal-case leading-snug tracking-normal text-white shadow-pop anim-fade-in"
            style={{
              left: pos.x,
              top: pos.y,
              transform: side === 'bottom' ? 'translate(-50%, 0)' : side === 'right' ? 'translate(0, -50%)' : 'translate(-50%, -100%)',
            }}
          >
            {content}
          </div>,
          document.body,
        )}
    </span>
  );
}

/* ---------------- Glossary terms ---------------- */
export const GLOSSARY: Record<string, string> = {
  AP: 'Accounts Payable: the team that processes and pays supplier invoices.',
  PO: 'Purchase Order: the approved order sent to the supplier, with agreed quantities and unit prices.',
  GRN: 'Goods Received Note: the warehouse or requester confirmation that goods or services were delivered.',
  '3-way match': 'Comparing the PO, the GRN and the invoice line by line. Quantities and prices must agree within tolerance.',
  Exception: 'An invoice that fails the 3-way match or another check and needs action before it can be released.',
  Tolerance: 'The allowed difference between invoice and PO. A line passes if it is within EITHER the % limit or the fixed amount limit.',
  HITL: 'Human-in-the-loop: the agent proposes, a person approves. The agent can propose, hold or escalate, and never pays.',
};
export function Term({ k, children }: { k: keyof typeof GLOSSARY | string; children?: ReactNode }) {
  return (
    <Tooltip content={<><b className="font-semibold">{k}</b>: {GLOSSARY[k]}</>}>
      <span className="cursor-help underline decoration-dotted decoration-[#9AA0B4] underline-offset-[3px]">{children ?? k}</span>
    </Tooltip>
  );
}

/* ---------------- Misc ---------------- */
export function MonoLabel({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx('mono-label', className)}>{children}</div>;
}

export function Card({ children, className, title, label, action, pad = true }: { children: ReactNode; className?: string; title?: ReactNode; label?: string; action?: ReactNode; pad?: boolean }) {
  return (
    <section className={cx('card', className)}>
      {(title || label || action) && (
        <header className="flex items-start justify-between gap-3 px-5 pb-1 pt-4">
          <div>
            {label && <MonoLabel className="mb-1">{label}</MonoLabel>}
            {title && <h3 className="text-[15.5px] font-bold">{title}</h3>}
          </div>
          {action}
        </header>
      )}
      <div className={pad ? 'px-5 pb-5 pt-3' : ''}>{children}</div>
    </section>
  );
}

export function Segmented<T extends string | number>({ value, options, onChange, size = 'md' }: { value: T; options: { value: T; label: ReactNode }[]; onChange: (v: T) => void; size?: 'sm' | 'md' }) {
  return (
    <div className={cx('inline-flex rounded-ctl bg-subtle p-0.5', size === 'sm' ? 'text-[12px]' : 'text-[13px]')}>
      {options.map((o) => (
        <button
          type="button"
          key={String(o.value)}
          onClick={() => onChange(o.value)}
          className={cx(
            'rounded-[8px] font-medium transition-all duration-150',
            size === 'sm' ? 'px-2.5 py-1' : 'px-3.5 py-1.5',
            value === o.value ? 'bg-surface text-ink shadow-card' : 'text-muted hover:text-ink',
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label?: string }) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} onClick={() => onChange(!checked)} className={cx('relative h-6 w-11 rounded-full transition-colors duration-150', checked ? 'bg-primary' : 'bg-line-strong')}>
      <span className={cx('absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all duration-150', checked ? 'left-[22px]' : 'left-0.5')} />
    </button>
  );
}

export function Checkbox({ checked, onChange, disabled, indeterminate }: { checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; indeterminate?: boolean }) {
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={indeterminate ? 'mixed' : checked}
      disabled={disabled}
      onClick={(e) => {
        e.stopPropagation();
        onChange(!checked);
      }}
      className={cx(
        'flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-[5px] border transition-colors duration-150',
        checked || indeterminate ? 'border-primary bg-primary text-white' : 'border-line-strong bg-surface hover:border-primary',
        disabled && 'cursor-not-allowed opacity-40',
      )}
    >
      {checked && <Check size={12} strokeWidth={3} />}
      {!checked && indeterminate && <span className="h-0.5 w-2 rounded bg-white" />}
    </button>
  );
}

export function Avatar({ initials, size = 32 }: { initials: string; size?: number }) {
  return (
    <span className="inline-flex shrink-0 items-center justify-center rounded-full bg-[var(--avatar)] font-semibold text-white" style={{ width: size, height: size, fontSize: size * 0.38 }}>
      {initials}
    </span>
  );
}

export function Glow({ intensity = 1, className }: { intensity?: number; className?: string }) {
  return (
    <div className={cx('pointer-events-none absolute inset-0 -z-10 overflow-hidden', className)} aria-hidden>
      <div className="glow-blob" style={{ width: 520, height: 380, left: '-6%', top: '-30%', background: 'var(--glow-blue)', opacity: 0.45 * intensity }} />
      <div className="glow-blob" style={{ width: 460, height: 340, left: '38%', top: '-40%', background: 'var(--glow-lavender)', opacity: 0.35 * intensity }} />
      <div className="glow-blob" style={{ width: 480, height: 360, right: '-8%', top: '-10%', background: 'var(--glow-peach)', opacity: 0.4 * intensity }} />
      <div className="dot-grid" />
    </div>
  );
}

export function EmptyState({ icon, title, body, action }: { icon: ReactNode; title: string; body: string; action?: ReactNode }) {
  return (
    <div className="glow-wrap relative overflow-hidden rounded-card px-6 py-14 text-center">
      <Glow intensity={0.5} />
      <div className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-full border border-line bg-surface text-primary shadow-card">{icon}</div>
      <h4 className="text-[15px] font-bold">{title}</h4>
      <p className="mx-auto mt-1 max-w-sm text-[13px] text-muted">{body}</p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/* ---------------- Modal + Drawer ---------------- */
export function Modal({ open, onClose, title, children, footer, width = 480, label }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; footer?: ReactNode; width?: number; label?: string }) {
  useEffect(() => {
    if (!open) return;
    const on = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', on);
    return () => window.removeEventListener('keydown', on);
  }, [open, onClose]);
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-[80] flex items-center justify-center bg-[#0E0F14]/25 p-6 backdrop-blur-[2px] anim-fade-in" onMouseDown={onClose}>
      <div className="card w-full shadow-pop anim-slide-up" style={{ maxWidth: width }} onMouseDown={(e) => e.stopPropagation()} role="dialog" aria-modal>
        <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
          <div>
            {label && <MonoLabel className="mb-1">{label}</MonoLabel>}
            <h3 className="text-[16px] font-bold">{title}</h3>
          </div>
          <button type="button" onClick={onClose} className="rounded-md p-1 text-muted hover:bg-subtle hover:text-ink" aria-label="Close">
            <X size={18} />
          </button>
        </div>
        <div className="px-5 py-4">{children}</div>
        {footer && <div className="flex justify-end gap-2 border-t border-line bg-[#FCFCFD] px-5 py-3 rounded-b-card">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

export function Drawer({ open, onClose, title, label, children, width = 460 }: { open: boolean; onClose: () => void; title: ReactNode; label?: string; children: ReactNode; width?: number }) {
  useEffect(() => {
    if (!open) return;
    const on = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', on);
    return () => window.removeEventListener('keydown', on);
  }, [open, onClose]);
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-[70] bg-[#0E0F14]/20 anim-fade-in" onMouseDown={onClose}>
      <aside className="absolute right-0 top-0 flex h-full flex-col border-l border-line bg-surface shadow-pop anim-drawer-in" style={{ width }} onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between border-b border-line px-6 py-5">
          <div>
            {label && <MonoLabel className="mb-1">{label}</MonoLabel>}
            <h3 className="text-[18px] font-bold">{title}</h3>
          </div>
          <button type="button" onClick={onClose} className="rounded-md p-1 text-muted hover:bg-subtle hover:text-ink" aria-label="Close">
            <X size={18} />
          </button>
        </div>
        <div className="thin-scroll flex-1 overflow-y-auto px-6 py-5">{children}</div>
      </aside>
    </div>,
    document.body,
  );
}

/* ---------------- Popover (click-outside) ---------------- */
export function usePopover() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const on = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', on);
    return () => document.removeEventListener('mousedown', on);
  }, [open]);
  return { open, setOpen, ref };
}

export function useNow(interval = 30_000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), interval);
    return () => clearInterval(t);
  }, [interval]);
  return now;
}

export function Field({ label, children, hint }: { label: ReactNode; children: ReactNode; hint?: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[12.5px] font-medium text-ink">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[12px] text-muted">{hint}</span>}
    </label>
  );
}

export function useAutoHeight(value: string) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${el.scrollHeight + 2}px`;
  }, [value]);
  return ref;
}
