# AP Invoice Exception Agent

An AI agent that resolves supplier-invoice exceptions (price variance, quantity mismatch, missing PO, missing GRN, duplicates) with a human approving every action. It started as a clickable prototype and is being built into a production system in phases (see the development plan).

- **The agent never pays.** It can only propose, hold or escalate. The strongest action is "Approved for payment release". No pay endpoint exists in any backend.
- **The agent is plain rule functions** (`frontend/src/agent/engine.ts` today; ported to Python in `backend/app/engine` next).
- **Data persists.** Refreshing keeps your changes and open tabs share the same data. **Reset demo** re-seeds.

## Repository layout

```
frontend/        React app (Vite, TypeScript, Tailwind, Zustand) + its tests (tests/smoke.ts, tests/render.tsx)
backend/         FastAPI service (Python). REST API under /api/v1. Being built phase by phase; replaces legacy-server
legacy-server/   Express demo server the frontend still uses today (port 4000). Temporary: removed when backend/ takes over
e2e/             Browser tests across the whole system (puppeteer-core + installed Chrome)
tools/           Helper scripts (py.mjs runs backend commands on any OS)
```

The root `package.json` is an npm workspace (frontend, legacy-server, e2e) and holds every command.

## Run

```bash
npm install                # all JavaScript workspaces
npm run backend:install    # backend/.venv + Python packages (needs Python 3.12+)

npm run dev                # legacy API (http://localhost:4000) + web app (http://localhost:5173)
npm run backend:dev        # FastAPI on http://localhost:8000 (docs: http://localhost:8000/api/docs)
```

Open http://localhost:5173. The web app reaches the legacy backend through Vite's `/api` proxy. If it isn't running, the app shows "Backend not reachable" with a Retry button.

