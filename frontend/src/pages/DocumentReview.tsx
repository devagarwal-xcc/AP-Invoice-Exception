import { useMemo, useState, type ReactNode } from 'react';
import { AlertTriangle, ArrowLeft, CheckCircle2, Copy, ExternalLink, FileSearch, Info, Plus, ScanLine, Sparkles, Trash2, XCircle } from 'lucide-react';
import { useStore } from '../store/store';
import { navigate } from '../router';
import { useFileUrl } from '../store/useFileUrl';
import { DOC_NUMBER_LABEL, DOC_TYPE_LABEL, NEW_VENDOR, SOURCES, checkForm, formTotals, grnNumbers, initialForm, type DocForm, type FormLine } from '../store/documents';
import { Badge, Button, Card, EmptyState, Modal, MonoLabel, Segmented, StatusBadge, cx } from '../components/ui';
import { AuditLog } from '../components/AuditTrail';
import { DocStatusBadge } from './Upload';
import { fmtDateTime, fmtMoney } from '../agent/format';
import { PEOPLE } from '../data/people';
import type { Currency, DocRecord, DocType } from '../types';

const CURRENCIES: Currency[] = ['USD', 'EUR', 'GBP'];
const TERMS = ['Net 30', 'Net 45', 'Net 60', '2/10 Net 30', '1/10 Net 45'];
const DATE_LABEL: Record<DocType, string> = { invoice: 'Invoice date', po: 'PO date', grn: 'Received date' };

export function DocumentReview({ id }: { id: string }) {
  const doc = useStore((s) => s.documents.find((d) => d.id === id));
  if (!doc) {
    return (
      <div className="px-8 pt-10">
        <EmptyState icon={<FileSearch size={20} />} title={`Document ${id} not found`} body="It may have been discarded, or the link is wrong." action={<Button onClick={() => navigate('/upload')}>Back to Upload documents</Button>} />
      </div>
    );
  }
  return (
    <div className="px-8 pb-10 pt-6">
      <button type="button" onClick={() => navigate('/upload')} className="inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-ink">
        <ArrowLeft size={14} /> Upload documents
      </button>
      <div className="mt-2 flex items-end justify-between gap-4">
        <div className="min-w-0">
          <MonoLabel>
            {doc.id} · {DOC_TYPE_LABEL[doc.type]}
          </MonoLabel>
          <h1 className="mt-1 truncate text-[24px] font-extrabold">{doc.status === 'needs_review' ? 'Review what was read' : doc.fileName}</h1>
          <p className="mt-1 text-[13px] text-muted">
            <span className="font-mono text-[12px]">{doc.fileName}</span> · uploaded by {doc.uploadedBy} · {fmtDateTime(doc.uploadedAt)}
          </p>
        </div>
        <DocStatusBadge doc={doc} />
      </div>
      <div className="mt-4 grid grid-cols-[minmax(0,0.84fr)_minmax(0,1.16fr)] items-start gap-4">
        <Preview doc={doc} />
        {doc.status === 'needs_review' ? <ReviewForm doc={doc} /> : <DocSummary doc={doc} />}
      </div>
    </div>
  );
}

