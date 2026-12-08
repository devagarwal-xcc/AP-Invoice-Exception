import { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, Hand, Undo2, XCircle } from 'lucide-react';
import { Button, Field, Modal, cx } from './ui';
import { useStore, type OverrideAlt } from '../store/store';
import type { Invoice } from '../types';
import { fmtMoney } from '../agent/format';

export type DialogKind = 'reject' | 'override' | 'escalate' | 'hold' | 'notDuplicate' | null;

function useReset(open: boolean, fn: () => void) {
  useEffect(() => {
    if (open) fn();
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
}

export function RejectDialog({ inv, open, onClose }: { inv: Invoice | null; open: boolean; onClose: () => void }) {
  const reject = useStore((s) => s.reject);
  const [reason, setReason] = useState('');
  useReset(open, () => setReason(''));
  if (!inv) return null;
  const ok = reason.trim().length > 0;
  return (
    <Modal
      open={open}
      onClose={onClose}
      label={inv.id}
      title="Reject agent recommendation"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            disabled={!ok}
            icon={<XCircle size={15} />}
            onClick={() => {
              reject(inv.id, reason.trim());
              onClose();
            }}
          >
            Reject &amp; move to manual review
          </Button>
        </>
      }
    >
      <div className="mb-3 rounded-ctl border border-line bg-subtle px-3 py-2 text-[13px]">
        <span className="text-muted">Agent recommended: </span>
        <b className="text-ink">{inv.cls?.recommendedAction}</b>
      </div>
      <Field label="Reason (required)" hint="Rejections count against the agent acceptance rate and are written to the audit trail.">
        <textarea autoFocus className="input h-24 resize-none py-2" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Supplier already agreed a price change by phone; needs a PO amendment instead" />
      </Field>
    </Modal>
  );
}

export function OverrideDialog({ inv, open, onClose }: { inv: Invoice | null; open: boolean; onClose: () => void }) {
  const override = useStore((s) => s.override);
  const role = useStore((s) => s.role);
  const threshold = useStore((s) => s.settings.managerThreshold);
  const [alt, setAlt] = useState<OverrideAlt | null>(null);
  const [reason, setReason] = useState('');
  useReset(open, () => {
    setAlt(null);
    setReason('');
  });
  if (!inv) return null;
  const overLimit = role === 'clerk' && (inv.cls?.amountUSD ?? 0) > threshold;
  const options: { v: OverrideAlt; label: string; desc: string; icon: JSX.Element; disabled?: boolean }[] = [
    {
      v: 'approve',
      label: 'Approve as is',
      desc: overLimit ? `Requires manager approval (over ${fmtMoney(threshold, 'USD', { noCents: true })})` : 'Accept the invoice despite the exception and approve it for payment release',
      icon: <CheckCircle2 size={16} />,
      disabled: overLimit,
    },
    { v: 'reject', label: 'Reject invoice', desc: 'Reject the invoice back to the supplier', icon: <XCircle size={16} /> },
    { v: 'resolve', label: 'Mark as resolved', desc: 'Close the exception: it was resolved outside this tool', icon: <Undo2 size={16} /> },
  ];
  const ok = !!alt && reason.trim().length >= 10;
  return (
    <Modal
      open={open}
      onClose={onClose}
      label={inv.id}
      title="Override the agent"
      width={520}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            disabled={!ok}
            onClick={() => {
              if (!alt) return;
              override(inv.id, alt, reason.trim());
              onClose();
            }}
          >
            Apply override
          </Button>
        </>
      }
    >
      <div className="space-y-2">
        {options.map((o) => (
          <button
            type="button"
            key={o.v}
            disabled={o.disabled}
            onClick={() => setAlt(o.v)}
            className={cx(
              'flex w-full items-start gap-3 rounded-ctl border px-3 py-2.5 text-left transition-colors',
              alt === o.v ? 'border-primary bg-primary-soft' : 'border-line hover:border-line-strong',
              o.disabled && 'cursor-not-allowed opacity-50',
            )}
          >
            <span className={cx('mt-0.5', alt === o.v ? 'text-primary' : 'text-muted')}>{o.icon}</span>
            <span>
              <span className="block text-[13.5px] font-semibold text-ink">{o.label}</span>
              <span className="block text-[12.5px] text-muted">{o.desc}</span>
            </span>
          </button>
        ))}
      </div>
      <div className="mt-4">
        <Field label="Reason (required, min 10 characters)" hint={<span className={cx(reason.trim().length >= 10 ? 'text-ok-fg' : '')}>{reason.trim().length}/10 characters · overrides count against the agent acceptance rate</span>}>
          <textarea className="input h-20 resize-none py-2" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why are you overriding the agent's recommendation?" />
        </Field>
      </div>
    </Modal>
  );
}