Other commands: `npm run build && npm start` (production build on http://localhost:4173 + legacy API), `npm run db:reset` (re-seed; the legacy API must be running).

## FastAPI backend (`backend/`)

| Endpoint | What it does |
| --- | --- |
| `GET /api/v1/health` | Service status, version, environment |
| `GET /api/docs` | Interactive API documentation (OpenAPI at `/api/v1/openapi.json`) |

Conventions: every route under `/api/v1`, plural resource names, standard status codes, one error format `{"error": {"code", "message", "details"?}}`, an `X-Request-ID` header on every response, CORS limited to the web app's origins. See `backend/README.md`.

## Legacy backend (`legacy-server/`)

| Endpoint | What it does |
| --- | --- |
| `GET /api/state` | Full app state plus `version`; the web app loads this on start |
| `PUT /api/state` | Save the app state (the web app calls this after every change; last write wins) |
| `GET /api/version` | Current version; tabs poll this to pick up changes from other tabs |
| `POST /api/reset` | Re-seed the database from the seed data |
| `GET /api/health` | Status, version, invoice count |
| `GET /api/vendors`, `/api/pos`, `/api/grns`, `/api/threads`, `/api/settings`, `/api/catalog` | Read-only lists |
| `GET /api/invoices?status=&vendor=` | Invoice summaries |
| `GET /api/invoices/:id` | One invoice with its vendor, PO, GRN, threads and audit trail |
| `GET /api/audit?invoiceId=` | Audit entries |
| `POST /api/documents/upload` | Upload one file (raw body, `X-File-Name` header). Stores it in `legacy-server/data/uploads/`, reads it, returns what was read. Creates no record |
| `GET /api/files/:fileId` | An uploaded file (`F-….pdf`) or a sample (`sample:<name>`) |
| `GET /api/samples`, `GET /api/samples/:file` | Sample documents for testing, grouped by scenario |
| `GET /api/documents` | Uploaded documents and their status |

Role ("Viewing as"), agent speed and animations stay per tab, so one tab can be Priya while another is Sophie on the same data. There is no login, and only one machine is served by default (Vite listens on localhost).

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

1. **Upload:** drop PDF/PNG/JPG files, or add a sample document. The backend stores the file and reads it (`legacy-server/extract.ts`): text PDFs are read automatically; images and scans are not (no OCR in the prototype), so their fields are typed in.
2. **Review** (`#/upload/DOC-xxxx`): the original on the left, the fields read on the right. Unsure or missing fields are marked; live checks explain what will happen. Nothing is created until the person confirms.
3. **Link by PO number:** a PO becomes a PO record and links any goods receipt that was waiting for it. A goods receipt is stored under its PO (a second delivery adds quantities); if the PO isn't in the system yet it **waits** and links when the PO arrives. An invoice becomes an invoice and the agent runs on it.
4. **Re-check:** when a PO or goods receipt arrives, open invoices on that PO are re-checked by the agent automatically (e.g. Missing GRN → Matched).

Every step is in the audit trail (document log and invoice log), with the uploader and the source (Supplier email, Warehouse, ...). The invoice detail page lists the uploaded originals.

**Sample documents** (`legacy-server/seed/sample-docs/`, regenerate with `npm run samples`) cover ten scenarios: complete match (S1), invoice before goods receipt (S2), price variance (S3), short delivery (S4), goods receipt before the PO (S5), no PO number (S6), duplicate (S7), over the manager threshold (S8), new supplier (S9), scanned invoice typed in by hand (S10). The seed already contains DOC-0001 (GRN-8506 waiting for PO-8106) and DOC-0002 (an invoice waiting for review).

Settings (manager only) re-classify all open invoices live. Things to try: price tolerance 3% (resolves INV-2219), 1% (creates new exceptions), duplicate sensitivity High (flags INV-2223), auto-approve limit $1,000 (resolves INV-2212).

Use agent speed 2x/4x in the sidebar for faster demos.

## Structure in detail

```
frontend/
  src/agent/      engine.ts (threeWayMatch, detectDuplicate, classify, priority, role policy), format.ts
  src/data/       people and default email templates
  src/store/      Zustand store (all actions), documents.ts (upload review, checks, linking), sync.ts + api.ts, selectors, ops
  src/components/ shell (Sidebar, TopBar), overlays, dialogs, invoice paper, match table, audit trail, UI kit
  src/pages/      Dashboard, Inbox, Upload, DocumentReview, Queue, InvoiceDetail, Communications, Settings, Reports
  src/permissions.ts  which role may open which section
  tests/          smoke.ts (store-level flow tests incl. all upload scenarios), render.tsx (SSR render of every route)
backend/
  app/main.py     application factory (CORS, request id, error handlers, /api/v1 router)
  app/core/       config (env vars, prefix AP_), errors (one error format), middleware (X-Request-ID)
  app/api/v1/     router.py + endpoints/ (one module per resource)
  app/schemas/    Pydantic request/response models
  app/engine/     rule engine (next phase)   app/services/  business operations   app/models/, app/db/  database
  tests/          pytest
legacy-server/
  index.ts        Express: state, reset, upload/files/samples and read-only endpoints, JSON-file storage
  extract.ts      document reader for uploads
  seed/           mockData.ts, buildSeed.ts, sampleDocs.ts + sample-docs/ (26 files, 10 scenarios)
  scripts/        extract-check.ts, make-sample-docs.ts
  data/           db.json and uploads/ (created on first start; not committed)
e2e/              e2e.mjs (click-through of F1–F5 + upload), requirements.mjs (every requirement in the brief)
```

## Checks

```bash
npm run typecheck          # frontend + legacy server
npm run smoke              # flows F1–F5, rule changes and the 10 upload scenarios against the real store
npm run test:extract       # the document reader extracts every sample correctly
npm run smoke:render       # renders every route for both roles
npm run build
npm run backend:test       # pytest
npm run backend:lint       # ruff check + format check
npm run test:requirements  # every requirement in the brief, in a real browser (needs `npm run dev`)
BASE=http://localhost:5173/ npm run e2e   # needs `npm run dev` and Chrome; resets the database before and after
```
