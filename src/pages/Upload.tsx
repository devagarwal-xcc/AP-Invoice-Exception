import { useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { AlertTriangle, ArrowRight, Download, FileText, FileUp, Image as ImageIcon, Link2, Loader2, Plus, UploadCloud } from 'lucide-react';
import { useStore } from '../store/store';
import { navigate } from '../router';
import { v1, type SampleSetInfo } from '../store/api';
import { useDemoMode } from '../store/useMe';
import { DOC_TYPE_LABEL } from '../store/documents';
import { Badge, Button, Card, EmptyState, MonoLabel, Segmented, Tooltip, cx } from '../components/ui';
import { fmtRelative } from '../agent/format';
import type { DocRecord, DocStatus, DocType } from '../types';

type Tab = 'all' | DocStatus;
const TABS: { key: Tab; label: string }[] = [
  { key: 'all', label: 'All' },
  { key: 'needs_review', label: 'Needs review' },
  { key: 'waiting', label: 'Waiting for PO' },
  { key: 'linked', label: 'Linked' },
  { key: 'discarded', label: 'Discarded' },
];

export const TYPE_TONE: Record<DocType, 'blue' | 'amber' | 'green'> = { invoice: 'blue', po: 'amber', grn: 'green' };
export const SHORT_TYPE: Record<DocType, string> = { invoice: 'Invoice', po: 'PO', grn: 'GRN' };

export function DocStatusBadge({ doc }: { doc: DocRecord }) {
  if (doc.status === 'needs_review') return <Badge tone="amber">Needs review</Badge>;
  if (doc.status === 'waiting') return <Badge tone="blue">{doc.note ?? 'Waiting for PO'}</Badge>;
  if (doc.status === 'discarded') return <Badge tone="grey">Discarded</Badge>;
  return <Badge tone="green">Linked{doc.type === 'invoice' && doc.recordRef ? ` · ${doc.recordRef}` : ''}</Badge>;
}

interface Pending {
  key: string;
  name: string;
  error?: string;
}

export function UploadPage() {
  const documents = useStore((s) => s.documents);
  const vendors = useStore((s) => s.vendors);
  const uploadDocument = useStore((s) => s.uploadDocument);
  const toast = useStore((s) => s.toast);
  const [typeHint, setTypeHint] = useState<'auto' | DocType>('auto');
  const [pending, setPending] = useState<Pending[]>([]);
  const [samples, setSamples] = useState<SampleSetInfo[] | null>(null);
  const [tab, setTab] = useState<Tab>('all');
  const [drag, setDrag] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const demo = useDemoMode();
  useEffect(() => {
    if (!demo) return; // test documents only in demo mode
    v1.samples().then(setSamples).catch(() => setSamples([]));
  }, [demo]);

  const counts = useMemo(() => {
    const c: Record<string, number> = { all: documents.length };
    documents.forEach((d) => (c[d.status] = (c[d.status] ?? 0) + 1));
    return c;
  }, [documents]);
  const rows = tab === 'all' ? documents : documents.filter((d) => d.status === tab);
  const added = useMemo(() => new Set(documents.filter((d) => d.status !== 'discarded').map((d) => d.fileName)), [documents]);

  async function handleFiles(files: { blob: Blob; name: string }[], openSingle = true) {
    const ids: string[] = [];
    for (const f of files) {
      const key = `${f.name}-${Math.random()}`;
      setPending((p) => [...p, { key, name: f.name }]);
      try {
        ids.push(await uploadDocument(f.blob, f.name, typeHint === 'auto' ? undefined : typeHint));
        setPending((p) => p.filter((x) => x.key !== key));
      } catch (e) {
        setPending((p) => p.map((x) => (x.key === key ? { ...x, error: (e as Error).message } : x)));
      }
    }
    if (ids.length === 1 && openSingle) navigate(`/upload/${ids[0]}`);
    else if (ids.length > 1) {
      toast('success', `${ids.length} documents uploaded`, 'Review each one to confirm what was read');
      setTab('needs_review');
    }
  }

  const onPick = (list: FileList | null) => {
    if (!list?.length) return;
    void handleFiles([...list].map((f) => ({ blob: f, name: f.name })));
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDrag(false);
    onPick(e.dataTransfer.files);
  };
  const addSamples = async (files: string[]) => {
    const blobs: { blob: Blob; name: string }[] = [];
    for (const f of files) {
      try {
        blobs.push({ blob: await v1.sampleFile(f), name: f });
      } catch (e) {
        toast('error', 'Sample not available', (e as Error).message);
      }
    }
    await handleFiles(blobs);
  };

  return (
    <div className="px-8 pb-10 pt-7">
      <div className="flex items-end justify-between gap-6">
        <div>
          <MonoLabel>Upload documents</MonoLabel>
          <h1 className="mt-1 text-[28px] font-extrabold">Invoices, purchase orders and goods receipts</h1>
          <p className="mt-1 max-w-[760px] text-[13.5px] text-muted">
            Upload any document at any time, on its own or together. Documents are linked by <b className="font-semibold text-ink">PO number</b>: when a missing PO or goods receipt arrives, the agent re-checks the invoice that was waiting for it.
          </p>
        </div>
      </div>

      <div className="mt-5 grid grid-cols-[minmax(0,1fr)_350px] items-start gap-4">
        <div className="space-y-4">
          {/* Drop zone */}
          <Card pad={false}>
            <div className="p-5">
              <label
                onDragOver={(e) => {
                  e.preventDefault();
                  setDrag(true);
                }}
                onDragLeave={() => setDrag(false)}
                onDrop={onDrop}
                className={cx(
                  'flex cursor-pointer flex-col items-center justify-center rounded-card border-2 border-dashed px-6 py-9 text-center transition-colors',
                  drag ? 'border-primary bg-primary-soft' : 'border-line-strong bg-[#FCFCFD] hover:border-primary-soft-border hover:bg-primary-soft/40',
                )}
              >
                <span className="flex h-12 w-12 items-center justify-center rounded-full border border-line bg-surface text-primary shadow-card">
                  <UploadCloud size={22} />
                </span>
                <span className="mt-3 text-[15px] font-semibold text-ink">Drop files here, or browse</span>
                <span className="mt-1 text-[12.5px] text-muted">PDF, PNG or JPG · up to 20 MB each · one file or several at once</span>
                <input ref={inputRef} type="file" multiple accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg" className="hidden" onChange={(e) => {
                  onPick(e.target.files);
                  e.target.value = '';
                }} />
              </label>
              <div className="mt-3 flex items-center justify-between gap-3">
                <div className="flex items-center gap-2.5 text-[12.5px] text-muted">
                  <span>Document type</span>
                  <Segmented
                    size="sm"
                    value={typeHint}
                    onChange={setTypeHint}
                    options={[
                      { value: 'auto', label: 'Detect automatically' },
                      { value: 'invoice', label: 'Invoice' },
                      { value: 'po', label: 'PO' },
                      { value: 'grn', label: 'Goods receipt' },
                    ]}
                  />
                </div>
                <span className="text-[12px] text-muted">Nothing is created until you review and confirm.</span>
              </div>
              {pending.length > 0 && (
                <ul className="mt-3 space-y-1.5">
                  {pending.map((p) => (
                    <li key={p.key} className={cx('flex items-center gap-2.5 rounded-ctl border px-3 py-2 text-[12.5px]', p.error ? 'border-[#F3C7C3] bg-bad-bg text-bad-fg' : 'border-line bg-surface text-body')}>
                      {p.error ? <AlertTriangle size={14} /> : <Loader2 size={14} className="animate-spin text-primary" />}
                      <span className="font-mono text-[11.5px]">{p.name}</span>
                      <span className="flex-1">{p.error ? `: ${p.error}` : ': uploading and reading…'}</span>
                      {p.error && (
                        <button type="button" className="text-[12px] underline" onClick={() => setPending((x) => x.filter((y) => y.key !== p.key))}>
                          Dismiss
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </Card>

          {/* Documents */}
          <div className="card">
            <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
              <div className="flex gap-1">
                {TABS.map((t) => (
                  <button
                    type="button"
                    key={t.key}
                    onClick={() => setTab(t.key)}
                    className={cx('whitespace-nowrap rounded-ctl px-2.5 py-1.5 text-[13px] transition-colors', tab === t.key ? 'bg-primary-soft font-semibold text-primary' : 'text-body hover:bg-subtle')}
                  >
                    {t.label}
                    <span className={cx('ml-1.5 font-mono text-[11px]', tab === t.key ? 'text-primary' : 'text-label')}>{counts[t.key] ?? 0}</span>
                  </button>
                ))}
              </div>
                          </div>
            {rows.length === 0 ? (
              <div className="p-4">
                <EmptyState
                  icon={<FileUp size={20} />}
                  title={tab === 'all' ? 'No documents uploaded yet' : `No documents ${TABS.find((t) => t.key === tab)!.label.toLowerCase()}`}
                  body={tab === 'all' ? 'Drop a PDF above, or add one of the sample documents on the right.' : 'Documents move between these tabs as they are reviewed and linked.'}
                />
              </div>
            ) : (
              <table className="w-full table-fixed">
                <colgroup>
                  <col className="w-[27%]" />
                  <col className="w-[9%]" />
                  <col className="w-[14%]" />
                  <col className="w-[12%]" />
                  <col className="w-[17%]" />
                  <col className="w-[21%]" />
                </colgroup>
                <thead>
                  <tr>
                    <th className="th">Document</th>
                    <th className="th">Type</th>
                    <th className="th">Number</th>
                    <th className="th">PO</th>
                    <th className="th">Supplier</th>
                    <th className="th">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((d) => (
                    <tr key={d.id} onClick={() => navigate(`/upload/${d.id}`)} className="cursor-pointer transition-colors hover:bg-[#F7F9FF]">
                      <td className="td">
                        <div className="flex items-center gap-2.5">
                          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-subtle text-muted">{d.mime.startsWith('image/') ? <ImageIcon size={15} /> : <FileText size={15} />}</span>
                          <span className="min-w-0">
                            <span className="block truncate text-[12px] text-muted">
                              <b className="font-mono font-semibold text-ink">{d.id}</b> · {d.uploadedBy.split(' ')[0]} · {fmtRelative(d.uploadedAt)}
                            </span>
                            <span className="block truncate font-mono text-[11px] text-label" title={d.fileName}>
                              {d.fileName}
                            </span>
                          </span>
                        </div>
                      </td>
                      <td className="td">
                        <Badge tone={TYPE_TONE[d.type]} dot={false}>
                          {SHORT_TYPE[d.type]}
                        </Badge>
                      </td>
                      <td className="td truncate font-mono text-[12px]">{d.number ?? d.extraction.fields.number ?? <span className="text-muted">-</span>}</td>
                      <td className="td truncate font-mono text-[12px]">{d.poNo ?? (d.type === 'po' ? d.number : d.extraction.fields.poNo) ?? <span className="text-muted">-</span>}</td>
                      <td className="td truncate text-[13px]">{(d.vendorId && vendors[d.vendorId]?.name) ?? d.extraction.fields.supplier ?? <span className="text-muted">Not read</span>}</td>
                      <td className="td">
                        <div className="flex items-center justify-between gap-2">
                          <DocStatusBadge doc={d} />
                          {d.status === 'needs_review' && <ArrowRight size={14} className="text-primary" />}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>

        {/* Right column: how linking works + sample documents */}
        <div className="space-y-4">
          <Card label="How it works" title="Linked by PO number">
            <ol className="space-y-2.5 text-[12.5px] text-body">
              {[
                ['Upload', 'Any document, any time: PO, goods receipt or invoice.'],
                ['Review', 'Check what was read. Unsure fields are highlighted; scans are typed in by hand.'],
                ['Link', 'The PO number connects the three. A goods receipt without its PO waits for it.'],
                ['Agent', 'An invoice runs the 3-way match. A late PO or goods receipt re-checks the waiting invoice.'],
              ].map(([t, d], i) => (
                <li key={t} className="flex gap-2.5">
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-primary-soft font-mono text-[10.5px] font-semibold text-primary">{i + 1}</span>
                  <span>
                    <b className="font-semibold text-ink">{t}.</b> {d}
                  </span>
                </li>
              ))}
            </ol>
          </Card>

          {demo && (
          <Card label="For testing" title="Sample documents" action={<Link2 size={15} className="text-label" />}>
            <p className="-mt-1 mb-3 text-[12.5px] text-muted">Ten scenarios. Add a file to upload it as if you dropped it, or download it.</p>
            {samples === null ? (
              <p className="flex items-center gap-2 text-[12.5px] text-muted">
                <Loader2 size={14} className="animate-spin" /> Loading samples…
              </p>
            ) : samples.length === 0 ? (
              <p className="text-[12.5px] text-muted">Samples are not available (backend not reachable).</p>
            ) : (
              <div className="thin-scroll -mr-2 max-h-[720px] space-y-2.5 overflow-y-auto pr-2">
                {samples.map((set) => (
                  <SampleSetCard key={set.id} set={set} added={added} onAdd={(files) => void addSamples(files)} />
                ))}
              </div>
            )}
          </Card>
          )}
        </div>
      </div>
    </div>
  );
}

function SampleSetCard({ set, added, onAdd }: { set: SampleSetInfo; added: Set<string>; onAdd: (files: string[]) => void }) {
  const [open, setOpen] = useState(false);
  const remaining = set.files.filter((f) => !added.has(f.file));
  return (
    <div className="rounded-ctl border border-line bg-surface">
      <button type="button" onClick={() => setOpen(!open)} className="flex w-full items-start gap-2.5 px-3 py-2.5 text-left hover:bg-subtle/60">
        <span className="mt-0.5 rounded-md bg-subtle px-1.5 py-0.5 font-mono text-[10.5px] font-semibold text-muted">{set.id}</span>
        <span className="min-w-0 flex-1">
          <span className="block text-[13px] font-semibold text-ink">{set.title}</span>
          <span className="block text-[12px] text-muted">{set.files.length} file{set.files.length === 1 ? '' : 's'} · {remaining.length === 0 ? 'all added' : `${set.files.length - remaining.length} added`}</span>
        </span>
        <span className="text-[11.5px] text-primary">{open ? 'Hide' : 'Show'}</span>
      </button>
      {open && (
        <div className="border-t border-line px-3 pb-3 pt-2.5">
          <p className="text-[12px] text-body">{set.description}</p>
          <ol className="mt-2 list-decimal space-y-0.5 pl-4 text-[12px] text-muted">
            {set.steps.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ol>
          <p className="mt-2 rounded-md bg-ok-bg px-2 py-1.5 text-[12px] text-ok-fg">
            <b className="font-semibold">Expected:</b> {set.expect}
          </p>
          <ul className="mt-2.5 space-y-1.5">
            {set.files.map((f) => (
              <li key={f.file} className="flex items-center gap-2">
                <Badge tone={TYPE_TONE[f.type]} dot={false} className="w-[58px] justify-center">
                  {SHORT_TYPE[f.type]}
                </Badge>
                <span className="min-w-0 flex-1 truncate font-mono text-[11.5px] text-ink" title={f.file}>
                  {f.number}
                  {f.format === 'png' && <span className="ml-1 text-muted">(scan)</span>}
                </span>
                <Tooltip content="Download the file">
                  <a href={`/api/v1/samples/${encodeURIComponent(f.file)}`} className="flex h-7 w-7 items-center justify-center rounded-md text-muted hover:bg-subtle hover:text-ink" aria-label={`Download ${f.file}`}>
                    <Download size={14} />
                  </a>
                </Tooltip>
                <Button size="sm" variant={added.has(f.file) ? 'ghost' : 'soft'} className="h-7 px-2.5" icon={<Plus size={13} />} onClick={() => onAdd([f.file])} aria-label={`Add ${f.file}`}>
                  {added.has(f.file) ? 'Again' : 'Add'}
                </Button>
              </li>
            ))}
          </ul>
          {set.files.length > 1 && remaining.length > 0 && (
            <Button size="sm" variant="dashed" className="mt-2.5 w-full" icon={<Plus size={13} />} onClick={() => onAdd(remaining.map((f) => f.file))}>
              Add {remaining.length === set.files.length ? 'all' : 'remaining'} {remaining.length} to the review list
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

export const docTypeLabel = (t: DocType) => DOC_TYPE_LABEL[t];
