import { useEffect } from 'react';
import { ArrowRight, Bot, Check, CheckCircle2, Copy, Info, AlertTriangle, PlayCircle, ShieldAlert, Sparkles, X, XCircle, Loader2, PackageCheck, BadgeEuro } from 'lucide-react';
import { useStore } from '../store/store';
import { runFlow, type FlowId } from '../demo/autoRun';
import { navigate } from '../router';
import { Button, Drawer, MonoLabel, cx } from './ui';
import type { Toast } from '../types';

/* ---------------- Toasts ---------------- */
const TOAST_STYLE: Record<Toast['tone'], { border: string; icon: JSX.Element }> = {
  success: { border: 'border-l-[#15803D]', icon: <CheckCircle2 size={17} className="text-ok-fg" /> },
  info: { border: 'border-l-[#2F5BEA]', icon: <Info size={17} className="text-primary" /> },
  warning: { border: 'border-l-[#B45309]', icon: <AlertTriangle size={17} className="text-warn-fg" /> },
  error: { border: 'border-l-[#C2312F]', icon: <XCircle size={17} className="text-bad-fg" /> },
};

function ToastItem({ t }: { t: Toast }) {
  const dismiss = useStore((s) => s.dismissToast);
  useEffect(() => {
    const h = setTimeout(() => dismiss(t.id), 4800);
    return () => clearTimeout(h);
  }, [t.id, dismiss]);
  const st = TOAST_STYLE[t.tone];
  return (
    <div className={cx('pointer-events-auto flex w-[360px] gap-3 rounded-card border border-l-4 border-line bg-surface px-4 py-3 shadow-pop anim-slide-up', st.border)}>
      <span className="mt-0.5">{st.icon}</span>
      <div className="min-w-0 flex-1">
        <div className="text-[13.5px] font-semibold text-ink">{t.title}</div>
        {t.message && <div className="mt-0.5 text-[12.5px] leading-snug text-muted">{t.message}</div>}
      </div>
      <button type="button" onClick={() => dismiss(t.id)} className="h-fit rounded p-0.5 text-muted hover:bg-subtle hover:text-ink" aria-label="Dismiss">
        <X size={14} />
      </button>
    </div>
  );
}

export function Toaster() {
  const toasts = useStore((s) => s.toasts);
  return (
    <div className="pointer-events-none fixed bottom-24 right-6 z-[90] flex flex-col gap-2">
      {toasts.map((t) => (
        <ToastItem key={t.id} t={t} />
      ))}
    </div>
  );
}

/* ---------------- Agent processing card ---------------- */
export const PROCESS_STEPS = ['Reading invoice', 'Matching PO', 'Checking GRN', 'Diagnosing'];

export function StepList({ steps, current, done }: { steps: string[]; current: number; done: boolean }) {
  return (
    <ol className="space-y-1.5">
      {steps.map((label, i) => {
        const complete = done || i < current;
        const active = !done && i === current;
        return (
          <li key={label} className={cx('flex items-center gap-2.5 rounded-lg px-2 py-1.5 text-[13px] transition-colors', active && 'shimmer text-ink', complete ? 'text-ink' : !active && 'text-muted')}>
            <span
              className={cx(
                'flex h-5 w-5 items-center justify-center rounded-full border transition-all duration-200',
                complete ? 'border-primary bg-primary text-white' : active ? 'border-primary text-primary' : 'border-line-strong text-transparent',
              )}
            >
              {complete ? <Check size={12} strokeWidth={3} /> : active ? <Loader2 size={11} className="animate-spin" /> : null}
            </span>
            {label}
            {active && <span className="ml-auto font-mono text-[10.5px] text-label">running</span>}
          </li>
        );
      })}
    </ol>
  );
}

