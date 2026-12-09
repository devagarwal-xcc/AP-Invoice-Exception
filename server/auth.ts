/**
 * Prototype authentication + document upload store.
 *
 * - Users live in server/data/users.json (separate from the invoice db, so "re-seed" never wipes accounts).
 * - Passwords are salted scrypt hashes. Sessions are random bearer tokens (kept in users.json sessions map).
 * - Role rules: requester and manager can sign in right after sign-up; a CLERK stays "pending"
 *   until a manager approves the account. Manager sign-up needs the MANAGER_SIGNUP_CODE.
 * - Uploaded files are stored on disk (server/data/uploads); the design doc targets S3/MinIO, which
 *   would replace saveUpload() without changing the API.
 *
 * Prototype-grade only: no rate limiting, no email verification, no HTTPS.
 */
import express, { type NextFunction, type Request, type Response } from 'express';
import { createHash, randomBytes, randomUUID, scryptSync, timingSafeEqual } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { manualOnly, parseFields, pdfText } from './extract';
import type { DocType, Extraction } from '../src/types';

type Role = 'clerk' | 'manager' | 'requester';
type Status = 'pending' | 'active' | 'rejected';

interface UserRec {
  id: string;
  name: string;
  email: string;
  role: Role;
  status: Status;
  salt: string;
  hash: string;
  createdAt: string;
  decidedBy?: string;
  decidedAt?: string;
}
interface UploadRec {
  id: string;
  name: string;
  mime: string;
  size: number;
  sha256: string;
  uploadedBy: string;
  uploadedAt: string;
}
interface Store {
  users: UserRec[];
  sessions: Record<string, string>; // token -> user id
  uploads: UploadRec[];
  docSeq: number;
}

const HERE = dirname(fileURLToPath(import.meta.url));
const DATA_DIR = process.env.DATA_DIR ?? join(HERE, 'data');
const FILE = join(DATA_DIR, 'users.json');
const UPLOAD_DIR = join(DATA_DIR, 'uploads');
const MANAGER_CODE = process.env.MANAGER_SIGNUP_CODE ?? 'NW-MGR-2026';
const MAX_FILE = 20 * 1024 * 1024;

const hashPw = (pw: string, salt: string) => scryptSync(pw, salt, 64).toString('hex');
function makeUser(name: string, email: string, role: Role, status: Status, pw: string): UserRec {
  const salt = randomBytes(16).toString('hex');
  return { id: randomUUID(), name, email: email.toLowerCase(), role, status, salt, hash: hashPw(pw, salt), createdAt: new Date().toISOString() };
}

function load(): Store {
  if (existsSync(FILE)) {
    try {
      const s = JSON.parse(readFileSync(FILE, 'utf8')) as Store;
      if (Array.isArray(s.users)) return { ...s, sessions: s.sessions ?? {}, uploads: s.uploads ?? [], docSeq: s.docSeq ?? 0 };
    } catch {
      /* fall through to seed */
    }
  }
  // Demo accounts so the prototype is usable on first run.
  return {
    users: [
      makeUser('Daniel Weber', 'daniel.weber@northwind-mfg.com', 'manager', 'active', 'Manager@123'),
      makeUser('Priya Sharma', 'priya.sharma@northwind-mfg.com', 'clerk', 'active', 'Clerk@123'),
      makeUser('Sophie Martin', 'sophie.martin@northwind-mfg.com', 'requester', 'active', 'Buyer@123'),
    ],
    sessions: {},
    uploads: [],
    docSeq: 0,
  };
}
let store = load();
function save() {
  mkdirSync(DATA_DIR, { recursive: true });
  const tmp = `${FILE}.tmp`;
  writeFileSync(tmp, JSON.stringify(store));
  renameSync(tmp, FILE);
}
save();

const pub = (u: UserRec) => ({ id: u.id, name: u.name, email: u.email, role: u.role, status: u.status, createdAt: u.createdAt, decidedBy: u.decidedBy, decidedAt: u.decidedAt });

