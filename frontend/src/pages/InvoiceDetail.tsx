import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  Bot,
  CheckCircle2,
  ChevronDown,
  Copy,
  FileSearch,
  Hand,
  Lock,
  Mail,
  Pencil,
  RotateCcw,
  Send,
  ShieldCheck,
  Sparkles,
  Undo2,
  Unlock,
  XCircle,
} from 'lucide-react';
import { useStore } from '../store/store';
import { navigate } from '../router';
import { Badge, Button, Card, ConfidenceBadge, EmptyState, Money, MonoLabel, SlaAge, StatusBadge, Tooltip, TypeBadge, cx, useAutoHeight, useNow, Term } from '../components/ui';
import { InvoicePaper, type HoverKey } from '../components/InvoicePaper';
import { MatchTable } from '../components/MatchTable';
import { AuditLog, Stepper } from '../components/AuditTrail';
import { EscalateDialog, HoldDialog, NotDuplicateDialog, OverrideDialog, RejectDialog, type DialogKind } from '../components/Dialogs';
import { isClosed, primaryAction } from '../agent/engine';
import { fmtDate, fmtMoney, fmtDateTime, toUSD } from '../agent/format';
import { USERS } from '../data/people';
import type { Invoice } from '../types';
import { useFileUrl } from '../store/useFileUrl';