export function ProcessingCard() {
  const p = useStore((s) => s.processing);
  const inv = useStore((s) => (s.processing ? s.invoices[s.processing.invoiceId] : undefined));
  const vendor = useStore((s) => (inv ? s.vendors[inv.vendorId] : undefined));
  const dismiss = useStore((s) => s.dismissProcessing);
  if (!p || !inv || !vendor) return null;
  return (
    <div className="fixed right-6 top-[80px] z-[60] w-[360px] overflow-hidden rounded-card border border-line bg-surface shadow-pop anim-slide-in">
      <div className="flex items-start justify-between border-b border-line px-4 py-3">
        <div className="flex items-center gap-2.5">
          <span className={cx('flex h-8 w-8 items-center justify-center rounded-lg', p.done ? 'bg-ok-bg text-ok-fg' : 'bg-primary-soft text-primary')}>
            {p.done ? <CheckCircle2 size={17} /> : <Bot size={17} />}
          </span>
          <div>
            <MonoLabel>{p.done ? 'Agent finished' : 'Agent at work'}</MonoLabel>
            <div className="font-mono text-[12.5px] font-semibold text-ink">
              {inv.id} · {vendor.name}
            </div>
          </div>
        </div>
        <button type="button" onClick={dismiss} className="rounded p-1 text-muted hover:bg-subtle hover:text-ink" aria-label="Close">
          <X size={15} />
        </button>
      </div>
      <div className="px-3 py-3">
        <StepList steps={PROCESS_STEPS} current={p.step} done={p.done} />
      </div>
      {p.done && p.result && (
        <div className="border-t border-line px-4 py-3 anim-fade-in">
          <div className={cx('rounded-ctl px-3 py-2 text-[12.5px] leading-snug', p.tone === 'warning' ? 'bg-warn-bg text-warn-fg' : 'bg-ok-bg text-ok-fg')}>{p.result}</div>
          <div className="mt-3 flex justify-end gap-2">
            <Button size="sm" variant="ghost" onClick={dismiss}>
              Dismiss
            </Button>
            <Button
              size="sm"
              variant="primary"
              icon={<ArrowRight size={14} />}
              onClick={() => {
                navigate(`/invoice/${inv.id}`);
                dismiss();
              }}
            >
              Open invoice
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

/* ---------------- Demo guide ---------------- */
export function DemoGuide({ open, onClose }: { open: boolean; onClose: () => void }) {
  const invoices = useStore((s) => s.invoices);
  const role = useStore((s) => s.role);
  const setRole = useStore((s) => s.setRole);
  const processNewInvoice = useStore((s) => s.processNewInvoice);
  const reset = useStore((s) => s.reset);
  const autoCount = Object.keys(invoices).filter((k) => Number(k.slice(4)) > 2229).length;

  const done = {
    F1: autoCount > 0,
    F2: invoices['INV-2207']?.status === 'Resolved',
    F3: invoices['INV-2209']?.status === 'Matched',
    F4: invoices['INV-2210']?.status === 'Rejected',
    F5: invoices['INV-2215']?.approval === 'manager',
  };

  const flows = [
    {
      id: 'F1',
      icon: <Sparkles size={16} />,
      title: 'Auto-resolve',
      desc: 'A new Brightline Packaging invoice ($3,240.00) arrives. The agent finds a +1.5% variance, within the 2% tolerance, and auto-approves it.',
      steps: 'Click Run → watch the agent steps → Inbox row turns Matched → Activity feed and KPIs update.',
      cta: 'Run',
      run: () => {
        navigate('/inbox');
        void processNewInvoice();
        onClose();
      },
    },
    {
      id: 'F2',
      icon: <BadgeEuro size={16} />,
      title: 'Price variance',
      desc: 'INV-2207, Acme Fasteners: M8 hex bolts at €4.20 vs PO €4.00 (+5%). Edit the drafted query, send it, then simulate the supplier reply.',
      steps: 'Edit email → Approve & Send → Communications → Simulate reply → credit note CN-0912 → Resolved.',
      auto: 'F2' as FlowId,
      cta: 'Go to',
      run: () => {
        navigate('/invoice/INV-2207');
        onClose();
      },
    },
    {
      id: 'F3',
      icon: <PackageCheck size={16} />,
      title: 'Missing GRN',
      desc: 'INV-2209, Nordic Office Supplies ($1,860.00) has no goods receipt. The agent drafts a delivery confirmation request to Sophie Martin.',
      steps: 'Approve & Send → Communications → Simulate reply, or switch to Sophie and click Confirm delivery → GRN-5530 posted → Matched.',
      auto: 'F3' as FlowId,
      cta: 'Go to',
      run: () => {
        if (role === 'requester') setRole('clerk');
        navigate('/invoice/INV-2209');
        onClose();
      },
      extra: (
        <Button
          size="sm"
          variant="ghost"
          onClick={() => {
            setRole('requester');
            navigate('/');
            onClose();
          }}
        >
          View as Sophie
        </Button>
      ),
    },
    {
      id: 'F4',
      icon: <Copy size={16} />,
      title: 'Duplicate',
      desc: 'INV-2210, Vertex Logistics, matches INV-2198: same vendor, same $4,575.00, same invoice date. The agent has put it on hold.',
      steps: 'Review the side-by-side comparison → Confirm duplicate → Rejected → Duplicates prevented +1.',
      auto: 'F4' as FlowId,
      cta: 'Go to',
      run: () => {
        navigate('/invoice/INV-2210');
        onClose();
      },
    },
    {
      id: 'F5',
      icon: <ShieldAlert size={16} />,
      title: 'High-value escalation',
      desc: 'INV-2215, Helios Industrial Supply, $12,000.00 with a +3.2% variance. It is over the $5,000 threshold, so the agent escalates it to the manager.',
      steps: 'As Priya: “Requires manager approval” → switch to Daniel → Queue shows it pinned → Approve.',
      auto: 'F5' as FlowId,
      cta: 'Go to',
      run: () => {
        navigate('/queue');
        onClose();
      },
      extra: role === 'clerk' ? (
        <Button size="sm" variant="ghost" onClick={() => setRole('manager')}>
          Switch to Daniel
        </Button>
      ) : null,
    },
  ];

  return (
    <Drawer open={open} onClose={onClose} title="Demo flows" label="Demo guide" width={480}>
      <p className="mb-4 text-[13px] leading-relaxed text-muted">
        Five end-to-end flows are seeded and ready. <b className="text-ink">Run</b> plays a flow automatically, narrating each step; <b className="text-ink">Go to</b> takes you to the starting screen so you can click through yourself. The agent proposes, holds or escalates. It never pays.
      </p>
      <div className="space-y-3">
        {flows.map((f) => (
          <div key={f.id} className="rounded-card border border-line bg-surface p-4 shadow-card">
            <div className="flex items-start gap-3">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary-soft text-primary">{f.icon}</span>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="chip-mono">{f.id}</span>
                  <span className="text-[14px] font-bold text-ink">{f.title}</span>
                  {done[f.id as keyof typeof done] && (
                    <span className="ml-auto inline-flex items-center gap-1 rounded-full bg-ok-bg px-2 py-0.5 text-[11px] font-medium text-ok-fg">
                      <Check size={11} /> Done
                    </span>
                  )}
                </div>
                <p className="mt-1.5 text-[12.5px] leading-snug text-body">{f.desc}</p>
                <p className="mt-1.5 font-mono text-[11px] leading-relaxed text-label">{f.steps}</p>
                <div className="mt-3 flex flex-wrap gap-2">
                  {'auto' in f && f.auto ? (
                    <>
                      <Button
                        size="sm"
                        variant="primary"
                        icon={<PlayCircle size={14} />}
                        onClick={() => {
                          onClose();
                          void runFlow(f.auto as FlowId);
                        }}
                      >
                        Run
                      </Button>
                      <Button size="sm" onClick={f.run}>
                        Go to (do it yourself)
                      </Button>
                    </>
                  ) : (
                    <Button size="sm" variant="primary" icon={<PlayCircle size={14} />} onClick={f.run}>
                      {f.cta}
                    </Button>
                  )}
                  {f.extra}
                </div>
              </div>
            </div>
          </div>
        ))}
      </div>
      <div className="mt-5 rounded-card border border-dashed border-line-strong p-4 text-[12.5px] text-muted">
        Tip: set agent speed to 2x or 4x in the sidebar for faster demos. Use <b className="text-ink">Reset demo</b> to run the flows again from a clean state.
        <div className="mt-3">
          <Button size="sm" onClick={reset}>
            Reset demo now
          </Button>
        </div>
      </div>
    </Drawer>
  );
}