export function EscalateDialog({ inv, open, onClose }: { inv: Invoice | null; open: boolean; onClose: () => void }) {
  const escalate = useStore((s) => s.escalate);
  const [note, setNote] = useState('');
  useReset(open, () => setNote(''));
  if (!inv) return null;
  return (
    <Modal
      open={open}
      onClose={onClose}
      label={inv.id}
      title={inv.escalated ? 'Add a note to the escalation' : 'Escalate to manager'}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            icon={<AlertTriangle size={15} />}
            onClick={() => {
              escalate(inv.id, note.trim());
              onClose();
            }}
          >
            {inv.escalated ? 'Add note' : 'Escalate to Daniel Weber'}
          </Button>
        </>
      }
    >
      <p className="mb-3 text-[13px] text-muted">The item will be assigned to the AP Manager (Daniel Weber) and pinned at the top of his queue.</p>
      <Field label="Note (optional)">
        <textarea autoFocus className="input h-20 resize-none py-2" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Anything Daniel should know?" />
      </Field>
    </Modal>
  );
}

export function HoldDialog({ inv, open, onClose }: { inv: Invoice | null; open: boolean; onClose: () => void }) {
  const hold = useStore((s) => s.hold);
  const [reason, setReason] = useState('');
  useReset(open, () => setReason(''));
  if (!inv) return null;
  return (
    <Modal
      open={open}
      onClose={onClose}
      label={inv.id}
      title="Put invoice on hold"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            disabled={!reason.trim()}
            icon={<Hand size={15} />}
            onClick={() => {
              hold(inv.id, reason.trim());
              onClose();
            }}
          >
            Put on hold
          </Button>
        </>
      }
    >
      <Field label="Reason (required)">
        <textarea autoFocus className="input h-20 resize-none py-2" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Waiting for contract review with Legal" />
      </Field>
    </Modal>
  );
}

export function NotDuplicateDialog({ inv, open, onClose }: { inv: Invoice | null; open: boolean; onClose: () => void }) {
  const notDuplicate = useStore((s) => s.notDuplicate);
  const [reason, setReason] = useState('');
  useReset(open, () => setReason(''));
  if (!inv) return null;
  return (
    <Modal
      open={open}
      onClose={onClose}
      label={inv.id}
      title="Not a duplicate?"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            disabled={reason.trim().length < 10}
            onClick={() => {
              notDuplicate(inv.id, reason.trim());
              onClose();
            }}
          >
            Release hold &amp; re-match
          </Button>
        </>
      }
    >
      <p className="mb-3 text-[13px] text-muted">The agent will release its hold and run the normal 3-way match. This counts as an override.</p>
      <Field label="Reason (required, min 10 characters)">
        <textarea autoFocus className="input h-20 resize-none py-2" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Second delivery on the same day, confirmed with Vertex" />
      </Field>
    </Modal>
  );
}

export function ConfirmDialog({
  open,
  onClose,
  onConfirm,
  title,
  body,
  confirmLabel,
}: {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void;
  title: string;
  body: React.ReactNode;
  confirmLabel: string;
}) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      width={520}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            onClick={() => {
              onConfirm();
              onClose();
            }}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      {body}
    </Modal>
  );
}
