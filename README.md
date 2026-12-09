# AP Invoice Exception Agent

An AI agent that resolves supplier-invoice exceptions (price variance, quantity mismatch, missing PO, missing GRN, duplicates) with a human approving every action. It started as a clickable prototype and is being built into a production system in phases (see the development plan).

- **The agent never pays.** It can only propose, hold or escalate. The strongest action is "Approved for payment release". The backend has no pay endpoint.
- **The agent is plain rule functions**, run on the server (`backend/app/engine`, a Python port kept identical to the original `frontend/src/agent/engine.ts` by parity tests).
- **The server decides.** Every action is a command to the FastAPI backend, which checks the role and the invoice's state, writes the audit trail and saves to the database. Open tabs pick up each other's changes; two people cannot both approve the same invoice. **Reset demo** re-seeds.

## Repository layout

```
frontend/        React app (Vite, TypeScript, Tailwind, Zustand) + its tests (tests/smoke.ts, tests/render.tsx)
backend/         FastAPI service (Python): REST API under /api/v1, rule engine, database, document reading
e2e/             Browser tests across the whole system (puppeteer-core + installed Chrome)
tools/           Helper scripts (py.mjs runs backend commands on any OS)
```

The root `package.json` is an npm workspace (frontend, e2e) and holds every command (Python ones through `tools/py.mjs`).

## Run

```bash
npm install                # all JavaScript workspaces
npm run backend:install    # backend/.venv + Python packages (needs Python 3.12+)

npm run dev                # FastAPI (http://localhost:8000, docs at /api/docs) + web app (http://localhost:5173)
```

Open http://localhost:5173. `npm run dev` brings the database schema up to date and seeds it on first start (SQLite at `backend/data/ap.db`). The web app reaches the backend through Vite's `/api/v1` proxy; if it isn't running, the app shows "Backend not reachable" with a Retry button.

