/**
 * Exports the legacy document reader and the upload review logic as a fixture for the Python port
 * (backend/app/documents and backend/app/engine/documents.py).
 *   npm run parity:export   (writes backend/tests/fixtures/documents_parity.json)
 *
 * 1. extractDocument() and pdfText() on every sample file (backend/app/seed/sample-docs).
 * 2. The upload scenarios S1–S10 and the guard rails, driven through the real store exactly as frontend/tests/smoke.ts
 *    does (upload → initialForm → checkForm → confirmDocument → agent), with a fixed clock. After each step it records
 *    the form, the checks, the result and what changed in the state.
 */
import { readFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { extractDocument, pdfText } from './support/extract';
import { buildInitialState, SAMPLE_DIR } from './support/buildSeed';
import { SAMPLE_FILES, sampleManifest } from './support/sampleDocs';
import { checkForm, initialForm, NEW_VENDOR, type DocForm } from '../src/store/documents';
import { pickPersisted } from '../src/store/persist';
import { useStore } from '../src/store/store';
import type { Extraction } from '../src/types';

const BACKEND = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'backend');
const OUT = join(BACKEND, 'tests', 'fixtures', 'documents_parity.json');
// The sample scenarios for the Upload page, served by the FastAPI backend at GET /api/v1/samples.
const MANIFEST = join(BACKEND, 'app', 'seed', 'sample_manifest.json');
const NOW = Date.UTC(2026, 11, 8, 9, 0, 0);
let clock = NOW;
Date.now = () => clock;

const mimeOf = (file: string) => (file.endsWith('.pdf') ? 'application/pdf' : 'image/png');

// 1. The reader on every sample
const samples = SAMPLE_FILES.map((f) => {
  const buf = readFileSync(join(SAMPLE_DIR, f.file));
  return { file: f.file, size: buf.length, text: f.format === 'pdf' ? pdfText(buf) : null, extraction: extractDocument(buf, mimeOf(f.file), f.file) };
});

// 2. The scenarios
type Adjust = Partial<Omit<DocForm, 'newVendor'>> & { newVendor?: Partial<DocForm['newVendor']> };
type Step =
  | { name: string; kind: 'upload'; file: string; adjust?: Adjust }
  | { name: string; kind: 'confirmExisting'; docId: string }
  | { name: string; kind: 'discardLast'; reason: string }
  | { name: string; kind: 'blank' }
  | { name: string; kind: 'checkLast'; adjust: Adjust };

const S10: Adjust = {
  type: 'invoice', vendorId: 'kestrel', number: 'KIT-71010', poNo: 'PO-8110', date: '2026-12-05', currency: 'GBP', terms: 'Net 30', taxRate: 20,
  edited: ['supplier', 'number', 'poNo', 'date', 'currency', 'lines'],
  lines: [{ description: 'Firewall configuration (fixed fee)', qty: 1, unitPrice: 1450 }, { description: 'Network switch 24-port', qty: 2, unitPrice: 310 }],
};

const STEPS: Step[] = [
  { name: 'S1 PO', kind: 'upload', file: 's1-summit-po-8101.pdf' },
  { name: 'S1 GRN', kind: 'upload', file: 's1-summit-grn-8501.pdf' },
  { name: 'S1 invoice', kind: 'upload', file: 's1-summit-invoice-SSG-61001.pdf' },
  { name: 'S2 PO', kind: 'upload', file: 's2-helios-po-8102.pdf' },
  { name: 'S2 invoice before GRN', kind: 'upload', file: 's2-helios-invoice-HIS-71002.pdf' },
  { name: 'S2 GRN re-checks the invoice', kind: 'upload', file: 's2-helios-grn-8502.pdf' },
  { name: 'S3 PO', kind: 'upload', file: 's3-meridian-po-8103.pdf' },
  { name: 'S3 GRN', kind: 'upload', file: 's3-meridian-grn-8503.pdf' },
  { name: 'S3 invoice price variance', kind: 'upload', file: 's3-meridian-invoice-MC-51003.pdf' },
  { name: 'S4 PO', kind: 'upload', file: 's4-atlas-po-8104.pdf' },
  { name: 'S4 GRN', kind: 'upload', file: 's4-atlas-grn-8504.pdf' },
  { name: 'S4 invoice short delivery', kind: 'upload', file: 's4-atlas-invoice-AE-61004.pdf' },
  { name: 'S5 PO links the waiting GRN', kind: 'upload', file: 's5-nordic-po-8106.pdf' },
  { name: 'S5 invoice', kind: 'upload', file: 's5-nordic-invoice-NOS-81006.pdf' },
  { name: 'S6 seeded invoice without PO', kind: 'confirmExisting', docId: 'DOC-0002' },
  { name: 'S7 duplicate', kind: 'upload', file: 's7-brightline-invoice-BP-45694-copy.pdf' },
  { name: 'S8 PO', kind: 'upload', file: 's8-orion-po-8108.pdf' },
  { name: 'S8 GRN', kind: 'upload', file: 's8-orion-grn-8508.pdf' },
  { name: 'S8 invoice over threshold', kind: 'upload', file: 's8-orion-invoice-OM-61008.pdf' },
  { name: 'S9 PO with a new supplier', kind: 'upload', file: 's9-granite-po-8109.pdf' },
  { name: 'S9 GRN', kind: 'upload', file: 's9-granite-grn-8509.pdf' },
  { name: 'S9 invoice', kind: 'upload', file: 's9-granite-invoice-GTC-1009.pdf' },
  { name: 'S10 PO', kind: 'upload', file: 's10-kestrel-po-8110.pdf' },
  { name: 'S10 GRN', kind: 'upload', file: 's10-kestrel-grn-8510.pdf' },
  { name: 'S10 scan typed in by hand', kind: 'upload', file: 's10-kestrel-invoice-KIT-71010-scan.png', adjust: S10 },
  { name: 'PO uploaded twice is blocked', kind: 'upload', file: 's1-summit-po-8101.pdf' },
  { name: 'discard', kind: 'discardLast', reason: 'Uploaded twice' },
  { name: 'empty form is blocked', kind: 'blank' },
  { name: 'new supplier that already exists', kind: 'checkLast', adjust: { vendorId: NEW_VENDOR, newVendor: { name: 'Summit Safety Gear' } } },
  { name: 'second delivery adds quantities', kind: 'upload', file: 's3-meridian-grn-8503.pdf', adjust: { number: 'GRN-8599', lines: [{ description: 'Glycerine USP 99.5% (25kg)', qty: 5, unitPrice: 0 }] } },
];