function DuplicateCompare({ inv, onConfirm, onNotDup }: { inv: Invoice; onConfirm: () => void; onNotDup: () => void }) {
  const invoices = useStore((s) => s.invoices);
  const vendors = useStore((s) => s.vendors);
  const orig = inv.duplicateOf ? invoices[inv.duplicateOf] : undefined;
  if (!orig) return null;
  const open = inv.status === 'On hold' && inv.heldBy === 'Agent' && !inv.manualReview;
  const rows: { label: string; a: string; b: string }[] = [
    { label: 'Vendor', a: vendors[inv.vendorId].name, b: vendors[orig.vendorId].name },
    { label: 'Supplier invoice #', a: inv.vendorRef, b: orig.vendorRef },
    { label: 'Invoice date', a: fmtDate(inv.invoiceDate), b: fmtDate(orig.invoiceDate) },
    { label: 'Amount', a: fmtMoney(inv.total, inv.currency), b: fmtMoney(orig.total, orig.currency) },
    { label: 'PO reference', a: inv.poNo ?? '—', b: orig.poNo ?? '—' },
    { label: 'Line items', a: inv.lines.map((l) => `${l.qty}× ${l.description}`).join('; '), b: orig.lines.map((l) => `${l.qty}× ${l.description}`).join('; ') },
    { label: 'Received', a: fmtDateTime(inv.receivedAt), b: fmtDateTime(orig.receivedAt) },
  ];
  return (
    <Card
      label="Duplicate check"
      title={
        <span className="flex items-center gap-2">
          <Copy size={16} className="text-bad-fg" /> Side-by-side comparison
        </span>
      }
      action={
        open ? (
          <div className="flex gap-2">
            <Button size="sm" variant="ghost" onClick={onNotDup}>
              Not a duplicate
            </Button>
            <Button size="sm" variant="primary" icon={<CheckCircle2 size={14} />} onClick={onConfirm}>
              Confirm duplicate
            </Button>
          </div>
        ) : (
          <Badge tone={inv.status === 'Rejected' ? 'grey' : 'amber'}>{inv.status === 'Rejected' ? 'Rejected (duplicate)' : 'Under review'}</Badge>
        )
      }
    >
      <div className="overflow-hidden rounded-ctl border border-line">
        <table className="w-full border-collapse text-[13px]">
          <thead>
            <tr>
              <th className="th w-[160px]">Field</th>
              <th className="th">
                This invoice · <span className="text-primary">{inv.id}</span>
              </th>
              <th className="th">
                Already processed ·{' '}
                <button type="button" className="text-primary hover:underline" onClick={() => navigate(`/invoice/${orig.id}`)}>
                  {orig.id}
                </button>
              </th>
              <th className="th w-[90px] text-center">Same?</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const same = r.a === r.b;
              return (
                <tr key={r.label}>
                  <td className="td text-muted">{r.label}</td>
                  <td className={cx('td', same && r.label !== 'Received' ? 'bg-ok-bg/50' : '')}>{r.a}</td>
                  <td className={cx('td', same && r.label !== 'Received' ? 'bg-ok-bg/50' : '')}>{r.b}</td>
                  <td className="td text-center">{r.label === 'Received' ? <span className="text-muted">—</span> : same ? <Badge tone="green" dot={false}>Match</Badge> : <Badge tone="amber" dot={false}>Differs</Badge>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-[12.5px] text-muted">
        Basis: {inv.cls?.duplicateBasis ?? 'duplicate rule'}. The original was {orig.approval ? 'already approved for payment release' : orig.status.toLowerCase()}. Paying both would double-pay {fmtMoney(inv.total, inv.currency)}.
      </p>
    </Card>
  );
}

function DraftEditor({ inv, startEditing, canEdit }: { inv: Invoice; startEditing: boolean; canEdit: boolean }) {
  const updateDraft = useStore((s) => s.updateDraft);
  const regenerate = useStore((s) => s.regenerateDraft);
  const [editing, setEditing] = useState(startEditing && canEdit);
  const ref = useRef<HTMLDivElement>(null);
  const d = inv.draft!;
  const bodyRef = useAutoHeight(d.body);
  useEffect(() => {
    if (startEditing && ref.current) {
      setTimeout(() => ref.current?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 150);
    }
  }, [startEditing]);
  return (
    <div ref={ref} className={cx('rounded-ctl border transition-colors', editing ? 'border-primary ring-2 ring-primary/15' : 'border-line')}>
      <div className="flex items-center justify-between border-b border-line px-3 py-2">
        <div className="flex items-center gap-2">
          <Mail size={14} className="text-primary" />
          <span className="text-[13px] font-semibold text-ink">Draft email</span>
          <span className="rounded-full bg-primary-soft px-1.5 py-0.5 font-mono text-[10px] text-primary">Drafted by Agent</span>
          {d.edited && <span className="rounded-full bg-[#F3F0FF] px-1.5 py-0.5 font-mono text-[10px] text-[#6D4AE0]">Edited by {d.editedBy?.split(' ')[0]}</span>}
        </div>
        {canEdit && (
          <div className="flex items-center gap-1">
            {d.edited && (
              <Tooltip content="Discard edits and restore the agent's draft">
                <button type="button" onClick={() => regenerate(inv.id)} className="rounded p-1 text-muted hover:bg-subtle hover:text-ink" aria-label="Reset draft">
                  <RotateCcw size={14} />
                </button>
              </Tooltip>
            )}
            <Button size="sm" variant={editing ? 'soft' : 'ghost'} icon={<Pencil size={13} />} onClick={() => setEditing(!editing)}>
              {editing ? 'Done' : 'Edit'}
            </Button>
          </div>
        )}
      </div>
      <div className="space-y-2 px-3 py-3 text-[12.5px]">
        {(['to', 'cc', 'subject'] as const).map((f) => (
          <div key={f} className="flex items-center gap-2">
            <span className="w-[52px] shrink-0 font-mono text-[10.5px] uppercase tracking-[0.1em] text-label">{f}</span>
            {editing ? (
              <input className="input h-8 text-[12.5px]" value={d[f]} onChange={(e) => updateDraft(inv.id, { [f]: e.target.value })} />
            ) : (
              <span className={cx('min-w-0 flex-1 truncate', f === 'subject' ? 'font-semibold text-ink' : 'text-body')}>
                {f === 'to' ? `${d.toName} <${d.to}>` : d[f] || <span className="text-muted">—</span>}
              </span>
            )}
          </div>
        ))}
        <div className="pt-1">
          {editing ? (
            <textarea ref={bodyRef} className="input min-h-[180px] resize-none py-2 font-sans text-[12.5px] leading-relaxed" value={d.body} onChange={(e) => updateDraft(inv.id, { body: e.target.value })} />
          ) : (
            <div className="thin-scroll max-h-[260px] overflow-y-auto whitespace-pre-wrap rounded-ctl bg-[#FCFCFD] px-3 py-2.5 leading-relaxed text-body">{d.body}</div>
          )}
        </div>
      </div>
    </div>
  );
}

export function InvoiceDetail({ id, edit }: { id: string; edit: boolean }) {
  const st = useStore();
  const inv = st.invoices[id];
  const now = useNow(30_000);
  const [hover, setHover] = useState<HoverKey>(null);
  const [why, setWhy] = useState(true);
  const [dialog, setDialog] = useState<DialogKind>(null);
  const audit = useMemo(() => st.audit.filter((a) => a.invoiceId === id).sort((a, b) => a.timestamp - b.timestamp), [st.audit, id]);

  if (!inv) {
    return (
      <div className="px-8 pt-10">
        <EmptyState icon={<FileSearch size={20} />} title={`Invoice ${id} not found`} body="It may have been removed by a demo reset." action={<Button onClick={() => navigate('/inbox')}>Back to Inbox</Button>} />
      </div>
    );
  }

  const vendor = st.vendors[inv.vendorId];
  const po = inv.poNo ? st.pos[inv.poNo] ?? null : null;
  const grn = po ? st.grns[po.no] ?? null : null;
  const cls = inv.cls;
  const role = st.role;
  const pa = primaryAction(inv, role);
  const closed = isClosed(inv);
  const thread = st.threads.find((t) => t.invoiceId === inv.id && t.status !== 'Closed') ?? st.threads.find((t) => t.invoiceId === inv.id);
  const overThreshold = (cls?.amountUSD ?? toUSD(inv.total, inv.currency)) > st.settings.managerThreshold;
  const humanHold = inv.status === 'On hold' && inv.heldBy !== 'Agent';
  const agentDupHold = inv.status === 'On hold' && inv.heldBy === 'Agent';
  const canEditDraft = !!inv.draft && !closed && !inv.awaitingReply;

  const approve = () => st.approve(inv.id);

  // Primary button: always "Approve & Send" (brief S4). The caption says what gets sent; disabled states explain why.
  const thr = fmtMoney(st.settings.managerThreshold, 'USD', { noCents: true });
  let primary: { onClick: () => void; disabled?: boolean; caption: string; tone?: 'warn' } | null = null;
  if (!closed) {
    const to = inv.draft?.toName ?? '';
    if (!cls) primary = { onClick: () => undefined, disabled: true, caption: 'The agent is still reading this invoice' };
    else if (inv.awaitingReply) primary = { onClick: () => undefined, disabled: true, caption: `Already sent${thread ? ` to ${thread.counterpartName}` : ''}: waiting for a reply` };
    else if (pa.kind === 'send_email') primary = { onClick: () => st.sendDraft(inv.id), caption: `Approves the agent's recommendation and sends the drafted email to ${to}` };
    else if (pa.kind === 'approve_release') primary = { onClick: approve, caption: 'Approves the invoice and sends it to Finance for payment release' };
    else if (pa.kind === 'confirm_duplicate') primary = { onClick: approve, caption: `Confirms the duplicate (rejects ${inv.id}) and sends the duplicate notice to ${vendor.name}` };
    else if (pa.kind === 'escalate') primary = { onClick: () => setDialog('escalate'), caption: 'Approves the recommendation and sends the invoice to Daniel Weber (AP Manager)' };
    else if (pa.kind === 'manager_approve') primary = { onClick: approve, caption: 'Approves as AP Manager and sends the invoice to Finance for payment release' };
    else if (pa.kind === 'manual' && inv.draft)
      primary =
        role === 'clerk' && overThreshold
          ? { onClick: () => undefined, disabled: true, caption: `Requires manager approval: over ${thr}. Escalate instead.`, tone: 'warn' }
          : { onClick: () => st.sendDraft(inv.id), caption: `Manual review: sends your edited email to ${to}` };
    else if (pa.kind === 'manual') primary = { onClick: () => undefined, disabled: true, caption: 'Manual review: use Override to close this invoice' };
    else if (humanHold) primary = { onClick: () => undefined, disabled: true, caption: 'On hold: release the hold first' };
    else if (pa.disabled && pa.label === 'Requires manager approval') primary = { onClick: () => undefined, disabled: true, caption: `Requires manager approval: over ${thr}.${inv.escalated ? ' Already escalated to Daniel Weber.' : ' Escalate instead.'}`, tone: 'warn' };
    else primary = { onClick: () => undefined, disabled: true, caption: pa.tooltip ?? 'No action available right now' };
  }

  const showEscalate = !closed && role === 'clerk' && !inv.awaitingReply && pa.kind !== 'escalate';
  const showHold = !closed && inv.status !== 'On hold' && inv.status !== 'Processing';
  const showOverride = !closed && inv.status !== 'Processing';

  return (
    <div className="px-8 pb-12 pt-6">
      {/* Header */}
      <button type="button" onClick={() => (window.history.length > 1 ? window.history.back() : navigate('/queue'))} className="mb-3 inline-flex items-center gap-1.5 text-[13px] font-medium text-muted hover:text-primary">
        <ArrowLeft size={14} /> Back
      </button>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="font-mono text-[26px] font-bold tracking-tight">{inv.id}</h1>
            <StatusBadge inv={inv} />
            {inv.exceptionType && !closed && <TypeBadge type={inv.exceptionType} />}
            {cls && <ConfidenceBadge level={cls.confidenceLevel} value={cls.confidence} />}
            {inv.escalated && !closed && <Badge tone="amber">Escalated{inv.escalatedBy ? ` by ${inv.escalatedBy === 'Agent' ? 'Agent' : inv.escalatedBy.split(' ')[0]}` : ''}</Badge>}
            {!closed && <SlaAge inv={inv} now={now} />}
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[14px] text-body">
            <span className="font-semibold text-ink">{vendor.name}</span>
            <span className="text-line-strong">|</span>
            <span className="text-[17px]">
              <Money amount={inv.total} currency={inv.currency} strong />
            </span>
            <span className="text-line-strong">|</span>
            <span className="font-mono text-[12px] text-muted">
              {inv.vendorRef} · {inv.poNo ?? 'no PO'} · requester {inv.requester}
            </span>
          </div>
        </div>
        {thread && (
          <Button icon={<Mail size={15} />} onClick={() => navigate(`/communications/${thread.id}`)}>
            View thread{thread.unread ? ' (new reply)' : ''}
          </Button>
        )}
      </div>

      {/* Banners */}
      <div className="mt-4 space-y-2">
        {!closed && role === 'clerk' && (inv.escalated || cls?.requiresManager) && (
          <div className="flex items-center gap-3 rounded-ctl border border-[#F8DDAE] bg-warn-bg px-4 py-2.5 text-[13px] text-warn-fg">
            <Lock size={15} />
            <span>
              <b>Requires manager approval.</b> {fmtMoney(cls?.amountUSD ?? 0, 'USD')} is above the {fmtMoney(st.settings.managerThreshold, 'USD', { noCents: true })} threshold.
              {inv.escalated ? ' Escalated to Daniel Weber: it is pinned in his queue.' : ' You can escalate it.'}
            </span>
            <Button size="sm" variant="secondary" className="ml-auto" onClick={() => st.setRole('manager')}>
              Switch to Daniel (demo)
            </Button>
          </div>
        )}
        {!closed && role === 'manager' && inv.escalated && (
          <div className="flex items-center gap-3 rounded-ctl border border-primary-soft-border bg-primary-soft px-4 py-2.5 text-[13px] text-primary">
            <ShieldCheck size={15} />
            <span>
              <b>Awaiting your approval.</b> {inv.escalationNote ? `Note from ${inv.escalatedBy}: “${inv.escalationNote}”` : `Escalated by ${inv.escalatedBy === 'Agent' ? 'the agent (over threshold)' : inv.escalatedBy}.`}
            </span>
          </div>
        )}
        {inv.manualReview && !closed && (
          <div className="flex items-center gap-3 rounded-ctl border border-line bg-subtle px-4 py-2.5 text-[13px] text-body">
            <Undo2 size={15} />
            <span>
              <b>Manual review.</b> The agent's recommendation was rejected. Edit and send the email, escalate, hold or override.
            </span>
          </div>
        )}
        {inv.awaitingReply && thread && (
          <div className="flex items-center gap-3 rounded-ctl border border-primary-soft-border bg-primary-soft px-4 py-2.5 text-[13px] text-primary">
            <Mail size={15} />
            <span>
              <b>{thread.status === 'Follow-up sent' ? 'Follow-up sent' : 'Email sent'} to {thread.counterpartName}.</b> Waiting for a reply. The agent will process it automatically.
            </span>
            <Button size="sm" variant="secondary" className="ml-auto" onClick={() => navigate(`/communications/${thread.id}`)}>
              Open thread
            </Button>
          </div>
        )}
        {humanHold && (
          <div className="flex items-center gap-3 rounded-ctl border border-[#F6C7C6] bg-bad-bg px-4 py-2.5 text-[13px] text-bad-fg">
            <Hand size={15} />
            <span>
              <b>On hold</b> by {inv.heldBy}: {inv.holdReason}
            </span>
            <Button size="sm" variant="secondary" className="ml-auto" icon={<Unlock size={13} />} onClick={() => st.releaseHold(inv.id)}>
              Release hold
            </Button>
          </div>
        )}
        {closed && (
          <div className="flex items-center gap-3 rounded-ctl border border-[#BFE6CF] bg-ok-bg px-4 py-2.5 text-[13px] text-ok-fg">
            <CheckCircle2 size={15} />
            <span>
              <b>{inv.status === 'Rejected' ? 'Closed: rejected' : inv.status === 'Resolved' ? `Resolved: ${inv.resolution}` : inv.approval === 'auto' ? 'Auto-approved for payment release by the agent' : `Approved for payment release by ${inv.approvedBy}`}</b>
              {inv.status === 'Rejected' && inv.resolution ? ` · ${inv.resolution}` : ''}. Finance releases payments outside this tool; the agent never pays.
            </span>
          </div>
        )}
      </div>

      {inv.duplicateOf && (inv.status === 'On hold' || inv.status === 'Rejected') && (
        <div className="mt-4">
          <DuplicateCompare inv={inv} onConfirm={approve} onNotDup={() => setDialog('notDuplicate')} />
        </div>
      )}

      {/* Three panels */}
      <div className="mt-4 grid grid-cols-[minmax(0,0.92fr)_minmax(0,1.2fr)_minmax(0,0.95fr)] items-start gap-4">
        <Card label="Invoice preview" title="Supplier PDF" action={<span className="font-mono text-[10.5px] text-label">hover fields to trace</span>}>
          <div className="rounded-ctl bg-[#EEF0F4] p-2">
            <InvoicePaper inv={inv} vendor={vendor} hover={hover} setHover={setHover} />
          </div>
          <p className="mt-2.5 flex items-center gap-1.5 text-[11.5px] text-muted">
            <span className="inline-block h-2.5 w-4 rounded-sm bg-primary-soft ring-1 ring-primary-soft-border" /> Extracted by the agent (OCR {inv.extractionConfidence}%)
          </p>
        </Card>

        <Card label="Reconciliation" title={<Term k="3-way match">3-way match</Term>}>
          {cls ? (
            <MatchTable inv={inv} po={po} grn={grn} hover={hover} setHover={setHover} />
          ) : (
            <div className="py-10 text-center text-[13px] text-muted">The agent is still reading this invoice…</div>
          )}
          {inv.creditNote && (
            <div className="mt-4 rounded-ctl border border-[#BFE6CF] bg-ok-bg px-3 py-2.5 text-[12.5px] text-ok-fg">
              <b>Credit note {inv.creditNote.no}</b> recorded for {fmtMoney(inv.creditNote.amount, inv.currency)} · net payable {fmtMoney(inv.total - inv.creditNote.amount, inv.currency)}
            </div>
          )}
        </Card>

        <Card
          label="Agent workspace"
          title={
            <span className="flex items-center gap-2">
              <Bot size={16} className="text-primary" /> Diagnosis &amp; action
            </span>
          }
        >
          {!cls ? (
            <div className="py-10 text-center text-[13px] text-muted">Processing…</div>
          ) : (
            <div className="space-y-4">
              <p className="text-[14.5px] font-bold leading-snug text-ink">{cls.diagnosis}</p>

              <div className="rounded-ctl border border-line">
                <button type="button" onClick={() => setWhy(!why)} className="flex w-full items-center justify-between px-3 py-2 text-left">
                  <span className="text-[13px] font-semibold text-ink">
                    Why? <span className="font-normal text-muted">· {cls.reasoningSteps.length} reasoning steps</span>
                  </span>
                  <ChevronDown size={15} className={cx('text-muted transition-transform duration-150', why && 'rotate-180')} />
                </button>
                {why && (
                  <ol className="space-y-2 border-t border-line px-3 py-3 anim-fade-in">
                    {cls.reasoningSteps.map((s, i) => (
                      <li key={i} className="flex gap-2.5 text-[12.5px] leading-snug text-body">
                        <span className="mt-[1px] flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full bg-primary-soft font-mono text-[10px] font-semibold text-primary">{i + 1}</span>
                        <span>{s}</span>
                      </li>
                    ))}
                  </ol>
                )}
              </div>

              <div className="rounded-ctl border border-primary-soft-border bg-primary-soft px-3 py-2.5">
                <MonoLabel className="!text-primary">Recommended action</MonoLabel>
                <div className="mt-1 flex items-start gap-2 text-[13.5px] font-semibold text-ink">
                  <Sparkles size={15} className="mt-0.5 shrink-0 text-primary" />
                  {cls.recommendedAction}
                </div>
              </div>

              <div>
                <div className="flex items-center justify-between text-[12.5px]">
                  <span className="text-muted">Confidence</span>
                  <span className="flex items-center gap-2">
                    <span className="font-display text-[18px] font-bold text-ink">{cls.confidence}%</span>
                    <ConfidenceBadge level={cls.confidenceLevel} compact />
                  </span>
                </div>
                <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-subtle">
                  <div
                    className={cx('h-full rounded-full transition-all duration-500', cls.confidenceLevel === 'High' ? 'bg-ok-fg' : cls.confidenceLevel === 'Med' ? 'bg-[#F59E0B]' : 'bg-bad-fg')}
                    style={{ width: `${cls.confidence}%` }}
                  />
                </div>
              </div>

              {inv.draft && !closed && !inv.awaitingReply && <DraftEditor inv={inv} startEditing={edit} canEdit={canEditDraft} />}
              {inv.awaitingReply && (
                <div className="rounded-ctl border border-line bg-subtle px-3 py-2.5 text-[12.5px] text-muted">
                  Email sent{inv.milestones.email ? ` ${fmtDateTime(inv.milestones.email)}` : ''}. The reply will be processed by the agent.
                </div>
              )}

              {!closed && (
                <div className="space-y-2 border-t border-line pt-4">
                  {primary && (
                    <div>
                      <Button variant="primary" size="lg" className="w-full" icon={primary.disabled ? <Lock size={15} /> : <Send size={15} />} disabled={primary.disabled} onClick={primary.onClick}>
                        Approve &amp; Send
                      </Button>
                      <p className={cx('mt-1.5 text-center text-[11.5px] leading-snug', primary.tone === 'warn' ? 'font-medium text-warn-fg' : 'text-muted')}>{primary.caption}</p>
                    </div>
                  )}
                  {role === 'manager' && inv.escalated && inv.draft && !inv.awaitingReply && (
                    <Button className="w-full" icon={<Send size={14} />} onClick={() => st.sendDraft(inv.id)}>
                      Send supplier query instead
                    </Button>
                  )}
                  <div className="grid grid-cols-2 gap-2">
                    {showEscalate ? (
                      <Button size="sm" className="w-full" icon={<AlertTriangle size={13} />} onClick={() => setDialog('escalate')}>
                        {inv.escalated ? 'Add note' : 'Escalate'}
                      </Button>
                    ) : (
                      <Tooltip content={role === 'manager' ? 'You are the AP Manager: items are escalated to you' : pa.kind === 'escalate' ? 'Escalation is the recommended action: use Approve & Send' : 'Not available while awaiting a reply'} className="w-full">
                        <Button size="sm" className="w-full" disabled icon={<AlertTriangle size={13} />}>
                          Escalate
                        </Button>
                      </Tooltip>
                    )}
                    <Tooltip content={showHold ? 'Put the invoice on hold (reason required)' : 'Already on hold'} className="w-full">
                      <Button size="sm" className="w-full" icon={<Hand size={13} />} disabled={!showHold} onClick={() => setDialog('hold')}>
                        Put on Hold
                      </Button>
                    </Tooltip>
                    <Tooltip content="Override the agent (reason required, min 10 characters)" className="col-span-2 w-full">
                      <Button size="sm" className="w-full" icon={<Undo2 size={13} />} disabled={!showOverride} onClick={() => setDialog('override')}>
                        Override
                      </Button>
                    </Tooltip>
                  </div>
                  {agentDupHold && !inv.manualReview && (
                    <Button size="sm" variant="ghost" className="w-full" onClick={() => setDialog('notDuplicate')}>
                      Not a duplicate? Release hold
                    </Button>
                  )}
                  {!inv.manualReview && !inv.awaitingReply && pa.kind !== 'none' && (
                    <Button size="sm" variant="destructive" className="w-full" icon={<XCircle size={13} />} onClick={() => setDialog('reject')}>
                      Reject recommendation
                    </Button>
                  )}
                  <p className="pt-1 text-center text-[11.5px] text-label">
                    Acting as {USERS[role].label} · the agent never pays
                  </p>
                </div>
              )}
            </div>
          )}
        </Card>
      </div>

      {/* Audit trail */}
      <Card className="mt-4" label="Audit trail" title="Timeline">
        <div className="rounded-ctl border border-line bg-[#FCFCFD] px-4 pb-4 pt-5">
          <Stepper inv={inv} />
        </div>
        <div className="mt-5 grid grid-cols-[1fr_280px] gap-6">
          <div>
            <MonoLabel className="mb-3">Detailed log · {audit.length} entries</MonoLabel>
            <AuditLog entries={audit} />
          </div>
          <div className="space-y-3">
            <MonoLabel>Documents</MonoLabel>
            <dl className="space-y-2 rounded-ctl border border-line p-3 text-[12.5px]">
              {[
                ['Invoice', `${inv.vendorRef} · ${fmtDate(inv.invoiceDate)}`],
                ['PO', po ? `${po.no} · ${po.requester}` : 'Not found'],
                ['GRN', grn ? `${grn.no} · ${fmtDate(grn.receivedAt)}` : 'Not posted'],
                ['Terms', inv.terms],
                ['Due', fmtDate(inv.dueDate)],
                ['USD equivalent', fmtMoney(toUSD(inv.total, inv.currency), 'USD')],
              ].map(([k, v]) => (
                <div key={k} className="flex justify-between gap-3">
                  <dt className="text-muted">{k}</dt>
                  <dd className={cx('text-right font-medium', (v === 'Not found' || v === 'Not posted') ? 'text-bad-fg' : 'text-ink')}>{v}</dd>
                </div>
              ))}
            </dl>
            {grn && <p className="text-[11.5px] text-muted">GRN posted by {grn.postedBy}</p>}
            <UploadedFiles inv={inv} />
          </div>
        </div>
      </Card>

      <RejectDialog inv={inv} open={dialog === 'reject'} onClose={() => setDialog(null)} />
      <OverrideDialog inv={inv} open={dialog === 'override'} onClose={() => setDialog(null)} />
      <EscalateDialog inv={inv} open={dialog === 'escalate'} onClose={() => setDialog(null)} />
      <HoldDialog inv={inv} open={dialog === 'hold'} onClose={() => setDialog(null)} />
      <NotDuplicateDialog inv={inv} open={dialog === 'notDuplicate'} onClose={() => setDialog(null)} />
    </div>
  );
}

/** Uploaded originals linked to this invoice: the invoice itself, its PO and its goods receipts. */
function UploadedFiles({ inv }: { inv: Invoice }) {
  const documents = useStore((s) => s.documents);
  const docs = documents.filter(
    (d) =>
      (d.type === 'invoice' && d.recordRef === inv.id) ||
      (!!inv.poNo && d.type === 'po' && d.status === 'linked' && d.number === inv.poNo) ||
      (!!inv.poNo && d.type === 'grn' && (d.status === 'linked' || d.status === 'waiting') && d.poNo === inv.poNo),
  );
  return (
    <div>
      <MonoLabel className="mb-1.5 mt-1">Uploaded files</MonoLabel>
      {docs.length === 0 ? (
        <p className="text-[11.5px] text-muted">
          None: this invoice came from the AP mailbox.{' '}
          {(!inv.poNo || inv.exceptionType === 'Missing GRN' || inv.exceptionType === 'Missing PO') && (
            <button type="button" className="text-primary hover:underline" onClick={() => navigate('/upload')}>
              Upload a missing document
            </button>
          )}
        </p>
      ) : (
        <ul className="space-y-1.5">
          {docs.map((d) => (
            <li key={d.id} className="flex items-center justify-between gap-2 rounded-ctl border border-line px-2.5 py-1.5 text-[12px]">
              <button type="button" className="min-w-0 truncate text-left text-ink hover:text-primary" onClick={() => navigate(`/upload/${d.id}`)} title={d.fileName}>
                <span className="font-mono text-[11px] text-label">{d.type === 'invoice' ? 'INV' : d.type.toUpperCase()}</span> {d.number ?? d.fileName}
              </button>
              <FileLink doc={d} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function FileLink({ doc }: { doc: { id: string; fileId: string } }) {
  const url = useFileUrl(doc);
  return (
    <a href={url} target="_blank" rel="noreferrer" className="shrink-0 text-[11.5px] font-medium text-primary hover:underline">
      Open
    </a>
  );
}
