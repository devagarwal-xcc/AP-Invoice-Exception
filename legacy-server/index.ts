/**
 * AP Invoice Exception: prototype backend.
 *
 * - Owns the demo data. On first start (or POST /api/reset) it builds the database from the seed data
 *   in server/seed/mockData.ts and saves it to server/data/db.json.
 * - Serves the full state to the web app (GET /api/state) and stores every change (PUT /api/state),
 *   so data survives a page refresh and is shared by all open tabs.
 * - Also exposes read-only REST endpoints (vendors, invoices, POs, GRNs, threads, audit) for inspection.
 *
 * - Upload page: stores uploaded files (server/data/uploads), reads them (server/extract.ts) and serves them back;
 *   serves the sample documents for testing (server/seed/sample-docs).
 *
 * The agent rules still run in the browser (src/agent/engine.ts): this is a basic persistence backend,
 * not a real ERP. There is no authentication and no "pay" endpoint.
 */
import express, { type Request, type Response } from 'express';
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { randomBytes } from 'node:crypto';
import { dirname, extname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildInitialState, SAMPLE_DIR } from './seed/buildSeed';
import { sampleManifest, SAMPLE_FILES } from './seed/sampleDocs';
import { extractDocument } from './extract';
import { pickPersisted, type PersistedData } from '../frontend/src/store/persist';
import type { Invoice } from '../frontend/src/types';