const S = () => useStore.getState();
const clone = <T>(x: T): T => JSON.parse(JSON.stringify(x));
const changedEntries = <T>(before: Record<string, T>, after: Record<string, T>) =>
  Object.fromEntries(Object.entries(after).filter(([k, v]) => JSON.stringify(before[k]) !== JSON.stringify(v)));
const applyAdjust = (form: DocForm, a?: Adjust) => {
  if (!a) return form;
  const { newVendor, ...rest } = a;
  Object.assign(form, rest);
  if (newVendor) Object.assign(form.newVendor, newVendor);
  return form;
};
const BLANK: Extraction = { ok: false, message: '', detectedType: null, confidence: 0, fields: {}, fieldConfidence: {}, lines: [] };

async function waitForAgent() {
  for (let k = 0; k < 100 && S().processing && !S().processing!.done; k++) await new Promise((r) => setTimeout(r, 50));
}

async function main() {
  S().hydrate(pickPersisted(buildInitialState(NOW)), 1, { newEpoch: true });
  S().setSpeed(4);
  S().setRole('clerk');
  const steps = [];
  let lastDoc = '';
  for (const step of STEPS) {
    clock += 3 * 60_000;
    const before = clone(pickPersisted(S()));
    const toastIds = new Set(S().toasts.map((t) => t.id));
    let docId = '';
    let upload: { fileId: string; fileName: string; mime: string; size: number; extraction: Extraction } | null = null;
    let form: DocForm | null = null;
    let checks = null;
    let result = null;
    if (step.kind === 'upload' || step.kind === 'blank') {
      if (step.kind === 'upload') {
        const buf = readFileSync(join(SAMPLE_DIR, step.file));
        upload = { fileId: `sample:${step.file}`, fileName: step.file, mime: mimeOf(step.file), size: buf.length, extraction: extractDocument(buf, mimeOf(step.file), step.file) };
      } else upload = { fileId: 'sample:x', fileName: 'x.png', mime: 'image/png', size: 1, extraction: BLANK };
      docId = S().addUploadedDocument(upload);
    } else if (step.kind === 'confirmExisting') docId = step.docId;
    else docId = lastDoc;

    if (step.kind === 'discardLast') S().discardDocument(docId, step.reason);
    else {
      const doc = S().documents.find((d) => d.id === docId)!;
      form = applyAdjust(initialForm(S(), doc), step.kind === 'upload' || step.kind === 'checkLast' ? step.adjust : undefined);
      checks = checkForm(S(), doc, form);
      if (step.kind !== 'checkLast') {
        result = await S().confirmDocument(docId, clone(form));
        await waitForAgent();
      }
    }
    lastDoc = docId;
    const after = clone(pickPersisted(S()));
    const oldFeed = new Set(before.feed.map((f) => f.id));
    const oldNotes = new Set(before.notifications.map((n) => n.id));
    const toast = S().toasts.filter((t) => !toastIds.has(t.id)).pop();
    steps.push({
      ...step,
      at: clock,
      docId,
      upload,
      form,
      checks,
      result,
      notice: toast ? { tone: toast.tone, title: toast.title, message: toast.message } : null,
      invoices: changedEntries(before.invoices, after.invoices),
      pos: changedEntries(before.pos, after.pos),
      grns: changedEntries(before.grns, after.grns),
      vendors: changedEntries(before.vendors, after.vendors),
      vendorMeta: changedEntries(before.catalog.vendorMeta, after.catalog.vendorMeta),
      documents: after.documents,
      newAudit: after.audit.slice(before.audit.length),
      newFeed: after.feed.filter((f) => !oldFeed.has(f.id)),
      newNotifications: after.notifications.filter((n) => !oldNotes.has(n.id)),
      threads: after.threads,
      counters: after.counters,
    });
    console.log(`  ${step.name}: ${result ? (result.ok ? result.summary : `blocked: ${result.error}`) : step.kind}${toast ? ` · ${toast.title}` : ''}`);
  }
  mkdirSync(dirname(OUT), { recursive: true });
  writeFileSync(OUT, JSON.stringify({ generatedFrom: 'frontend/tests/support/extract.ts + frontend/src/store/documents.ts via frontend/tests/export-documents.ts', now: NOW, samples, steps, final: pickPersisted(S()) }));
  writeFileSync(MANIFEST, `${JSON.stringify(sampleManifest(), null, 2)}\n`);
  console.log(`wrote ${OUT} and ${MANIFEST}\n  ${samples.length} samples, ${steps.length} steps`);
  process.exit(0);
}

void main();
