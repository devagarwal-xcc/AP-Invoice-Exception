/**
 * AP Invoice Exception: prototype backend.
 *
 * - Owns the demo data. On first start (or POST /api/reset) it builds the database from the seed data
 *   in server/seed/mockData.ts and saves it to server/data/db.json.
 * - Serves the full state to the web app (GET /api/state) and stores every change (PUT /api/state),
 *   so data survives a page refresh and is shared by all open tabs.
 * - Also exposes read-only REST endpoints (vendors, invoices, POs, GRNs, threads, audit) for inspection.
 *
 * The agent rules still run in the browser (src/agent/engine.ts): this is a basic persistence backend,
 * not a real ERP. Sign-in lives in server/auth.ts. There is no "pay" endpoint.
 */
import express, { type Request, type Response } from 'express';
import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildInitialState } from './seed/buildSeed';
import { pickPersisted, type PersistedData } from '../src/store/persist';
import type { Invoice } from '../src/types';
import { authRouter, requireAuth, setVendorNames } from './auth';

const PORT = Number(process.env.PORT ?? 4000);
const HERE = dirname(fileURLToPath(import.meta.url));
const DB_FILE = process.env.DB_FILE ?? join(HERE, 'data', 'db.json');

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
        db.data.documents ??= []; // older databases predate document uploads
        return db;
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

// Auth + uploads first; everything else under /api (except health) needs a signed-in user.
setVendorNames(() => Object.values(db.data.vendors).map((v) => v.name));
app.use('/api', authRouter);
app.use('/api', (req, res, next) => (req.path === '/health' ? next() : requireAuth(req, res, next)));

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

app.use('/api', (_req, res) => res.status(404).json({ error: 'Unknown endpoint' }));

app.listen(PORT, () => {
  console.log(`[api] AP Invoice Exception backend on http://localhost:${PORT} (v${db.version}, ${Object.keys(db.data.invoices).length} invoices, db: ${DB_FILE})`);
});
