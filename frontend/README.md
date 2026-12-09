# AP Invoice Exception: frontend (clickable prototype)

A clickable prototype showing how an AI agent resolves supplier-invoice exceptions (price variance, quantity mismatch, missing PO, missing GRN, duplicates) with a human approving every action.

- **Needs the backend.** All data comes from the FastAPI service in `../backend` (start it first, see its README). Mock/seed data lives in `src/mock/` (used by the test scripts; `npm run seed:export` writes it to the backend as JSON).
- **The agent is plain rule functions** in `src/agent/engine.ts`, running in the browser.
- **The agent never pays.** It can only propose, hold or escalate. The strongest action is "Approved for payment release".
- **Data persists.** Refreshing the page keeps your changes, and all open tabs share the same data (they sync every few seconds). **Reset demo** asks the backend to re-seed.

## Run

```bash
npm install
npm run dev        # http://localhost:5173
```

The web app reaches the backend through Vite's `/api` proxy (http://localhost:4000). If the backend isn't running, the app shows a "Backend not reachable" screen with a Retry button.

`npm run build && npm run preview` serves the production build on http://localhost:4173.

## Sign-in, roles and uploads

The app opens on a sign-in / sign-up screen.

| Role | Access | Sign-up |
| --- | --- | --- |
| AP Manager | Everything, plus Settings (edit) and **Access requests** (approve clerks) | Needs the manager code (`MANAGER_SIGNUP_CODE`, default `NW-MGR-2026`) |
| AP Clerk | Dashboard, Inbox, Queue, Communications, Reports; Settings is locked | Account stays *pending* until a manager approves it |
| Requester / Buyer | Communication only | Immediate |

Demo accounts: `daniel.weber@northwind-mfg.com` / `Manager@123`, `priya.sharma@northwind-mfg.com` / `Clerk@123`, `sophie.martin@northwind-mfg.com` / `Buyer@123`.

**Upload documents** (sidebar → `/upload`): drop PDF/PNG/JPG files (20 MB each). The backend stores the original and reads text PDFs; scans and images are typed in by hand. Open a document (`/upload/DOC-0001`) to review what was read, fix flagged fields, and confirm. A confirmed PO or goods receipt is linked by PO number (a GRN without its PO waits), and a confirmed invoice runs the agent; late POs/GRNs re-check waiting invoices. The "Sample documents" panel only shows with `VITE_DEMO_MODE=1` and no sample files are bundled. **Invoice assistant**: the X button (bottom right) answers invoice/PO status and buyer updates from the Invoice Inbox data.

All `/api` routes except `/api/health` now need a bearer token, so `scripts/e2e.mjs` and `scripts/smoke.ts` that call the API directly will need a token.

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
src/
  agent/      engine.ts (threeWayMatch, detectDuplicate, classify, priority, role policy), format.ts
  data/       people and default email templates
  mock/       mockData.ts (12 vendors, 50 invoice specs, new-invoice templates) + buildSeed.ts (builds the initial data)
  store/      Zustand store (all actions), sync.ts + api.ts (backend load/save/poll), selectors (KPIs, charts, reports), ops (runAgent, reclassifyAll, logAudit)
  components/ shell (Sidebar, TopBar), overlays, dialogs, invoice paper, match table, audit trail, UI kit
  pages/      Dashboard, Inbox, Queue, InvoiceDetail, Communications, Settings, Reports, Upload, DocumentReview, Approvals
scripts/      export-seed.ts (writes the backend seed JSON), smoke.ts (store-level flow tests), render.tsx (SSR render of every route), e2e.mjs + requirements.mjs (real-browser checks; need the backend, and predate the sign-in screen so they stop at the login page)
```

## Checks

```bash
npm run typecheck
npm run smoke          # flows F1–F5 + rule changes against the real store
npm run smoke:render   # renders every route for both roles
npm run test:requirements   # checks every requirement in the PDF brief, section by section, in a real browser (needs `npm run dev` and the backend)
BASE=http://localhost:5173/ npm run e2e   # needs `npm run dev`, the backend, and Chrome; resets the database before and after
```
