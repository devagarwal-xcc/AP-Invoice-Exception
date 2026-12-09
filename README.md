# AP Invoice Exception (clickable prototype)

A clickable prototype showing how an AI agent resolves supplier-invoice exceptions (price variance, quantity mismatch, missing PO, missing GRN, duplicates) with a human approving every action.

- **Mock data from a basic backend.** A small Node/Express server (`server/`) seeds the database from `server/seed/mockData.ts`, stores it in `server/data/db.json`, and serves it to the web app. No real ERP, email or LLM.
- **The agent is plain rule functions** in `src/agent/engine.ts`, running in the browser. The same rules build the seed on the server.
- **The agent never pays.** It can only propose, hold or escalate. The strongest action is "Approved for payment release". The backend has no pay endpoint.
- **Data persists.** Refreshing the page keeps your changes, and all open tabs share the same data (they sync every few seconds). **Reset demo** asks the backend to re-seed.

## Run

```bash
npm install
npm run dev        # starts the backend (http://localhost:4000) and the web app (http://localhost:5173)
```

Open http://localhost:5173. The web app reaches the backend through Vite's `/api` proxy. If the backend isn't running, the app shows a "Backend not reachable" screen with a Retry button.

Other commands: `npm run build && npm start` (backend + production build on http://localhost:4173), `npm run db:reset` (re-seed from the terminal; the backend must be running).

## Sign-in, roles and uploads

The app now opens on a sign-in / sign-up screen (`server/auth.ts`, accounts in `server/data/users.json`; "re-seed" never touches them).

| Role | Access | Sign-up |
| --- | --- | --- |
| AP Manager | Everything, plus Settings (edit) and **Access requests** (approve clerks) | Needs the manager code (`MANAGER_SIGNUP_CODE`, default `NW-MGR-2026`) |
| AP Clerk | Dashboard, Inbox, Queue, Communications, Reports; Settings is locked | Account stays *pending* until a manager approves it |
| Requester / Buyer | Communication only | Immediate |

Demo accounts: `daniel.weber@northwind-mfg.com` / `Manager@123`, `priya.sharma@northwind-mfg.com` / `Clerk@123`, `sophie.martin@northwind-mfg.com` / `Buyer@123`.

**Upload documents** (sidebar → `/upload`): drop PDF/PNG/JPG files (20 MB each). The server stores the original and reads text PDFs (`server/extract.ts`, via `unpdf`); scans and images have no OCR yet, so those are typed in by hand. Open a document (`/upload/DOC-0001`) to review what was read, fix flagged fields, and confirm. A confirmed PO or goods receipt is linked by PO number (a GRN without its PO waits), and a confirmed invoice runs the agent; late POs/GRNs re-check waiting invoices. The "Sample documents" panel only shows with `VITE_DEMO_MODE=1` and no sample files are bundled. **Invoice assistant**: the X button (bottom right) answers invoice/PO status and buyer updates from the Invoice Inbox data.

All `/api` routes except `/api/health` now need a bearer token, so `scripts/e2e.mjs` and `scripts/smoke.ts` that call the API directly will need a token.

## Backend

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

Settings (manager only) re-classify all open invoices live. Things to try: price tolerance 3% (resolves INV-2219), 1% (creates new exceptions), duplicate sensitivity High (flags INV-2223), auto-approve limit $1,000 (resolves INV-2212).

Use agent speed 2x/4x in the sidebar for faster demos.

## Structure

```
server/
  index.ts    Express backend: state, reset and read-only REST endpoints, JSON-file storage
  seed/       mockData.ts (12 vendors, 50 invoice specs, new-invoice templates) + buildSeed.ts (builds the initial database)
  data/       db.json (created on first start; not committed)
src/
  agent/      engine.ts (threeWayMatch, detectDuplicate, classify, priority, role policy), format.ts
  data/       people and default email templates
  store/      Zustand store (all actions), sync.ts + api.ts (backend load/save/poll), selectors (KPIs, charts, reports), ops (runAgent, reclassifyAll, logAudit)
  components/ shell (Sidebar, TopBar), overlays, dialogs, invoice paper, match table, audit trail, UI kit
  pages/      Dashboard, Inbox, Queue, InvoiceDetail, Communications, Settings, Reports
scripts/      smoke.ts (store-level flow tests), render.tsx (SSR render of every route), e2e.mjs (real-browser click-through)
```

## Checks

```bash
npm run typecheck
npm run smoke          # flows F1–F5 + rule changes against the real store
npm run smoke:render   # renders every route for both roles
npm run test:requirements   # checks every requirement in the PDF brief, section by section, in a real browser (needs `npm run dev`)
BASE=http://localhost:5173/ npm run e2e   # needs `npm run dev` running and Chrome installed; resets the database before and after
```