declare module 'express-serve-static-core' {
  interface Request {
    user?: UserRec;
  }
}

/** Requires a valid bearer token for an active user. */
export function requireAuth(req: Request, res: Response, next: NextFunction) {
  const token = (req.headers.authorization ?? '').replace(/^Bearer\s+/i, '') || (typeof req.query.token === 'string' ? req.query.token : '');
  const uid = token && store.sessions[token];
  const user = uid ? store.users.find((u) => u.id === uid) : undefined;
  if (!user || user.status !== 'active') {
    res.status(401).json({ error: 'Sign in required' });
    return;
  }
  req.user = user;
  next();
}
export const requireRole =
  (...roles: Role[]) =>
  (req: Request, res: Response, next: NextFunction) => {
    if (!req.user || !roles.includes(req.user.role)) {
      res.status(403).json({ error: 'Your role cannot do this' });
      return;
    }
    next();
  };

function startSession(u: UserRec) {
  const token = randomBytes(32).toString('hex');
  store.sessions[token] = u.id;
  save();
  return token;
}

export const authRouter = express.Router();
const json = express.json({ limit: '100kb' });

authRouter.post('/auth/signup', json, (req, res) => {
  const { name, email, password, role, managerCode } = (req.body ?? {}) as Record<string, string>;
  if (!name?.trim() || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email ?? '')) return void res.status(400).json({ error: 'Enter your name and a valid email address' });
  if (!password || password.length < 8) return void res.status(400).json({ error: 'Password must be at least 8 characters' });
  if (!['clerk', 'manager', 'requester'].includes(role)) return void res.status(400).json({ error: 'Choose a role' });
  if (store.users.some((u) => u.email === email.toLowerCase())) return void res.status(409).json({ error: 'An account with this email already exists' });
  if (role === 'manager' && managerCode !== MANAGER_CODE) return void res.status(403).json({ error: 'Invalid manager sign-up code' });

  const status: Status = role === 'clerk' ? 'pending' : 'active';
  const user = makeUser(name.trim(), email, role as Role, status, password);
  store.users.push(user);
  const token = status === 'active' ? startSession(user) : undefined;
  save();
  res.status(201).json({ user: pub(user), token });
});

authRouter.post('/auth/login', json, (req, res) => {
  const { email, password } = (req.body ?? {}) as Record<string, string>;
  const user = store.users.find((u) => u.email === String(email ?? '').toLowerCase());
  const ok = user && timingSafeEqual(Buffer.from(hashPw(String(password ?? ''), user.salt), 'hex'), Buffer.from(user.hash, 'hex'));
  if (!user || !ok) return void res.status(401).json({ error: 'Incorrect email or password' });
  if (user.status === 'pending') return void res.status(403).json({ code: 'pending', error: 'Your clerk account is waiting for manager approval.' });
  if (user.status === 'rejected') return void res.status(403).json({ code: 'rejected', error: 'Your access request was declined by a manager.' });
  res.json({ user: pub(user), token: startSession(user) });
});

authRouter.get('/auth/me', requireAuth, (req, res) => res.json({ user: pub(req.user!) }));

authRouter.post('/auth/logout', requireAuth, (req, res) => {
  const token = (req.headers.authorization ?? '').replace(/^Bearer\s+/i, '');
  delete store.sessions[token];
  save();
  res.json({ ok: true });
});

/* ---- Manager: approve clerk accounts ---- */
authRouter.get('/auth/users', requireAuth, requireRole('manager'), (_req, res) => res.json(store.users.map(pub)));

