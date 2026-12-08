# CLAUDE.md: AP Invoice Exception Agent (prototype)

Read this before working in this repo. It describes what the project is, how it is built, where everything lives, the rules the agent follows, the demo data and flows, how to run and test it, and the conventions to keep. Keep it up to date when you change something it describes.

## 1. What this is

A clickable, polished **web prototype** of an "AP Invoice Exception Agent" for a fictional company, **Northwind Manufacturing** (AP mailbox `ap@northwind-mfg.com`). An AI agent reads supplier invoices, runs a **3-way match** (invoice vs purchase order vs goods receipt), detects duplicates, diagnoses exceptions, drafts emails, and escalates. **A human approves every action (human in the loop).**

- Built from a detailed build prompt plus the PDF brief `AP Invoice Exception Agent - Prototype Brief (1).pdf` (repo root, git-ignored). `e2e/requirements.mjs` checks the brief's requirements one by one.
- **There is no real AI, ERP or email.** The "agent" is deterministic rule functions (`frontend/src/agent/engine.ts`). Data is seed data served by a small Express backend.
- **The agent never pays.** It can only propose, hold or escalate. The strongest action is "Approved for payment release". There is no Pay button, action or endpoint anywhere: keep it that way (tests check it).
- **Every action is audited** (actor, role, timestamp, action, reason, outcome).
- Branding: the sidebar shows the **Xccelera AI** logo (official SVGs in `public/brand/`, taken from xccelera.ai). The browser tab title and the top-bar project chip say "AP Invoice Exception(s)". The user's company is Xccelera AI.
- GitHub: https://github.com/devagarwal-xcc/AP-Invoice-Exception (branch `main`). Teammates (e.g. Anjali Thakur) also commit, so `git pull` before working and check `git log`.

## 2. Tech stack

- **Front end:** Vite 5, React 18, TypeScript (strict), Tailwind CSS 3, Recharts 3, lucide-react icons, Zustand 5 with the immer middleware. Custom hash router (`frontend/src/router.ts`, URLs like `#/invoice/INV-2207`).
- **Backend (target): FastAPI** (Python, `backend/`), REST under `/api/v1`, being built phase by phase (see §17). The user chose FastAPI: do not build new backend features in Node.
- **Legacy backend (temporary):** Node + Express 5 (`legacy-server/index.ts`), run with `tsx`. Storage is a JSON file `legacy-server/data/db.json` (git-ignored, created on first start). The frontend still uses it; it is deleted once FastAPI takes over.
- **Tests:** `tsx` scripts (store-level and SSR) in `frontend/tests/`, pytest in `backend/tests/`, `puppeteer-core` browser tests in `e2e/` driving the installed Chrome (`C:/Program Files/Google/Chrome/Application/chrome.exe`).
- The root `package.json` is an **npm workspace** (`frontend`, `legacy-server`, `e2e`); every command runs from the root. It overrides rollup with `@rollup/wasm-node`, needed on this Windows machine.
- Dev machine: Windows 11, Python 3.15 (backend targets 3.12+). Bash (Git Bash) and PowerShell are both available.

## 3. Run it

```bash
npm install                # JS workspaces
npm run backend:install    # backend/.venv + requirements-dev.txt (tools/py.mjs)
npm run dev                # legacy API http://localhost:4000 + web app http://localhost:5173
npm run backend:dev        # FastAPI http://localhost:8000 (docs /api/docs)
```

- Open **http://localhost:5173**. Vite proxies `/api` to port 4000 (`frontend/vite.config.ts`, for dev 5173 and preview 4173).
- If the backend is down, the app shows "Backend not reachable" with a Retry button.
- `npm run build && npm start`: production build on http://localhost:4173 plus the legacy API.
- `npm run db:reset`: re-seed via `POST /api/reset` (legacy API must be running). The in-app **Reset demo** button does the same.
- **Stopping servers on Windows:** stopping a background task leaves child processes (vite, tsx, the uvicorn reload worker) holding ports 5173/4000/8000. After stopping, check `Get-NetTCPConnection -LocalPort <port> -State Listen`, confirm the owner's command line is this project, and stop it. The uvicorn worker shows as `multiprocessing.spawn ... parent_pid=<dead pid>`.

## 4. Repository map