Other commands: `npm run build && npm start` (production build on http://localhost:4173 + FastAPI), `npm run db:reset` (re-seed the database; open tabs reload), `npm run backend:dev` (FastAPI alone).

## FastAPI backend (`backend/`)

| Area | Endpoints |
| --- | --- |
| Reads | `/invoices`, `/invoices/{id}`, `/queue`, `/vendors`, `/purchase-orders`, `/goods-receipts`, `/threads`, `/documents`, `/audit-entries`, `/feed`, `/notifications`, `/settings`, `/catalog`, `/reports/*`, `/me`, `/my-requests` (requester: no prices) |
| Commands | approval, bulk approval, email, draft, escalation, hold, recommendation rejection, override, not-duplicate, follow-ups, replies, settings and templates; `Idempotency-Key` supported |
| Documents | upload (multipart), review, checks, confirmation, discard, original file, samples |
| Web app | `/workspace` (whole workspace for the app) and `/workspace/revision` (polled every 2.5 s) |
| Demo | `/demo/invoices` (Process new invoice), `/demo/reset` |

Every call except `/api/v1/health` sends `X-User-Role: clerk | manager | requester` until login exists; the server enforces what each role may do. Conventions: every route under `/api/v1`, plural resource names, standard status codes, one error format `{"error": {"code", "message", "details"?}}`, an `X-Request-ID` header on every response. Details: `backend/README.md` and http://localhost:8000/api/docs.

Role ("Viewing as"), agent speed and animations stay per tab, so one tab can be Priya while another is Sophie on the same data. There is no login yet, and only one machine is served by default (Vite listens on localhost).

Designed for 1440px wide; fine at 1280px.

## Demo script (also in the in-app "Demo guide" drawer)

| Flow | Do this | Result |
| --- | --- | --- |
| F1 Auto-resolve | Click **Process new invoice** | INV-2231 (Brightline, $3,240.00) is processed live, +1.5% is within tolerance, so it is auto-approved. The feed and KPIs update. |
| F2 Price variance | Open INV-2207 → edit the draft → **Approve & Send** → Communications → **Simulate reply** | Credit note CN-0912 is recorded and the invoice is Resolved. The full audit trail is kept and savings go up. |
| F3 Missing GRN | Open INV-2209 → **Approve & Send** → **Simulate reply** (Sophie confirms) | GRN-5530 is posted and the 3-way match turns green: Matched. |
| F4 Duplicate | Open INV-2210 → review the side-by-side comparison → **Confirm duplicate** | Rejected (duplicate). Duplicates prevented +1. |
| F5 Escalation | As Priya, INV-2215 shows "Requires manager approval" → switch to Daniel → Queue → **Approve (manager)** | Approved by manager. The audit actor is Daniel Weber (Manager). |

## Upload documents

The clerk (or manager) can upload **invoices, purchase orders and goods receipts** on the **Upload documents** page (`#/upload`): any document, any time, on its own or together.

1. **Upload:** drop PDF/PNG/JPG files, or add a sample document. The backend stores the file and reads it: the PDF text layer first, then pypdf, then OCR for scans and photos (PaddleOCR, when installed: see `backend/README.md`), otherwise the fields are typed in. Consistency checks (line items vs subtotal, tax, total, dates, currency) mark doubtful fields for review.
2. **Review** (`#/upload/DOC-xxxx`): the original on the left, the fields read on the right. Unsure or missing fields are marked; live checks explain what will happen. Nothing is created until the person confirms.
3. **Link by PO number:** a PO becomes a PO record and links any goods receipt that was waiting for it. A goods receipt is stored under its PO (a second delivery adds quantities); if the PO isn't in the system yet it **waits** and links when the PO arrives. An invoice becomes an invoice and the agent runs on it.
4. **Re-check:** when a PO or goods receipt arrives, open invoices on that PO are re-checked by the agent automatically (e.g. Missing GRN → Matched).

Every step is in the audit trail (document log and invoice log), with the uploader and the source (Supplier email, Warehouse, ...). The invoice detail page lists the uploaded originals.

**Sample documents** (`backend/app/seed/sample-docs/`, regenerate with `npm run samples`) cover ten scenarios: complete match (S1), invoice before goods receipt (S2), price variance (S3), short delivery (S4), goods receipt before the PO (S5), no PO number (S6), duplicate (S7), over the manager threshold (S8), new supplier (S9), scanned invoice typed in by hand (S10). The seed already contains DOC-0001 (GRN-8506 waiting for PO-8106) and DOC-0002 (an invoice waiting for review).

Settings (manager only) re-classify all open invoices live. Things to try: price tolerance 3% (resolves INV-2219), 1% (creates new exceptions), duplicate sensitivity High (flags INV-2223), auto-approve limit $1,000 (resolves INV-2212).

Use agent speed 2x/4x in the sidebar for faster demos.

## Structure in detail

```
frontend/
  src/agent/      engine.ts (threeWayMatch, detectDuplicate, classify, priority, role policy), format.ts
  src/data/       people and default email templates
  src/store/      Zustand store (actions → backend commands), api.ts (FastAPI client), sync.ts (load + revision polling),
                  documents.ts (upload review form and live checks), selectors, ops
  src/components/ shell (Sidebar, TopBar), overlays, dialogs, invoice paper, match table, audit trail, UI kit
  src/pages/      Dashboard, Inbox, Upload, DocumentReview, Queue, InvoiceDetail, Communications, Settings, Reports
  src/permissions.ts  which role may open which section
  tests/          smoke.ts (store-level flow tests incl. all upload scenarios), render.tsx (SSR render of every route),
                  export-*.ts (parity fixtures for the backend), support/ (TS seed, sample scenarios, original reader)
backend/
  app/main.py     application factory (CORS, request id, error handlers, /api/v1 router)
  app/core/       config (env vars, prefix AP_), errors (one error format), middleware (X-Request-ID)
  app/api/v1/     router.py + endpoints/ (one module per resource)
  app/schemas/    Pydantic request/response models
  app/engine/     rule engine, agent, selectors, workflow actions, document review (pure Python, parity-tested)
  app/documents/  document reading: PDF text, pypdf, OCR, field parsing, verification
  app/services/   business operations   app/models/, app/db/, migrations/  database (SQLAlchemy + Alembic)
  app/seed/       demo seed + sample-docs/ (26 files, 10 scenarios)
  tests/          pytest (incl. parity against the TypeScript fixtures)
e2e/              e2e.mjs (click-through of F1–F5 + upload), requirements.mjs (every requirement in the brief)
```

## Checks

```bash
npm run typecheck          # frontend (app + tests)
npm run smoke              # flows F1–F5, rule changes and the 10 upload scenarios against the real store
npm run test:extract       # the document reader extracts every sample correctly
npm run smoke:render       # renders every route for both roles
npm run build
npm run backend:test       # pytest
npm run parity:export      # regenerate the TypeScript fixtures the Python engine is checked against
npm run backend:lint       # ruff check + format check
npm run test:requirements  # every requirement in the brief, in a real browser (needs `npm run dev`)
BASE=http://localhost:5173/ npm run e2e   # needs `npm run dev` and Chrome; resets the database before and after
```