for (const action of ['approve', 'reject'] as const) {
  authRouter.post(`/auth/users/:id/${action}`, requireAuth, requireRole('manager'), (req, res) => {
    const u = store.users.find((x) => x.id === req.params.id);
    if (!u) return void res.status(404).json({ error: 'User not found' });
    if (u.role !== 'clerk') return void res.status(400).json({ error: 'Only clerk accounts need approval' });
    u.status = action === 'approve' ? 'active' : 'rejected';
    u.decidedBy = req.user!.name;
    u.decidedAt = new Date().toISOString();
    if (u.status !== 'active') for (const [t, id] of Object.entries(store.sessions)) if (id === u.id) delete store.sessions[t];
    save();
    res.json(pub(u));
  });
}

/* ---- Documents (clerk / manager) ---- */
// One file per request, raw bytes in the body. The server stores the original and reads what it can.
let vendorNames: () => string[] = () => [];
export const setVendorNames = (fn: () => string[]) => (vendorNames = fn);

const MIME: Record<string, string> = { pdf: 'application/pdf', png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg' };

authRouter.post('/v1/documents', requireAuth, requireRole('clerk', 'manager'), express.raw({ type: () => true, limit: MAX_FILE }), async (req, res) => {
  const q = req.query as Record<string, string | undefined>;
  const name = (q.name ?? '').replace(/[\\/:*?"<>|]/g, '_').slice(0, 200);
  const ext = name.split('.').pop()?.toLowerCase() ?? '';
  const body = req.body as Buffer;
  if (!name || !MIME[ext]) return void res.status(400).json({ error: `${name || 'File'}: only PDF, PNG or JPG files are accepted` });
  if (!Buffer.isBuffer(body) || body.length === 0) return void res.status(400).json({ error: `${name}: file is empty` });
  if (body.length > MAX_FILE) return void res.status(413).json({ error: `${name}: larger than 20 MB` });
  const isPdf = body.subarray(0, 5).toString() === '%PDF-';
  if ((ext === 'pdf') !== isPdf && ext === 'pdf') return void res.status(400).json({ error: `${name}: not a valid PDF` });

  const hint = ['invoice', 'po', 'grn'].includes(q.hint ?? '') ? (q.hint as DocType) : undefined;
  let extraction: Extraction;
  if (ext === 'pdf') {
    try {
      const text = await pdfText(body);
      extraction = text.trim().length > 30 ? parseFields(text, vendorNames(), hint) : manualOnly('This PDF has no text layer (a scan). Enter the fields by hand.');
    } catch {
      extraction = manualOnly('The PDF could not be read. Enter the fields by hand.');
    }
  } else {
    extraction = manualOnly('Scanned image: OCR is not part of this prototype. Enter the fields by hand.');
  }

  const sha256 = createHash('sha256').update(body).digest('hex');
  const dup = store.uploads.find((u) => u.sha256 === sha256);
  const id = `DOC-${String(++store.docSeq).padStart(4, '0')}`;
  mkdirSync(UPLOAD_DIR, { recursive: true });
  writeFileSync(join(UPLOAD_DIR, id), body);
  store.uploads.push({ id, name, mime: MIME[ext], size: body.length, sha256, uploadedBy: req.user!.name, uploadedAt: new Date().toISOString() });
  save();
  res.status(201).json({ id, fileName: name, mime: MIME[ext], size: body.length, sha256, duplicateOf: dup?.id, extraction });
});

authRouter.get('/v1/documents/:id/file', requireAuth, (req, res) => {
  const rec = store.uploads.find((u) => u.id === req.params.id);
  if (!rec || !existsSync(join(UPLOAD_DIR, rec.id))) return void res.status(404).json({ error: 'File not found' });
  res.type(rec.mime).set('Content-Disposition', `inline; filename="${rec.name.replace(/"/g, '')}"`).send(readFileSync(join(UPLOAD_DIR, rec.id)));
});

// Sample test documents are not bundled in this prototype.
authRouter.get('/v1/samples', requireAuth, (_req, res) => res.json([]));
authRouter.get('/v1/samples/:file', requireAuth, (_req, res) => res.status(404).json({ error: 'No sample documents are bundled' }));