```
package.json          npm workspaces + all commands (dev, build, typecheck, smoke, e2e, backend:*)
tools/py.mjs          runs backend commands with backend/.venv on any OS (install | dev | test | lint)
backend/              FastAPI (Python)
  app/main.py         create_app(): CORS, RequestIdMiddleware, error handlers, /api/v1 router, docs at /api/docs
  app/core/           config.py (Settings, env prefix AP_), errors.py (one error format), middleware.py (X-Request-ID)
  app/api/v1/         router.py + endpoints/ (one module per resource; health.py so far)
  app/schemas/        Pydantic models (common.py: HealthResponse, ErrorResponse)
  app/engine/         rule engine port (empty; next phase)   app/services/, app/models/, app/db/ (empty)
  tests/              pytest: conftest.py (TestClient), test_app.py
  requirements*.txt, pyproject.toml (pytest + ruff config), .env.example, README.md (REST conventions)
e2e/                  e2e.mjs (click-through, screenshots → e2e/screenshots), requirements.mjs (brief checks)
legacy-server/        temporary Express server; imports types/engine from ../frontend/src
  index.ts            Express API + JSON-file DB (atomic write via .tmp + rename); upload / files / samples endpoints
  index.ts            Express API + JSON-file DB (atomic write via .tmp + rename); upload / files / samples endpoints
  extract.ts          Document reader for uploads: PDF text (inflates FlateDecode) → labelled fields + line table; images → ok:false
  seed/mockData.ts    THE seed data: 12 vendors, VENDOR_META, 50 INVOICE_SPECS (INV-2180..2229), NEW_INVOICE_TEMPLATES
  seed/buildSeed.ts   buildInitialState(now): builds the full AppData (POs, GRNs, invoices run through the agent, scripted histories, threads, feed, history charts, seeded uploads DOC-0001/0002); exports SAMPLE_DIR
  seed/sampleDocs.ts  SAMPLE_SETS: 10 upload test scenarios (S1–S10), 26 file specs; sampleManifest() for /api/samples
  seed/sample-docs/   the generated sample PDFs + 1 PNG scan (committed; `npm run samples` regenerates)
  data/db.json        live database (git-ignored); data/uploads/ uploaded files (git-ignored, wiped on reset)
  scripts/            extract-check.ts (npm run test:extract), make-sample-docs.ts (npm run samples)
frontend/             React app: index.html, vite.config.ts, tailwind.config.js, postcss.config.js, tsconfig(.test).json, public/
  tests/              smoke.ts (store-level), render.tsx (SSR of every route); both build state with legacy-server's seed
frontend/src/
  main.tsx, App.tsx   App shell; connects to backend on mount; route switch; role/permission gating; seed "Processing" timers
  router.ts           useRoute() + navigate() (hash router)
  permissions.ts      SECTION_ACCESS: which role may open which section (single source of truth)
  types.ts            All domain types (Invoice, PO, GRN, Classification, Thread, AuditEntry, Settings, Catalog, ...)
  agent/engine.ts     Rule engine: threeWayMatch, detectDuplicate, classify, buildDraft/mergeFields, confidenceLevel,
                      priority/ageHours/slaLevel, discount/credit maths, isOpen/isClosed, primaryAction (role policy), statusLabel
  agent/format.ts     FX rates, money/number/date/percent formatting, HOUR/DAY constants
  data/people.ts      USERS (the 3 roles), PEOPLE (requesters), AP_MAILBOX, COMPANY
  data/templates.ts   DEFAULT_TEMPLATES (5 email templates), MERGE_FIELDS, defaultSettings()
  store/state.ts      AppData shape
  store/persist.ts    PERSISTED_KEYS (what goes to the backend), pickPersisted, emptyData
  store/store.ts      Zustand store: all user actions + mutators (biggest file)
  store/documents.ts  Upload logic: DocForm, initialForm, checkForm (live checks), confirmDocumentDraft (creates PO/GRN/invoice), recheckInvoicesForPO, matchVendor, newDocRecord
  store/ops.ts        runAgent, reclassifyAll, logAudit, addFeed, notify, pushToast, contextFor, isLocked, actor helpers
  store/selectors.ts  computeKpis, queueItems, needsAttention, exceptionsByType, resolvedPerDay, acceptance, weeklyReports, unreadThreads
  store/api.ts        fetch wrappers + syncFlags.applyingRemote
  store/sync.ts       backend load / debounced save / polling
  store/invoiceMath.ts netDays, buildLines, totals
  demo/autoRun.ts     "Run" for demo flows F2–F5 (narrated, cancellable)
  components/         Sidebar, TopBar, Overlays (Toaster, ProcessingCard, DemoGuide), Dialogs, InvoicePaper,
                      MatchTable, AuditTrail, ui.tsx (UI kit: Button, Badge, Card, Tooltip, EmptyState, Money, ...)
  pages/              Dashboard, Inbox, Upload (#/upload), DocumentReview (#/upload/:docId), Queue, InvoiceDetail, Communications, Settings, Reports, RequesterInbox
  index.css           CSS variables (design tokens) + component classes
frontend/public/brand/ xccelera-logo.svg (full wordmark), xccelera-mark.svg (X only)
```

Root `*.png` files are old screenshots (git-ignored). `frontend/dist/` is build output.

## 5. Architecture and data flow