const PORT = Number(process.env.PORT ?? 4000);
const HERE = dirname(fileURLToPath(import.meta.url));
const DB_FILE = process.env.DB_FILE ?? join(HERE, 'data', 'db.json');
const UPLOAD_DIR = join(dirname(DB_FILE), 'uploads');
const MAX_UPLOAD = 20 * 1024 * 1024;
const MIME: Record<string, string> = { '.pdf': 'application/pdf', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg' };

interface Db {
  version: number;
  updatedAt: string;
  seededAt: string;
  data: PersistedData;
}

function seedDb(previousVersion = 0): Db {
  const now = new Date().toISOString();
  return { version: previousVersion + 1, updatedAt: now, seededAt: now, data: pickPersisted(buildInitialState()) };
}

function loadDb(): Db {
  if (existsSync(DB_FILE)) {
    try {
      const db = JSON.parse(readFileSync(DB_FILE, 'utf8')) as Db;
      if (db?.data?.invoices && typeof db.version === 'number') {
        if (Array.isArray(db.data.documents) && typeof db.data.counters?.doc === 'number') return db;
        console.warn('[api] db.json is from an older version (no uploaded documents): re-seeding');
        return seedDb(db.version);
      }
      console.warn('[api] db.json is malformed: re-seeding');
    } catch (e) {
      console.warn(`[api] could not read db.json (${(e as Error).message}): re-seeding`);
    }
  }
  return seedDb();
}

function saveDb() {
  mkdirSync(dirname(DB_FILE), { recursive: true });
  const tmp = `${DB_FILE}.tmp`;
  writeFileSync(tmp, JSON.stringify(db));
  renameSync(tmp, DB_FILE); // atomic replace, so a crash never leaves half a file
}

let db = loadDb();
saveDb();

const app = express();
app.use(express.json({ limit: '10mb' }));
app.use((req, _res, next) => {
  if (req.method !== 'GET') console.log(`[api] ${req.method} ${req.path}`);
  next();
});

const meta = () => ({ version: db.version, updatedAt: db.updatedAt, seededAt: db.seededAt });

/* ---------------- Whole-state endpoints used by the web app ---------------- */

app.get('/api/health', (_req, res) => res.json({ ok: true, ...meta(), invoices: Object.keys(db.data.invoices).length }));

app.get('/api/state', (_req, res) => res.json({ ...meta(), data: db.data }));

app.get('/api/version', (_req, res) => res.json({ version: db.version, updatedAt: db.updatedAt }));

app.put('/api/state', (req: Request, res: Response) => {
  const data = req.body?.data as PersistedData | undefined;
  if (!data || typeof data !== 'object' || !data.invoices || !data.settings || !Array.isArray(data.audit)) {
    res.status(400).json({ error: 'Body must be { baseVersion, data } with the persisted app state' });
    return;
  }
  // Last write wins (demo). A real system would reject stale baseVersion values or merge per record.
  db = { ...db, version: db.version + 1, updatedAt: new Date().toISOString(), data };
  saveDb();
  res.json({ version: db.version, updatedAt: db.updatedAt });
});

app.post('/api/reset', (_req, res) => {
  rmSync(UPLOAD_DIR, { recursive: true, force: true }); // uploaded files belong to the old data
  db = seedDb(db.version);
  saveDb();
  console.log(`[api] database re-seeded (v${db.version})`);
  res.json({ ...meta(), data: db.data });
});

/* ---------------- Read-only REST views (for inspection / future clients) ---------------- */

const summary = (i: Invoice) => ({
  id: i.id,
  vendor: db.data.vendors[i.vendorId]?.name,
  vendorRef: i.vendorRef,
  amount: i.total,
  currency: i.currency,
  receivedAt: new Date(i.receivedAt).toISOString(),
  poNo: i.poNo,
  status: i.status,
  exceptionType: i.exceptionType,
  approval: i.approval,
  escalated: i.escalated,
  resolution: i.resolution ?? null,
});

app.get('/api/vendors', (_req, res) => res.json(Object.values(db.data.vendors)));

app.get('/api/invoices', (req, res) => {
  const { status, vendor } = req.query as { status?: string; vendor?: string };
  const list = Object.values(db.data.invoices)
    .filter((i) => !status || i.status.toLowerCase() === status.toLowerCase())
    .filter((i) => !vendor || i.vendorId === vendor)
    .sort((a, b) => b.receivedAt - a.receivedAt)
    .map(summary);
  res.json(list);
});

app.get('/api/invoices/:id', (req, res) => {
  const inv = db.data.invoices[req.params.id];
  if (!inv) {
    res.status(404).json({ error: `Invoice ${req.params.id} not found` });
    return;
  }
  const po = inv.poNo ? db.data.pos[inv.poNo] ?? null : null;
  res.json({
    invoice: inv,
    vendor: db.data.vendors[inv.vendorId],
    po,
    grn: po ? db.data.grns[po.no] ?? null : null,
    threads: db.data.threads.filter((t) => t.invoiceId === inv.id),
    audit: db.data.audit.filter((a) => a.invoiceId === inv.id).sort((a, b) => a.timestamp - b.timestamp),
  });
});

app.get('/api/pos', (_req, res) => res.json(Object.values(db.data.pos)));
app.get('/api/grns', (_req, res) => res.json(Object.values(db.data.grns)));
app.get('/api/threads', (_req, res) => res.json(db.data.threads));
app.get('/api/audit', (req, res) => {
  const { invoiceId } = req.query as { invoiceId?: string };
  res.json(db.data.audit.filter((a) => !invoiceId || a.invoiceId === invoiceId));
});
app.get('/api/settings', (_req, res) => res.json(db.data.settings));
app.get('/api/catalog', (_req, res) => res.json(db.data.catalog));

/* ---------------- Upload page: files, reading, samples ---------------- */

/**
 * Upload one file as the raw request body (Content-Type = the file's type, X-File-Name = URL-encoded name).
 * Stores it, reads it, and returns { fileId, fileName, mime, size, extraction }. It does not create any
 * record: the web app shows the extraction for review and creates records only when a person confirms.
 */
app.post('/api/documents/upload', express.raw({ type: () => true, limit: MAX_UPLOAD }), (req: Request, res: Response) => {
  const fileName = decodeURIComponent(String(req.header('x-file-name') ?? 'upload')).replace(/[\\/]/g, '_').slice(0, 160);
  const ext = extname(fileName).toLowerCase();
  const buf = req.body as Buffer;
  if (!MIME[ext]) {
    res.status(415).json({ error: 'Only PDF, PNG or JPG files can be uploaded' });
    return;
  }
  if (!Buffer.isBuffer(buf) || buf.length === 0) {
    res.status(400).json({ error: 'The file is empty' });
    return;
  }
  mkdirSync(UPLOAD_DIR, { recursive: true });
  const fileId = `F-${Date.now().toString(36)}${randomBytes(3).toString('hex')}${ext}`;
  writeFileSync(join(UPLOAD_DIR, fileId), buf);
  const mime = MIME[ext];
  const extraction = extractDocument(buf, mime, fileName);
  console.log(`[api] stored ${fileName} as ${fileId} (${buf.length} bytes, ${extraction.ok ? `read: ${extraction.detectedType ?? 'unknown type'}, ${extraction.confidence}%` : 'not readable'})`);
  res.json({ fileId, fileName, mime, size: buf.length, extraction });
});

/** An uploaded file (F-xxxx.pdf) or a sample file (sample:<name>), for preview and download. */
app.get('/api/files/:fileId', (req, res) => {
  const id = req.params.fileId;
  let path: string | null = null;
  if (/^F-[a-z0-9]+\.(pdf|png|jpe?g)$/.test(id)) path = join(UPLOAD_DIR, id);
  else if (id.startsWith('sample:') && SAMPLE_FILES.some((f) => f.file === id.slice(7))) path = join(SAMPLE_DIR, id.slice(7));
  if (!path || !existsSync(path)) {
    res.status(404).json({ error: 'File not found' });
    return;
  }
  res.type(MIME[extname(path).toLowerCase()] ?? 'application/octet-stream');
  res.setHeader('Content-Disposition', `inline; filename="${id.replace(/^sample:/, '')}"`);
  res.send(readFileSync(path));
});

/** Sample documents for testing the Upload page, grouped by scenario. */
app.get('/api/samples', (_req, res) => res.json(sampleManifest()));
app.get('/api/samples/:file', (req, res) => {
  const f = SAMPLE_FILES.find((x) => x.file === req.params.file);
  if (!f || !existsSync(join(SAMPLE_DIR, f.file))) {
    res.status(404).json({ error: 'Sample not found' });
    return;
  }
  res.type(MIME[extname(f.file)]);
  res.setHeader('Content-Disposition', `attachment; filename="${f.file}"`);
  res.send(readFileSync(join(SAMPLE_DIR, f.file)));
});

app.get('/api/documents', (_req, res) => res.json(db.data.documents ?? []));

app.use('/api', (_req, res) => res.status(404).json({ error: 'Unknown endpoint' }));

app.listen(PORT, () => {
  console.log(`[api] AP Invoice Exception backend on http://localhost:${PORT} (v${db.version}, ${Object.keys(db.data.invoices).length} invoices, db: ${DB_FILE})`);
});