function Preview({ doc }: { doc: DocRecord }) {
  const url = useFileUrl(doc);
  return (
    <Card
      className="sticky top-4"
      label="Original file"
      title={<span className="block max-w-[420px] truncate">{doc.fileName}</span>}
      action={
        <a href={url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[12.5px] font-medium text-primary hover:underline">
          Open <ExternalLink size={12} />
        </a>
      }
    >
      <div className="overflow-hidden rounded-ctl border border-line bg-[#EEF0F4]">
        {doc.mime.startsWith('image/') ? (
          <div className="thin-scroll max-h-[calc(100vh-230px)] min-h-[520px] overflow-auto p-2">
            <img src={url} alt={doc.fileName} className="w-full rounded-md shadow-card" />
          </div>
        ) : (
          <iframe title={doc.fileName} src={url ? `${url}#toolbar=0&view=FitH` : undefined} className="block h-[calc(100vh-230px)] min-h-[520px] w-full bg-white" />
        )}
      </div>
    </Card>
  );
}

/* ------------------------------ review form ------------------------------ */

function ReviewForm({ doc }: { doc: DocRecord }) {
  const vendors = useStore((s) => s.vendors);
  const pos = useStore((s) => s.pos);
  const grns = useStore((s) => s.grns);
  const invoices = useStore((s) => s.invoices);
  const confirmDocument = useStore((s) => s.confirmDocument);
  const discardDocument = useStore((s) => s.discardDocument);
  const [form, setForm] = useState<DocForm>(() => initialForm(useStore.getState(), doc));
  const [discardOpen, setDiscardOpen] = useState(false);
  const [reason, setReason] = useState('');
  const e = doc.extraction;

  const checks = useMemo(() => checkForm(useStore.getState(), doc, form), [doc, form, vendors, pos, grns, invoices]); // eslint-disable-line react-hooks/exhaustive-deps
  const errors = checks.filter((c) => c.tone === 'error');
  const t = formTotals(form);
  const po = form.type !== 'po' && form.poNo.trim() ? pos[form.poNo.trim().toUpperCase()] : undefined;
  const vendorList = useMemo(() => Object.values(vendors).sort((a, b) => a.name.localeCompare(b.name)), [vendors]);

  const update = <K extends keyof DocForm>(key: K, value: DocForm[K], editKey: string = key) =>
    setForm((f) => ({ ...f, [key]: value, edited: f.edited.includes(editKey) ? f.edited : [...f.edited, editKey] }));
  const setLine = (i: number, patch: Partial<FormLine>) => update('lines', form.lines.map((l, k) => (k === i ? { ...l, ...patch } : l)));

  /** Field flagged for checking: read with low confidence, or expected but not found. */
  const flag = (key: string): 'low' | 'missing' | null => {
    if (!e.ok || form.edited.includes(key)) return null;
    const c = e.fieldConfidence[key];
    if (c === undefined) return 'missing';
    return c < 85 ? 'low' : null;
  };

  const [saving, setSaving] = useState(false);
  const confirm = async () => {
    setSaving(true);
    const r = await confirmDocument(doc.id, form).finally(() => setSaving(false));
    if (!r.ok) return;
    if (r.invoiceId) navigate(`/invoice/${r.invoiceId}`);
    else navigate('/upload');
  };
  const cta = form.type === 'invoice' ? 'Confirm & run agent' : form.type === 'po' ? 'Confirm purchase order' : 'Confirm goods receipt';

  return (
    <div className="space-y-4">
      {/* What the reader managed */}
      {e.ok ? (
        <div className="flex items-start gap-3 rounded-card border border-primary-soft-border bg-primary-soft px-4 py-3 text-[13px]">
          <Sparkles size={16} className="mt-0.5 shrink-0 text-primary" />
          <div>
            <b className="font-semibold text-ink">Read automatically · {e.confidence}% confidence.</b> <span className="text-body">{e.message}</span>
            <div className="mt-0.5 text-[12px] text-muted">Check the fields, correct anything wrong, then confirm. Fields the reader was unsure about, or could not find, are marked amber.</div>
          </div>
        </div>
      ) : (
        <div className="flex items-start gap-3 rounded-card border border-[#F8DDAE] bg-warn-bg px-4 py-3 text-[13px]">
          <ScanLine size={16} className="mt-0.5 shrink-0 text-warn-fg" />
          <div>
            <b className="font-semibold text-ink">Enter the fields by hand.</b> <span className="text-body">{e.message}</span>
          </div>
        </div>
      )}

      <Card label="Document" title="Details">
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <Segmented<DocType>
              value={form.type}
              onChange={(type) => setForm(initialForm(useStore.getState(), doc, type))}
              options={[
                { value: 'invoice', label: 'Invoice' },
                { value: 'po', label: 'Purchase order' },
                { value: 'grn', label: 'Goods receipt' },
              ]}
            />
            <span className="text-[12px] text-muted">{e.detectedType ? `Detected: ${DOC_TYPE_LABEL[e.detectedType]}` : 'Type not detected: choose it'}</span>
          </div>

          <div className="grid grid-cols-2 gap-x-4 gap-y-3.5">
            <F label={form.type === 'grn' ? 'Supplier (optional)' : 'Supplier'} flag={flag('supplier')} hint={e.fields.supplier && form.vendorId !== NEW_VENDOR ? `Read: "${e.fields.supplier}"` : undefined}>
              <select
                className="input cursor-pointer"
                value={form.vendorId}
                onChange={(ev) => {
                  const vid = ev.target.value;
                  const v = vendors[vid];
                  const meta = v ? useStore.getState().catalog.vendorMeta[vid] : undefined;
                  // Fill currency, terms and tax from the supplier unless the document gave them or the person changed them.
                  const keep = (k: string) => form.edited.includes(k) || e.fieldConfidence[k] !== undefined;
                  setForm((f) => ({
                    ...f,
                    vendorId: vid,
                    currency: v && !keep('currency') ? v.currency : f.currency,
                    terms: meta && !keep('terms') ? meta.terms : f.terms,
                    taxRate: meta && !keep('taxRate') ? Math.round(meta.tax * 100) : f.taxRate,
                    edited: f.edited.includes('supplier') ? f.edited : [...f.edited, 'supplier'],
                  }));
                }}
              >
                <option value="">{form.type === 'grn' ? 'Same as the PO' : 'Choose supplier…'}</option>
                {vendorList.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name}
                  </option>
                ))}
                <option value={NEW_VENDOR}>+ New supplier…</option>
              </select>
            </F>
            <F label="Source" hint="Where the document came from">
              <select className="input cursor-pointer" value={form.source} onChange={(ev) => setForm((f) => ({ ...f, source: ev.target.value }))}>
                {SOURCES[form.type].map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </F>

            {form.vendorId === NEW_VENDOR && (
              <div className="col-span-2 grid grid-cols-[1.4fr_0.6fr_1.2fr] gap-3 rounded-ctl border border-dashed border-primary-soft-border bg-primary-soft/40 p-3">
                <F label="New supplier name">
                  <input className="input" value={form.newVendor.name} onChange={(ev) => update('newVendor', { ...form.newVendor, name: ev.target.value }, 'supplier')} />
                </F>
                <F label="Currency">
                  <select className="input cursor-pointer" value={form.newVendor.currency} onChange={(ev) => update('newVendor', { ...form.newVendor, currency: ev.target.value as Currency }, 'supplier')}>
                    {CURRENCIES.map((c) => (
                      <option key={c}>{c}</option>
                    ))}
                  </select>
                </F>
                <F label="Billing email">
                  <input className="input" placeholder="ar@supplier.com" value={form.newVendor.email} onChange={(ev) => update('newVendor', { ...form.newVendor, email: ev.target.value }, 'supplier')} />
                </F>
              </div>
            )}

            <F label={DOC_NUMBER_LABEL[form.type]} flag={flag('number')}>
              <input className="input font-mono" value={form.number} onChange={(ev) => update('number', ev.target.value)} placeholder={form.type === 'po' ? 'e.g. PO-8101' : form.type === 'grn' ? 'e.g. GRN-8501' : 'As printed on the invoice'} />
            </F>
            {form.type !== 'po' ? (
              <F label={form.type === 'invoice' ? 'PO number on the invoice' : 'PO number'} flag={form.type === 'grn' ? flag('poNo') : e.fields.poNo ? flag('poNo') : null} hint={form.type === 'invoice' ? 'Leave empty if the invoice has none' : 'Links the goods receipt to its PO'}>
                <input className="input font-mono" list="known-pos" value={form.poNo} onChange={(ev) => update('poNo', ev.target.value)} placeholder={form.type === 'invoice' ? 'None on the invoice' : 'e.g. PO-8101'} />
              </F>
            ) : (
              <F label="Requester" flag={flag('requester')}>
                <PersonSelect value={form.requester} onChange={(v) => update('requester', v)} />
              </F>
            )}
            <F label={DATE_LABEL[form.type]} flag={flag('date')}>
              <input type="date" className="input" value={form.date} onChange={(ev) => update('date', ev.target.value)} />
            </F>
            {form.type === 'grn' && (
              <F label="Received by" flag={flag('receivedBy')}>
                <input className="input" value={form.receivedBy} onChange={(ev) => update('receivedBy', ev.target.value)} placeholder="Warehouse, Dock 1" />
              </F>
            )}
            {form.type === 'invoice' && (
              <>
                <F label="Currency" flag={flag('currency')}>
                  <select className="input cursor-pointer" value={form.currency} onChange={(ev) => update('currency', ev.target.value as Currency)}>
                    {CURRENCIES.map((c) => (
                      <option key={c}>{c}</option>
                    ))}
                  </select>
                </F>
                <F label="Payment terms" flag={flag('terms')}>
                  <input className="input" list="terms-list" value={form.terms} onChange={(ev) => update('terms', ev.target.value)} />
                </F>
                <F label="Tax rate (%)" flag={flag('taxRate')}>
                  <input type="number" min={0} step="0.5" className="input" value={Number.isFinite(form.taxRate) ? form.taxRate : ''} onChange={(ev) => update('taxRate', ev.target.value === '' ? NaN : parseFloat(ev.target.value))} />
                </F>
                <F label="Requester" hint={po ? `From ${po.no}: ${po.requester}` : 'Who ordered it (used for PO and delivery queries)'}>
                  <PersonSelect value={form.requester} onChange={(v) => update('requester', v)} allowEmpty={po ? `From the PO (${po.requester})` : undefined} />
                </F>
              </>
            )}
          </div>
          <datalist id="known-pos">
            {Object.keys(pos)
              .sort()
              .reverse()
              .map((p) => (
                <option key={p} value={p} />
              ))}
          </datalist>
          <datalist id="terms-list">
            {TERMS.map((x) => (
              <option key={x} value={x} />
            ))}
          </datalist>
        </div>
      </Card>

      <Card
        label="Line items"
        title={form.type === 'grn' ? 'Quantities received' : 'Lines'}
        action={
          po && (
            <Button size="sm" variant="ghost" icon={<Copy size={13} />} onClick={() => update('lines', po.lines.map((l) => ({ description: l.description, qty: l.qty, unitPrice: l.unitPrice })))}>
              Copy lines from {po.no}
            </Button>
          )
        }
      >
        {flag('lines') && <p className="-mt-1 mb-2 flex items-center gap-1.5 text-[12px] text-warn-fg"><AlertTriangle size={13} /> {flag('lines') === 'missing' ? 'No line items found in the document: add them.' : 'The line amounts did not add up when read: check quantities and prices.'}</p>}
        <table className="w-full table-fixed">
          <colgroup>
            <col />
            <col className={form.type === 'grn' ? 'w-[120px]' : 'w-[78px]'} />
            {form.type !== 'grn' && <col className="w-[100px]" />}
            {form.type !== 'grn' && <col className="w-[104px]" />}
            <col className="w-[36px]" />
          </colgroup>
          <thead>
            <tr>
              <th className="th">Description</th>
              <th className="th text-right">{form.type === 'grn' ? 'Qty received' : 'Qty'}</th>
              {form.type !== 'grn' && <th className="th text-right">Unit price</th>}
              {form.type !== 'grn' && <th className="th text-right">Amount</th>}
              <th className="th" />
            </tr>
          </thead>
          <tbody>
            {form.lines.map((l, i) => (
              <tr key={i}>
                <td className="border-t border-line py-1.5 pr-2">
                  <input className="input h-8 text-[13px]" value={l.description} onChange={(ev) => setLine(i, { description: ev.target.value })} placeholder="Description, exactly as on the PO" aria-label={`Line ${i + 1} description`} />
                </td>
                <td className="border-t border-line px-1 py-1.5">
                  <input type="number" min={0} className="input h-8 text-right font-mono text-[12.5px]" value={Number.isFinite(l.qty) ? l.qty : ''} onChange={(ev) => setLine(i, { qty: ev.target.value === '' ? NaN : parseFloat(ev.target.value) })} aria-label={`Line ${i + 1} quantity`} />
                </td>
                {form.type !== 'grn' && (
                  <td className="border-t border-line px-1 py-1.5">
                    <input type="number" min={0} step="0.01" className="input h-8 text-right font-mono text-[12.5px]" value={Number.isFinite(l.unitPrice) ? l.unitPrice : ''} onChange={(ev) => setLine(i, { unitPrice: ev.target.value === '' ? NaN : parseFloat(ev.target.value) })} aria-label={`Line ${i + 1} unit price`} />
                  </td>
                )}
                {form.type !== 'grn' && <td className="border-t border-line px-2 py-1.5 text-right font-mono text-[12.5px] tabular-nums text-ink">{fmtMoney((Number(l.qty) || 0) * (Number(l.unitPrice) || 0), form.type === 'invoice' ? form.currency : (vendors[form.vendorId]?.currency ?? form.currency))}</td>}
                <td className="border-t border-line py-1.5 text-right">
                  <button type="button" onClick={() => update('lines', form.lines.filter((_, k) => k !== i))} disabled={form.lines.length === 1} className="rounded-md p-1.5 text-muted hover:bg-bad-bg hover:text-bad-fg disabled:opacity-30" aria-label={`Remove line ${i + 1}`}>
                    <Trash2 size={14} />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="mt-2 flex items-start justify-between gap-4">
          <Button size="sm" variant="dashed" icon={<Plus size={13} />} onClick={() => update('lines', [...form.lines, { description: '', qty: 1, unitPrice: 0 }])}>
            Add line
          </Button>
          {form.type === 'invoice' && (
            <dl className="w-[260px] space-y-1 text-[13px]">
              <Row k="Subtotal" v={fmtMoney(t.subtotal, form.currency)} />
              <Row k={`Tax (${Number.isFinite(form.taxRate) ? form.taxRate : 0}%)`} v={fmtMoney(t.tax, form.currency)} />
              <div className="border-t border-line pt-1">
                <Row k={<b className="text-ink">Total</b>} v={<b className="text-ink">{fmtMoney(t.total, form.currency)}</b>} />
              </div>
              {e.fields.total !== undefined && <Row k={<span className="text-muted">Document says</span>} v={<span className={cx(Math.abs(e.fields.total - t.total) > 0.01 ? 'text-warn-fg' : 'text-muted')}>{fmtMoney(e.fields.total, form.currency)}</span>} />}
            </dl>
          )}
        </div>
      </Card>

      <Card label="Before you confirm" title="Checks">
        <ul className="space-y-1.5">
          {checks.map((c, i) => (
            <li key={i} className={cx('flex items-start gap-2 rounded-ctl px-3 py-2 text-[12.5px]', c.tone === 'error' ? 'bg-bad-bg text-bad-fg' : c.tone === 'warning' ? 'bg-warn-bg text-warn-fg' : 'bg-ok-bg text-ok-fg')}>
              {c.tone === 'error' ? <XCircle size={14} className="mt-0.5 shrink-0" /> : c.tone === 'warning' ? <AlertTriangle size={14} className="mt-0.5 shrink-0" /> : <CheckCircle2 size={14} className="mt-0.5 shrink-0" />}
              <span>{c.text}</span>
            </li>
          ))}
          {checks.length === 0 && <li className="text-[12.5px] text-muted">No issues found.</li>}
        </ul>
        <div className="mt-4 flex items-center justify-between gap-3 border-t border-line pt-4">
          <Button variant="destructive" icon={<Trash2 size={14} />} onClick={() => setDiscardOpen(true)}>
            Discard
          </Button>
          <div className="flex items-center gap-3">
            <span className="text-[12px] text-muted">{errors.length ? `Fix ${errors.length} issue${errors.length === 1 ? '' : 's'} to continue` : form.type === 'invoice' ? 'The agent processes it next' : 'Saved and linked by PO number'}</span>
            <Button variant="primary" disabled={errors.length > 0 || saving} onClick={() => void confirm()}>
              {cta}
            </Button>
          </div>
        </div>
      </Card>

      <Modal
        open={discardOpen}
        onClose={() => setDiscardOpen(false)}
        label={doc.id}
        title="Discard this document?"
        footer={
          <>
            <Button onClick={() => setDiscardOpen(false)}>Cancel</Button>
            <Button
              variant="destructive"
              onClick={() => {
                discardDocument(doc.id, reason.trim());
                setDiscardOpen(false);
                navigate('/upload');
              }}
            >
              Discard
            </Button>
          </>
        }
      >
        <p className="text-[13px] text-body">Nothing is created from it. It stays in the list as Discarded, with the reason in its log.</p>
        <textarea className="input mt-3 h-[80px] resize-none py-2" placeholder="Reason (e.g. wrong file, uploaded twice)" value={reason} onChange={(ev) => setReason(ev.target.value)} />
      </Modal>
    </div>
  );
}

function F({ label, children, hint, flag }: { label: ReactNode; children: ReactNode; hint?: ReactNode; flag?: 'low' | 'missing' | null }) {
  return (
    <label className="block min-w-0">
      <span className="mb-1.5 flex items-center justify-between gap-2 text-[12.5px] font-medium text-ink">
        {label}
        {flag && <span className="rounded-full bg-warn-bg px-1.5 py-px text-[10.5px] font-medium text-warn-fg">{flag === 'low' ? 'check' : 'not found'}</span>}
      </span>
      <span className={cx('block rounded-ctl', flag && 'ring-2 ring-[#F5C46B]/70')}>{children}</span>
      {hint && <span className="mt-1 block truncate text-[11.5px] text-muted">{hint}</span>}
    </label>
  );
}

function PersonSelect({ value, onChange, allowEmpty }: { value: string; onChange: (v: string) => void; allowEmpty?: string }) {
  return (
    <select className="input cursor-pointer" value={value} onChange={(ev) => onChange(ev.target.value)}>
      <option value="">{allowEmpty ?? 'Choose requester…'}</option>
      {Object.values(PEOPLE).map((p) => (
        <option key={p.name} value={p.name}>
          {p.name} · {p.department}
        </option>
      ))}
    </select>
  );
}

function Row({ k, v }: { k: ReactNode; v: ReactNode }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="text-muted">{k}</dt>
      <dd className="font-mono tabular-nums">{v}</dd>
    </div>
  );
}

/* ------------------------------ confirmed / discarded ------------------------------ */

function DocSummary({ doc }: { doc: DocRecord }) {
  const invoices = useStore((s) => s.invoices);
  const pos = useStore((s) => s.pos);
  const vendors = useStore((s) => s.vendors);
  const audit = useStore((s) => s.audit);
  const state = useStore.getState();
  const entries = useMemo(() => audit.filter((a) => a.invoiceId === doc.id).sort((a, b) => b.timestamp - a.timestamp), [audit, doc.id]);
  const inv = doc.type === 'invoice' && doc.recordRef ? invoices[doc.recordRef] : undefined;
  const poNo = doc.type === 'po' ? doc.number : doc.poNo;
  const onPo = poNo ? Object.values(invoices).filter((i) => i.poNo === poNo) : [];

  return (
    <div className="space-y-4">
      <Card label="Result" title={doc.status === 'discarded' ? 'Discarded' : `Became ${doc.recordRef}`}>
        {doc.status === 'discarded' ? (
          <p className="text-[13px] text-body">Nothing was created from this document.{doc.note ? ` Reason: ${doc.note}` : ''}</p>
        ) : (
          <div className="space-y-3 text-[13px]">
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2 rounded-ctl border border-line p-3">
              <Row k="Type" v={<span className="font-sans">{DOC_TYPE_LABEL[doc.type]}</span>} />
              <Row k="Number" v={doc.number} />
              <Row k="PO" v={poNo ?? 'none'} />
              <Row k="Supplier" v={<span className="font-sans">{(doc.vendorId && vendors[doc.vendorId]?.name) || 'Same as the PO'}</span>} />
              <Row k="Source" v={<span className="font-sans">{doc.source}</span>} />
              <Row k="Confirmed" v={<span className="font-sans">{doc.confirmedBy?.split(' ')[0]} · {doc.confirmedAt ? fmtDateTime(doc.confirmedAt) : ''}</span>} />
            </dl>
            {inv && (
              <div className="flex items-center justify-between gap-3 rounded-ctl border border-primary-soft-border bg-primary-soft/50 px-3 py-2.5">
                <span className="flex items-center gap-2">
                  <b className="font-mono text-[12.5px] text-ink">{inv.id}</b>
                  <StatusBadge inv={inv} />
                </span>
                <Button size="sm" variant="primary" onClick={() => navigate(`/invoice/${inv.id}`)}>
                  Open invoice
                </Button>
              </div>
            )}
            {doc.status === 'waiting' && (
              <p className="flex items-start gap-2 rounded-ctl bg-info-bg px-3 py-2 text-[12.5px] text-info-fg">
                <Info size={14} className="mt-0.5 shrink-0" /> {poNo} is not in the system yet. Upload it and this goods receipt links automatically; any invoice on {poNo} is then re-checked.
              </p>
            )}
            {doc.type !== 'invoice' && poNo && (
              <div>
                <MonoLabel className="mb-1.5">On {poNo}</MonoLabel>
                <ul className="space-y-1 text-[12.5px]">
                  <li className="flex justify-between">
                    <span className="text-muted">Purchase order</span>
                    <span className={cx('font-mono', pos[poNo] ? 'text-ink' : 'text-bad-fg')}>{pos[poNo] ? poNo : 'not uploaded yet'}</span>
                  </li>
                  <li className="flex justify-between">
                    <span className="text-muted">Goods receipts</span>
                    <span className="font-mono text-ink">{grnNumbers(state, poNo).join(' + ') || 'none'}</span>
                  </li>
                  {onPo.map((i) => (
                    <li key={i.id} className="flex items-center justify-between">
                      <button type="button" className="font-mono text-primary hover:underline" onClick={() => navigate(`/invoice/${i.id}`)}>
                        {i.id}
                      </button>
                      <StatusBadge inv={i} />
                    </li>
                  ))}
                  {onPo.length === 0 && <li className="text-muted">No invoice on {poNo} yet.</li>}
                </ul>
              </div>
            )}
          </div>
        )}
      </Card>
      <Card label="Audit trail" title="Document log">
        {entries.length ? <AuditLog entries={entries} /> : <p className="text-[13px] text-muted">No entries.</p>}
      </Card>
      {doc.status !== 'discarded' && (
        <Card label="Read from the file" title={doc.extraction.ok ? `Confidence ${doc.extraction.confidence}%` : 'Entered by hand'}>
          <p className="text-[12.5px] text-muted">{doc.extraction.message}</p>
          {doc.extraction.ok && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {Object.entries(doc.extraction.fields).map(([k, v]) => (
                <Badge key={k} tone="grey" dot={false}>
                  <span className="text-label">{k}</span> {String(v)}
                </Badge>
              ))}
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