1. **Seed:** on first start, the server calls `buildInitialState(Date.now())`, which turns `mockData.ts` into full state by running the real rule engine on each invoice, then writes `db.json`.
2. **Load:** `App` calls `connectBackend()` (`sync.ts`). `GET /api/state` returns the data, which goes to `hydrate(data, version, { newEpoch: true })`.
3. **All logic runs in the browser.** User actions in `store.ts` mutate state (immer) and call `runAgent` / `logAudit` / `addFeed` etc.
4. **Save:** a store subscriber detects changes to any `PERSISTED_KEYS` and runs a debounced (400 ms) `PUT /api/state`. The server bumps `version`.
5. **Poll:** every 2.5 s, each tab checks `GET /api/version`. If the version is newer and the tab is not busy (not saving, no pending save, no processing animation) and nothing changed locally during the fetch (`localRev` guard), it reloads the state. `syncFlags.applyingRemote` stops a hydrate from triggering a save.
6. **Last write wins.** There is no locking or conflict detection: fine for a demo, not for real multi-user use.
7. **Per tab (not persisted):** `role`, `speed`, `toasts`, `processing`, `replyProcessing`, `epoch`. So one tab can be Priya while another is Sophie on the same data.
8. `reset()` calls `POST /api/reset`, then hydrates with a new `epoch`. The epoch cancels running timers and demo flows.

### Backend endpoints (`legacy-server/index.ts`, port `PORT` or 4000, DB path `DB_FILE` or `legacy-server/data/db.json`)

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | ok, version, invoice count |
| `GET /api/state` | `{ version, updatedAt, seededAt, data }` |
| `PUT /api/state` | save full persisted state (validated, 400 on bad shape); returns new version |
| `GET /api/version` | `{ version, updatedAt }` for polling |
| `POST /api/reset` | re-seed (version keeps increasing) |
| `GET /api/vendors`, `/api/pos`, `/api/grns`, `/api/threads`, `/api/settings`, `/api/catalog` | read-only lists |
| `GET /api/invoices?status=&vendor=` | invoice summaries |
| `GET /api/invoices/:id` | invoice + vendor + PO + GRN + threads + audit (404 if missing) |
| `GET /api/audit?invoiceId=` | audit entries |
| `POST /api/documents/upload` | raw body + `X-File-Name` (URL-encoded) + Content-Type; PDF/PNG/JPG only (415 otherwise), 20 MB; stores `legacy-server/data/uploads/F-<id>.<ext>`, returns `UploadResult { fileId, fileName, mime, size, extraction }`. Creates **no** record |
| `GET /api/files/:fileId` | serves `F-….pdf|png|jpg` from uploads or `sample:<name>` from sample-docs (strict id regex, 404 otherwise) |
| `GET /api/samples`, `/api/samples/:file` | sample manifest (sets + files) / download one sample |
| `GET /api/documents` | uploaded documents |
| anything else under `/api` | 404 JSON. **There is no pay endpoint.** |

The JSON body limit is 10 MB. On start, a `db.json` without `documents` / `counters.doc` (older version) is re-seeded automatically. `POST /api/reset` also deletes `legacy-server/data/uploads/`.

## 6. Domain model (key fields; see `frontend/src/types.ts`)

- **Vendor:** id, name, currency (USD/EUR/GBP), contact, email, country, address, refPrefix (e.g. `AF-`).
- **PO:** no (`PO-77xx`), vendorId, requester, lines `{description, qty, unitPrice}`. **GRN** (keyed by PO no in `grns`): no (`GRN-5xxx`), poNo, receivedAt, postedBy, lines `{description, qtyReceived}`.
- **Invoice:** id (`INV-xxxx`), vendorRef (supplier's own number), currency, dates, terms (e.g. `2/10 Net 30`), poNo (null means no PO), requester, lines, taxRate/subtotal/tax/total, extractionConfidence (OCR %).
  - Workflow fields: `status` (Processing | Matched | Exception | On hold | Resolved | Rejected), `approval` (auto | clerk | manager | null), exceptionType, escalated, awaitingReply, manualReview, holdReason/heldBy, duplicateOf, notDuplicate, humanLocked, resolution, creditNote, draft (DraftEmail), `cls` (Classification), milestones (timeline timestamps).
- **Classification** (engine output): status, exceptionType, diagnosis, confidence + level, recommendedAction, actionKind (send_email | approve_release | confirm_duplicate | escalate), reasoningSteps (the "Why?"), requiresManager, isLowRisk, draftEmail, matchLines, duplicateOf, amountUSD.
- **Thread/Message:** emails with a supplier or requester. Thread status: Awaiting reply | Replied | Follow-up sent | Closed. Messages carry `draftedByAgent` and `approvedBy`.
- **AuditEntry:** invoiceId (or `RULES` for settings changes), actor, role (Agent | Clerk | Manager | Requester | Supplier), timestamp, action, reason, outcome (accepted | overridden | rejected).
- **Settings defaults** (`defaultSettings()`):
  - Price tolerance 2% **or** $50.
  - Quantity tolerance 0%.
  - Auto-approve under $500.
  - Manager threshold $5,000.
  - Duplicate sensitivity Medium.
  - Follow-up 48 h.
  - Autonomy `auto` (Auto-act on low-risk); the alternative is `suggest`.
  - 5 email templates (price, qty, grn, po, duplicate) with `{{merge_fields}}`.
- **DocRecord** (`documents`, persisted; ids `DOC-0001…` from `counters.doc`): type (invoice | po | grn), fileId/fileName/mime/size, source (Supplier email / Supplier portal / Paper scan; Procurement / ERP export; Warehouse / Requester confirmation), uploadedBy/At, **status** (needs_review → linked | waiting | discarded), `extraction` (ok, message, detectedType, confidence, fields, fieldConfidence, lines), and once confirmed: number, poNo, vendorId, recordRef (invoice id / PO no / GRN no), confirmedBy/At, note ("Waiting for PO-8106"). Audit entries for a document use `invoiceId = doc.id`.
- **FX (fixed):** EUR→USD 1.08, GBP→USD 1.27. All thresholds compare USD amounts.

## 7. Agent rules (`frontend/src/agent/engine.ts` + `frontend/src/store/ops.ts`)

**threeWayMatch:** invoice lines are paired with PO and GRN lines by **exact description string**.
- **Price:** a line is OK if |variance %| ≤ priceTolPct **or** the USD variance amount ≤ priceTolAmt (inclusive, EPS 1e-9).
- **Quantity:** compared against GRN received; a missing GRN line counts as 0 received. A line is also not OK if invoiced qty exceeds PO qty beyond tolerance.
- **Line status:** match | price | qty | price_qty | no_grn | no_po.

**detectDuplicate:** candidates are same vendor, received earlier, not Rejected, not Processing.
- Same vendorRef: duplicate at **any** sensitivity (confidence 95).
- Medium/High: same amount and invoice dates ≤ 3 days apart (78).
- High only: amount within 1% and ≤ 7 days apart (52, a fuzzy match, so recommend side-by-side review).
- Skipped if `notDuplicate` is set.

**classify** checks in this order: duplicate, then no PO (conf 72), then no GRN (88), then variances, then matched (93 if within tolerance, otherwise 97).
- If there are variances but the USD amount is under `autoApproveUnder`, the variance is accepted: Matched (86).
- Qty and price both wrong: Qty mismatch (66). Qty only: 89 for one line, 74 for several. Price: 92, or 80 if borderline (≤ 1.5× tolerance), or 76 for several lines.
- After the branch is chosen:
  - OCR < 70% caps confidence at 55.
  - Confidence level: High ≥ 85, Med 60–84, Low < 60.
  - `requiresManager` = not a duplicate and USD amount **>** managerThreshold, which gives actionKind escalate.
  - Low confidence also escalates.
  - `isLowRisk` = High confidence and USD amount **<** threshold and not a duplicate. (Exactly at the threshold: no manager needed, but not low-risk.)
- Drafts come from settings templates via `buildDraft` / `mergeFields`.

**runAgent(s, inv, ts)** applies the decision and writes audit, feed and notifications:
- **Duplicate:** On hold (heldBy Agent, holdReason "Likely duplicate of …").
- **Exception:** status Exception with a draft; escalated if requiresManager.
- **Matched:** if autonomy is `auto` and isLowRisk, auto-approve (`approval='auto'`). Otherwise the invoice waits for one-click approval, escalated if over the threshold.

**Locking (`isLocked`):** no re-classification for Processing/Resolved/Rejected invoices, anything a human acted on (`humanLocked`, or approval by clerk/manager), or auto-approvals older than 24 h (treated as released by finance).

**reclassifyAll:** runs after every settings change, re-running the agent on unlocked invoices. It returns counts, writes a `RULES` audit entry, and shows a toast.

**primaryAction(inv, role):** decides the main button. Processing or Closed are disabled. Awaiting reply is disabled. Manual review is allowed. On hold by a human is disabled. Duplicates get "Approve" (confirm duplicate). For escalated or over-threshold invoices, a clerk sees disabled "Requires manager approval" and a manager gets "Approve". Otherwise the button is "Approve" for the actionKind.

**Other engine helpers:**
- `priority = amountUSD × ageHours`, which sorts the queue.
- SLA: amber over 48 h, red over 120 h.
- `discountCapturedUSD`: terms like `2/10` apply if approved within the window.
- `statusLabel`: user-facing status text ("Auto-approved", "Likely duplicate", "Held by Priya", ...).

## 7b. Upload documents (any document, any time, linked by PO number)

- **Flow:** Upload page → backend stores + reads the file → `addUploadedDocument` creates a `needs_review` DocRecord → review screen (`DocumentReview`) pre-fills a `DocForm` with `initialForm` (vendor matched by normalised name, or `__new`; PO lines copied for a GRN with no lines) → live `checkForm` (errors block, warnings explain) → `confirmDocument` → `confirmDocumentDraft`.
- **On confirm:**
  - **PO:** creates `pos[no]` (error if it exists); waiting GRN documents for it → linked; `recheckInvoicesForPO`.
  - **GRN:** stored in `grns[poNo]`. If one exists, quantities are **added** and `no` becomes `"GRN-a + GRN-b"` (use `grnNumbers()`). Status is linked if the PO exists, else **waiting** (the GRN is still stored under the PO number, so the PO links it automatically). Rechecks if the PO exists.
  - **Invoice:** creates `INV-{counters.invoice++}` as Processing; the store runs `runProcessing` (the same animation as F1), or runs the agent directly if another animation is busy.
  - **New supplier:** creates a vendor (slug id, contact "Accounts Receivable team") and its vendorMeta.
- **recheckInvoicesForPO:** open, unapproved invoices on the PO (not human-held) get awaitingReply/humanLocked/manualReview cleared, open request threads closed, then `runAgent` re-runs, with audit "X linked" and a feed entry.
- **Invoice confidence:** `extractionConfidence = formConfidence()` (key fields; edited or typed fields count as 100), so the OCR < 70 rule only bites on low-confidence fields nobody checked.
- **Reader (`legacy-server/extract.ts`):** detects the type from a title line (INVOICE / PURCHASE ORDER / GOODS RECEIPT NOTE), then keywords. Reads labels: Invoice No, Invoice Date, PO Number, GRN No, Received Date, Supplier, Currency, Payment Terms, Tax Rate, Requester, Received By, Subtotal/Tax/Total. Table: the header with Description + Qty, rows split on 2+ spaces (GRN: last number = received). Images or undecodable PDFs return ok:false and are entered by hand.
- **Seeded uploads:** DOC-0001 = GRN-8506 for PO-8106, **waiting** (`grns['PO-8106']` exists, no PO); DOC-0002 = Pinecrest invoice PF-91007 (no PO number), **needs review**.
- **Sample scenarios** (`legacy-server/seed/sampleDocs.ts`; PO-81xx / GRN-85xx reserved):
  - S1 Summit: complete set, auto-approved.
  - S2 Helios: invoice first (Missing GRN), then GRN-8502 → Matched.
  - S3 Meridian: €90.10 vs €85.00, price variance.
  - S4 Atlas: 50 billed / 44 received, qty mismatch.
  - S5 Nordic: PO-8106 links the waiting DOC-0001.
  - S6 Pinecrest: no PO, Missing PO.
  - S7 Brightline: BP-45694 copy of INV-2226, duplicate.
  - S8 Orion: €12,672, escalated.
  - S9 Granite Tool Co.: new supplier.
  - S10 Kestrel: PNG scan, manual entry → Matched.
- **UI:** sidebar "Upload documents" (badge = needs_review count; clerk and manager; locked for the requester). Invoice detail → Documents → "Uploaded files".

## 8. Roles and permissions

| Role (`Viewing as`) | Person | Can |
|---|---|---|
| `clerk` | **Priya Sharma**, AP Clerk | Work the queue: approve in-policy items, edit/send drafts, escalate, hold, reject, override, simulate replies. Cannot approve escalated or over-threshold invoices, and **cannot open Settings**. |
| `manager` | **Daniel Weber**, AP Manager | Everything the clerk can do, plus high-value approvals and Settings (tolerances, thresholds, duplicate sensitivity, autonomy, templates). |
| `requester` | **Sophie Martin**, Operations | View only. Sees only `RequesterInbox`, her delivery-confirmation requests (no prices). Can reply / "Confirm delivery". Cannot approve. Search and bell are hidden. |

- `frontend/src/permissions.ts` `SECTION_ACCESS` decides which sections each role sees:
  - Clerk: everything but Settings. The Settings nav item is shown locked; a direct `#/settings` URL falls back to the Dashboard.
  - Requester: always gets RequesterInbox; the sidebar shows only "My requests".
- **No real login.** The role is a dropdown in the sidebar and permissions are enforced only in the UI.
- Other requesters on POs (no login): Marcus Lee (Facilities), Elena Rossi (Procurement), James Carter (Engineering).

## 9. Screens (S1–S7 + requester)

- **S1 Dashboard** (`#/`):
  - Greeting and an agent status line ("Proposes · holds · escalates · never pays").
  - KPI cards: Invoices today, Auto-matched %, Open exceptions, Avg days to resolve, Discounts captured, Duplicates prevented, each vs yesterday.
  - Needs your attention; Exceptions by type (donut); Exceptions resolved per day (area chart); Agent activity feed; How the agent works; Guardrails.
- **S2 Invoice Inbox** (`#/inbox`): filterable, paginated table (vendor, status, amount range, received date range), status badges, search.
- **S3 Exception Queue** (`#/queue`, `?type=`): tabs by exception type; sorted by priority; SLA age; confidence badge; "Why?" toggle showing reasoning; Approve / Reject; bulk approve; empty state "Queue is clear".
- **S4 Invoice Detail** (`#/invoice/:id`, `?edit=1` opens the draft editor): 3-column grid (`minmax(0,0.92fr) / 1.2fr / 0.95fr`):
  - Left, Documents: the supplier PDF rendering (`InvoicePaper`) with extracted-field hover.
  - Middle, Reconciliation: `MatchTable` with one row per line and Item/PO/GRN/Invoice/Variance columns, the duplicate check, and the timeline (milestones).
  - Right, Agent workspace: diagnosis, confidence, reasoning, draft email editor, then "Approve & Send" (always present, with a caption saying what it does or why it is disabled), Escalate | Put on Hold, and Override across both columns.
  - Audit trail below. A missing id shows "Invoice X not found".
- **S5 Communications** (`#/communications/:threadId`): threads with suppliers/requesters, `EmailCard`, Send follow-up, **Simulate reply** (runs the reply-processing animation, `REPLY_STEPS`).
- **S6 Settings** (`#/settings`, manager only): tolerances, approval thresholds, duplicate sensitivity, follow-up interval, autonomy (Suggest only / Auto-act on low-risk), editable email templates with merge fields, and a rule change log. Changes re-classify open invoices live.
- **S7 Reports** (`#/reports`): exception sources, savings (discounts + credits by week), resolution time trend, agent acceptance rate (human in the loop), top vendors.
- **RequesterInbox** (Sophie): request list (Action needed / Answered), order details (items and quantities, prices hidden), thread, reply box with Confirm delivery, empty state.
- **Shell:**
  - Sidebar: logo, Process new invoice, nav with badges, organisation, Viewing as, agent speed 1x/2x/4x, Demo guide, Reset demo, sync indicator "Saved to backend · vN".
  - TopBar: project chip "AP Invoice Exceptions · Finance / Accounts Payable", search (Enter opens an invoice), notifications bell, role chip, avatar.
  - Overlays: Toaster, ProcessingCard (agent steps Reading invoice → Matching PO → Checking GRN → Diagnosing, ~600 ms each at 1x), DemoGuide drawer.

## 10. Seed data (`legacy-server/seed/`)

- **12 vendors:** acme (Acme Fasteners GmbH, EUR), vertex (Vertex Logistics, USD), nordic (Nordic Office Supplies AB, USD), helios (Helios Industrial Supply, USD), brightline (Brightline Packaging, USD), meridian (Meridian Chemicals BV, EUR), atlas (Atlas Electrical Ltd, GBP), summit (Summit Safety Gear, USD), blueharbor (Blue Harbor Freight, USD), kestrel (Kestrel IT Services, GBP), orion (Orion Metals SA, EUR), pinecrest (Pinecrest Facilities, USD). `VENDOR_META` holds tax, terms and the default requester.
- **50 invoices INV-2180…INV-2229**, defined as `INVOICE_SPECS`. Each spec is `{ n, v, h (hours ago received), lines: LineSpec[] }`. A LineSpec is `[description, qty, invoiceUnitPrice, poUnitPrice?, grnQty?]`. Spec flags: `noPO`, `noGRN`, `req`, `ocr`, `ref`, `samePOas`, `invDateAs`, `invDays`, `processing`.
- **Key invoices:**
  - INV-2207 (Acme, M8 hex bolts €4.20 vs €4.00, +5%): **F2**.
  - INV-2209 (Nordic, $1,860, no GRN, requester Sophie): **F3**.
  - INV-2210 (Vertex, duplicate of INV-2198, $4,575, same date): **F4**.
  - INV-2215 (Helios, $12,000, +3.2%, over the threshold): **F5**.
  - INV-2191: exact duplicate of 2183 (same ref BHF-10233), already confirmed.
  - INV-2201: OCR 61%, low confidence.
  - INV-2204 / 2217: no PO.
  - INV-2202 / 2216: Sophie's requests. 2202 is answered (GRN-5480 posted, auto-approved); 2216 is awaiting her reply.
  - INV-2228 / 2229: start as Processing and finish 16 s / 32 s after load (÷ speed).
  - Scripted histories in `buildSeed.ts` for 2186 (credit note), 2188 (manager override), 2189 (follow-up sent), 2191, 2194 (awaiting ~6.6 days), 2200 (rejected and held), 2217 (partial reply, unread).
- **Counters at seed:** invoice 2231 (so the next new invoice is **INV-2231**), po 7791, grn 5530 (F3 posts **GRN-5530**), cn 913 (CN-0912 is reserved for INV-2207 in F2).
- **NEW_INVOICE_TEMPLATES** (used in turn by "Process new invoice", cycling):
  1. Brightline $3,240, +1.5%, auto-approved (**F1**).
  2. Meridian, +4.5% price exception.
  3. Summit, matched.
  4. Blue Harbor, matched.
  5. Atlas, matched.
- `history` holds the base numbers for charts (resolved per day ×14, weekly resolution days ×8, weekly savings ×8, vendor exception base, resolvedBase). `yesterday` holds the KPI snapshot for the "vs yesterday" deltas.

## 11. Demo flows (Demo guide drawer, `Overlays.tsx` + `demo/autoRun.ts`)

| Flow | What happens | "Done" when |
|---|---|---|
| **F1 Auto-resolve** | Process new invoice creates INV-2231 (Brightline), ProcessingCard steps run, +1.5% is within tolerance, auto-approved; feed and KPIs update | any invoice id > 2229 exists |
| **F2 Price variance** | INV-2207: edit draft ("Edited by Priya") → Approve & Send → Awaiting reply → Communications → Simulate reply → credit note CN-0912 → Resolved | INV-2207 Resolved |
| **F3 Missing GRN** | INV-2209: Approve & Send (request to Sophie) → Simulate reply, or switch to Sophie and Confirm delivery → GRN-5530 posted → Matched | INV-2209 Matched |
| **F4 Duplicate** | INV-2210 on hold → side-by-side comparison → Confirm duplicate → Rejected; Duplicates prevented +1 | INV-2210 Rejected |
| **F5 Escalation** | INV-2215: Priya sees "Requires manager approval" → switch to Daniel → pinned in Queue → Approve; audit actor Daniel Weber (Manager) | INV-2215 approval = manager |

- F1 has **Run**. F2–F5 have **Run** (autoRun with narrated toasts) and "Go to (do it yourself)".
- F3's Run switches to Sophie, replies, and switches back to Priya. F5 ends as Daniel.
- `flowBlocker` refuses to run a flow whose invoice was already worked on (use Reset demo).
- Changing the epoch (reset) cancels a running flow.

Settings experiments: price tolerance 3% resolves INV-2219; 1% creates new exceptions; duplicate sensitivity High flags INV-2223; auto-approve limit $1,000 resolves INV-2212.

## 12. Tests and checks (run all before pushing)

```bash
npm run typecheck                 # frontend (tsconfig.json + tsconfig.test.json) + legacy-server (its tsconfig.json)
npm run smoke                     # store-level: F1–F5, rule changes, requester reply, reset, all 10 upload scenarios + guards (prints "ALL CHECKS PASSED")
npm run test:extract              # legacy reader vs all 26 sample files
npm run samples                   # regenerate legacy-server/seed/sample-docs (hand-written PDFs; PNG via Chrome)
npm run smoke:render              # SSR-renders 23 routes × clerk/manager = 46 renders (incl. /upload, /upload/DOC-…), fails on errors or a "Pay" button
npm run build
npm run backend:test              # pytest (9 tests: health, versioned routes, error format, request id, CORS, docs, no pay route)
npm run backend:lint              # ruff check + ruff format --check
npm run test:requirements         # puppeteer vs http://localhost:5173 (needs npm run dev): 94 PDF requirements
npm run e2e                       # puppeteer vs BASE (default http://localhost:4173, so start a preview
                                  # or set BASE=http://localhost:5173/); real click-through of F1–F5, roles, no Pay, no console errors
```

- e2e and requirements **reset the backend DB before and after**.
- Last known state (2026-12-08, branch `restructure` from main + upload feature + new layout): typecheck OK, extract 26/26, smoke all passed, render 46/46, build OK, backend pytest 9/9, ruff clean, requirements 94/94, e2e passed (incl. upload walkthrough S2).
- The requirements sidebar check allows extra nav items (Upload documents) as long as the brief's items appear in order.
- The e2e helper `text()` returns `{ raw, includes() }`: use `.raw` for regex tests.
- Text checks are case-insensitive and whitespace-normalised, because CSS uppercases labels.
- Scratch test scripts that import project modules must live inside the repo (e.g. `frontend/tests/` or `e2e/`) so node resolves packages from the root `node_modules`. Delete them afterwards.

## 13. Design system

- Fonts (Google Fonts in `index.html`): **Raleway** (display/headings), **Inter** (body, 14px), **JetBrains Mono** (mono labels: 11px uppercase, letter-spacing 0.12em, class `mono-label`).
- Colours (CSS vars in `index.css`, mirrored as **hex** in `tailwind.config.js`, because Tailwind opacity modifiers like `primary/35` don't work with `var()`):
  - Backgrounds: canvas `#fafafb`, sidebar `#f5f5f7`, surface `#fff`, subtle `#f1f2f6`.
  - Borders: line `#e6e7ec`.
  - Text: ink `#0e0f14`, body `#3a3d4a`, muted `#6b6f80`, label `#8a8e9e`.
  - Primary `#2f5bea` (hover `#2449c9`, soft `#eef2ff`, soft-border `#c9d5fb`).
  - Status pairs: ok/warn/info/bad/neutral bg/fg.
- Soft gradient "glow" backgrounds (blue/lavender/peach). Card class `.card` (rounded-card, border, shadow-card).
- Designed for 1440px wide and fine at 1280px; `body` has min-width 1240px.
- Reuse the `ui.tsx` primitives (Button, Badge, StatusBadge, TypeBadge, ConfidenceBadge, Card, Tooltip, EmptyState, Money, MonoLabel, SlaAge, Segmented, Checkbox) rather than writing new ones.

## 14. Conventions and rules

- **Git commits: never mention Claude/AI and never add a `Co-Authored-By` line** (explicit user instruction; this overrides any default attribution). Commit as the repo-local identity (`devagarwal-xcc`). Commit or push only when asked.
- No Pay action anywhere. Every user or agent action must call `logAudit` with a reason.
- Keep rules deterministic and in `engine.ts`. Seed data changes go in `legacy-server/seed/mockData.ts` (and scripted histories in `buildSeed.ts`), then reset the DB.
- New persisted state must be added to `AppData` **and** `PERSISTED_KEYS` (and `emptyData()`); otherwise it won't sync.
- Role checks go through `permissions.ts` / `primaryAction`. Don't scatter role ifs.
- Text in the UI: plain, short, consistent terms (Approve for payment release, Awaiting reply, Requires manager approval, ...). The requester view never shows prices.
- Windows/shell gotchas:
  - Heredocs or Python edits can turn `\n` inside JS strings into real newlines; prefer the Edit tool for code.
  - Puppeteer screenshots under virtual time may show empty Recharts; use real time.
- `.gitignore` excludes: node_modules, dist, legacy-server/data, Python caches and `.venv`, backend/data, *.db, *.tmp, *.log, .env* (except `.env.example`), root *.png, e2e/screenshots, coverage, .vscode, .idea, OS files, *.pdf (except `legacy-server/seed/sample-docs/*.pdf`).
- **Branches:** work happens on `restructure` (created 2026-12-08 from the latest `origin/main`, which includes the teammates' permissions.ts, Xccelera logo and settings e2e fix). The upload feature (built earlier on `ui-fix`, which had no commits of its own) was carried over uncommitted and merged; `permissions.ts` now also has an `upload` section. Pushed to **origin/restructure** (its own upstream). **Never push to or change `main`** (explicit user instruction): work and push on separate branches only, always with an explicit target (`git push origin <branch>`). Commit or push only when asked.
- Backend code: REST conventions in `backend/README.md`; one router module per resource; logic in services/engine, never in routers; every route under `/api/v1`; keep `ruff` clean and add pytest for every endpoint.

## 17. Build phases (the user's instruction: small phases, verify every function, ask for APIs/keys when needed)

| Phase | Scope | Status |
| --- | --- | --- |
| 1 | Restructure into frontend/, backend/ (FastAPI skeleton), legacy-server/, e2e/; npm workspaces; docs | **Done 2026-12-08**, all checks green |
| 2 | Port the rule engine to Python (`backend/app/engine`) with a parity test against the TS engine on every seed invoice and settings variant | Next |
| 3 | Database models (SQLAlchemy + Alembic; SQLite locally, Postgres later) + seed ported to Python | |
| 4 | Read endpoints (`GET /api/v1/invoices`, `/invoices/{id}`, `/queue`, `/vendors`, `/purchase-orders`, `/goods-receipts`, `/threads`, `/settings`, `/audit-entries`, reports) | |
| 5 | Command endpoints (approve, send draft, hold, escalate, reject, duplicate, override, settings) with audit, locking, idempotency | |
| 6 | Switch the frontend from the legacy whole-state sync to the FastAPI endpoints, page by page; then delete legacy-server | |
| 7+ | Documents/extraction, login (SSO), mail, ERP export import, LLM, timers: these need decisions or keys from the user (ask first) | |

The HLD/LLD and the development plan are Claude Docs: https://claude.ai/artifact/7A9Sq3a6b99XpUQyg24cbh and https://claude.ai/artifact/TAYYXpkk3a4n4ryCrzXgxc. Decisions so far: FastAPI backend; ERP data may come by CSV export instead of an API; Gmail API preferred if the AP mailbox is on Google Workspace (SMTP + IMAP otherwise).

## 15. Known gaps and edge cases (documented, not yet fixed)

- Line matching needs exact description text (no item codes or fuzzy matching). One GRN per PO (no split deliveries). No multi-PO invoices. No standalone credit notes.
- A PO unit price of 0 gives a meaningless variance % (fails safe as an exception). Tax and freight are not checked. FX is fixed.
- Last write wins across tabs; two users acting within ~2.5 s can lose a change, or both approve. Roles are UI-only (no auth).
- Simulated replies are always cooperative; there is no auto-escalation after unanswered follow-ups. An exact vendorRef reuse is always flagged, regardless of date.
- The empty Inbox says "No invoices match these filters" even with no filters applied (wording fix pending, `frontend/src/pages/Inbox.tsx` ~line 301). Zero invoices otherwise renders cleanly everywhere (verified).

## 16. Future direction (discussed with the user, not built)

- **Real agent:** a server-side background worker triggered by events: mailbox webhook, replies, timers. Pipeline: ingest/extract → ERP lookup of PO/GRN → same deterministic rules (move `engine.ts` server-side) → LLM for diagnosis and drafts via limited tools → server-enforced guardrails (auto-act / propose / escalate) → human approval → send via mail API → parse replies and re-match → scheduled follow-ups and SLA checks. No payment permission in the ERP account; job queue with retries; full audit.
- **Invoice ingestion options:** upload in the app; AP email inbox (Microsoft Graph / Gmail API / IMAP / inbound-email webhooks); shared folder or SFTP; supplier portal; e-invoicing / EDI (Peppol UBL, EDI 810, cXML); an API from other systems.
  - Extraction: Azure Document Intelligence, AWS Textract, Google Document AI, or a vision LLM (Claude) returning JSON, plus validation (totals add up, PO exists) and a human review screen for low-confidence fields.
  - PO/GRN from the ERP API, scheduled sync, or CSV import.
  - Suggested first build: an upload button + `POST /api/invoices/ingest` + extraction + review screen, then CSV PO/GRN import, then the email connector.
- **Production needs:** a real database (e.g. Postgres) instead of `db.json`, storage for original PDFs, real auth with server-side role checks, and optimistic locking.
