# CLAUDE.md: AP Invoice Exception Agent (prototype)

Read this before working in this repo. It describes what the project is, how it is built, where everything lives, the rules the agent follows, the demo data and flows, how to run and test it, and the conventions to keep. Keep it up to date when you change something it describes.

## 1. What this is

A clickable, polished **web prototype** of an "AP Invoice Exception Agent" for a fictional company, **Northwind Manufacturing** (AP mailbox `ap@northwind-mfg.com`). An AI agent reads supplier invoices, runs a **3-way match** (invoice vs purchase order vs goods receipt), detects duplicates, diagnoses exceptions, drafts emails, and escalates. **A human approves every action (human in the loop).**

- Built from a detailed build prompt plus the PDF brief `AP Invoice Exception Agent - Prototype Brief (1).pdf` (repo root, git-ignored). `e2e/requirements.mjs` checks the brief's requirements one by one.
- **There is no real AI, ERP or email.** The "agent" is deterministic rule functions (`frontend/src/agent/engine.ts`). Data is seed data served by the FastAPI backend.
- **The agent never pays.** It can only propose, hold or escalate. The strongest action is "Approved for payment release". There is no Pay button, action or endpoint anywhere: keep it that way (tests check it).
- **Every action is audited** (actor, role, timestamp, action, reason, outcome).
- Branding: the sidebar shows the **Xccelera AI** logo (official SVGs in `public/brand/`, taken from xccelera.ai). The browser tab title and the top-bar project chip say "AP Invoice Exception(s)". The user's company is Xccelera AI.
- GitHub: https://github.com/devagarwal-xcc/AP-Invoice-Exception (branch `main`). Teammates (e.g. Anjali Thakur) also commit, so `git pull` before working and check `git log`.

## 2. Tech stack

- **Front end:** Vite 5, React 18, TypeScript (strict), Tailwind CSS 3, Recharts 3, lucide-react icons, Zustand 5 with the immer middleware. Custom hash router (`frontend/src/router.ts`, URLs like `#/invoice/INV-2207`).
- **Backend: FastAPI** (Python, `backend/`), REST under `/api/v1`, built phase by phase (see §17). The user chose FastAPI: do not build new backend features in Node. Database: SQLAlchemy 2 + Alembic; SQLite `backend/data/ap.db` locally (git-ignored), Postgres later via `AP_DATABASE_URL`. **The web app uses it by default** (since phase 7, 2026-12-09).
- The old Node/Express demo server (`legacy-server/`, whole-state JSON sync) was **removed on 2026-12-09** (phase 7 step 2; it is in git history at 409d96c). Its TS seed and reader live on in `frontend/tests/support/` as the reference the Python side is checked against.
- **Tests:** `tsx` scripts (store-level and SSR) in `frontend/tests/`, pytest in `backend/tests/`, `puppeteer-core` browser tests in `e2e/` driving the installed Chrome (`C:/Program Files/Google/Chrome/Application/chrome.exe`).
- The root `package.json` is an **npm workspace** (`frontend`, `e2e`; the backend is Python, run through `tools/py.mjs`); every command runs from the root. It overrides rollup with `@rollup/wasm-node`, needed on this Windows machine.
- Dev machine: Windows 11, Python 3.15 (backend targets 3.12+). Bash (Git Bash) and PowerShell are both available.

## 3. Run it

```bash
npm install                # JS workspaces
npm run backend:install    # backend/.venv + requirements-dev.txt (tools/py.mjs)
npm run dev                # FastAPI http://localhost:8000 (schema upgraded + seeded if empty; docs /api/docs) + web app http://localhost:5173
npm run backend:dev        # FastAPI alone
```

- Open **http://localhost:5173**. Vite proxies `/api/v1` to port 8000 (`API_PORT` to change; `frontend/vite.config.ts`, dev 5173 and preview 4173).
- If the backend is down, the app shows "Backend not reachable" with a Retry button.
- `npm run build && npm start`: production build on http://localhost:4173 plus FastAPI without reload (`backend:serve`).
- `npm run db:reset`: re-seed the FastAPI database (`app.db.seed --reset`; open tabs reload by polling). The in-app **Reset demo** button calls `POST /api/v1/demo/reset`.
- FastAPI calls need the temporary identity header `X-User-Role: clerk | manager | requester` (the docs page has an **Authorize** button for it). Only `/api/v1/health` is open.
- If `uvicorn --reload` stops picking up changes (it can stall on Windows: new routes return 404), stop it and start it again.
- **Stopping servers on Windows:** stopping a background task leaves child processes (vite, tsx, the uvicorn reload worker) holding ports 5173/8000. After stopping, check `Get-NetTCPConnection -LocalPort <port> -State Listen`, confirm the owner's command line is this project, and stop it. The uvicorn worker shows as `multiprocessing.spawn ... parent_pid=<dead pid>`.

## 4. Repository map

```
package.json          npm workspaces + all commands (dev, build, typecheck, smoke, e2e, backend:*)
tools/py.mjs          runs backend commands with backend/.venv on any OS (install | dev | test | lint | db:upgrade | db:seed)
backend/              FastAPI (Python)
  app/main.py         create_app(): CORS, RequestIdMiddleware, error handlers, /api/v1 router, docs at /api/docs
  app/core/           config.py (Settings, env prefix AP_), errors.py (one error format), middleware.py (X-Request-ID)
  app/api/deps.py     SessionDep, NowDep (clock, overridable), current_user (X-User-Role header, temporary until SSO),
                      require_roles / APStaff / Manager / Requester (server-side permissions, mirror permissions.ts)
  app/api/commands.py Idempotency-Key dependency, invoice_command() (run an action, answer with the updated invoice)
  app/api/v1/         router.py + endpoints/ (one module per resource): health, me, invoices, queue, vendors,
                      purchase_orders (+ /{no}/goods-receipt), goods_receipts, threads, requests (/my-requests),
                      documents, audit_entries, activity (/feed, /notifications), settings (/settings, /catalog), reports,
                      demo (/demo/invoices, /demo/reset), workspace (/workspace snapshot + /workspace/revision),
                      documents also serves /samples; write routes are POST
                      sub-resources (see §17 phase 5); documents: upload (multipart), review, checks, confirmation, discard
  app/schemas/        Pydantic responses: common.py (Page[T], errors), invoices.py (summary, detail, queue, requester
                      request), reports.py (dashboard, overview), commands.py (request bodies, extra=forbid; results)
  app/services/       invoices.py (list with filters/sort/pagination in SQL, detail, queue), workspace.py (other reads),
                      commands.py (run_command: lock → load state → action → save → answer, one transaction, idempotency;
                      read marks; demo reset; default rule-change labels), files.py (upload storage under AP_UPLOAD_DIR,
                      strict file ids, sample manifest)
  app/engine/         Python port of agent/engine.ts (pure, no I/O): models, numbers (JS rounding), format, defaults,
                      match, duplicate, templates, classify, policy; ts_json.py (JSON exactly as TS writes it: null for
                      `T | null` fields, others left out); state.py (AppState = the persisted workspace),
                      agent.py (port of store/ops.ts: run_agent, reclassify_all, is_locked, audit/feed/notify, KPIs),
                      selectors.py (port of selectors.ts: queue, needs attention, charts, acceptance, weekly reports),
                      actions.py (port of the store.ts mutators: approve, send, escalate, hold, reject, override, replies,
                      settings, templates, processing; every action checks role/state and raises ActionError 403/409/422).
                      documents.py (port of store/documents.ts: initial_form, check_form, confirm_document, discard,
                      recheck_invoices_for_po). Must stay in parity with the TS engine, ops and store
  app/documents/      reading uploads (phase 6): pdf_text.py (built-in reader = port of extract.ts, + pypdf fallback),
                      ocr.py (PaddleOCR in-process or via ocr_worker.py in AP_OCR_PYTHON; PDF page render; rows from
                      boxes), fields.py (type, labelled fields, line table, per-field confidence capped by OCR scores),
                      verify.py (amount/tax/date/currency consistency checks → low confidence), reader.py
                      (read_document: text layer → pypdf → OCR → manual entry; Extraction.method + checks)
  app/seed/           data.py (port of mockData.ts + seeded upload extractions) and build.py (port of buildSeed.ts);
                      sample_manifest.json (written by npm run parity:export), sample-docs/ (the 26 sample files: 25 PDFs
                      + 1 PNG scan, committed; served at /api/v1/samples; `npm run samples` regenerates)
  app/models/         SQLAlchemy tables (vendor, purchasing, invoice, communication, document, activity, settings,
                      idempotency: answered commands, kept when the state is saved; workspace: the revision row)
  app/db/             base.py (EpochMillis, Amount, JsonDoc), session.py, convert.py (row → model), state_io.py
                      (save_state = full rewrite, save_changes = only changed rows (commands), load_state, load_settings, load_catalog), seed.py (CLI)
  migrations/         Alembic (alembic.ini in backend/); versions/ = reviewed migrations (initial schema, idempotency keys, workspace revision)
  tests/              pytest: test_app.py, test_engine_parity.py, test_seed_parity.py, test_db.py, test_api_read.py,
                      test_actions_parity.py, test_api_commands.py, test_documents_parity.py, test_api_documents.py,
                      conftest.py (api: shared seeded DB; wapi: a fresh
                      copy per test with a settable clock; api.as_(role).get/post/patch/put/delete), parity_utils.py,
                      fixtures/engine_parity.json + seed_parity.json + actions_parity.json + documents_parity.json
                      (from npm run parity:export)
  requirements*.txt (requirements-ocr.txt: PaddleOCR, Python 3.12/3.13 only), pyproject.toml (pytest + ruff config), .env.example, README.md (REST conventions, database)
e2e/                  e2e.mjs (click-through, screenshots → e2e/screenshots), requirements.mjs (brief checks)
frontend/             React app: index.html, vite.config.ts, tailwind.config.js, postcss.config.js, tsconfig(.test).json, public/
  tests/              smoke.ts (store-level, local mode), render.tsx (SSR of every route), export-*.ts (parity fixtures),
                      extract-check.ts (npm run test:extract), make-sample-docs.ts (npm run samples)
  tests/support/      TS reference code the tests and the parity export need (moved from the old legacy server):
                      mockData.ts (seed: 12 vendors, VENDOR_META, 50 INVOICE_SPECS INV-2180..2229, NEW_INVOICE_TEMPLATES),
                      buildSeed.ts (buildInitialState(now), SAMPLE_DIR → backend/app/seed/sample-docs), sampleDocs.ts
                      (SAMPLE_SETS S1–S10, 26 file specs, sampleManifest()), extract.ts (the original TS reader)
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
  store/api.ts        `v1` (FastAPI client: X-User-Role from the store, ApiError, every command), syncFlags (mode, inflight/pending, localRev)
  store/sync.ts       connectBackend: FastAPI load + revision polling
  store/useFileUrl.ts document file → URL (blob URL fetched with the role header in remote mode)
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

**FastAPI ("remote" mode, the default since phase 7):**

1. **Load:** `App` calls `connectBackend()` (`store/sync.ts`), which sets `syncFlags.mode = 'remote'` and loads `GET /api/v1/workspace`: the whole persisted state (same keys as `PERSISTED_KEYS`, JSON written by `app/engine/ts_json.py` so `null` vs missing matches what TS expects) plus a `revision`. AP staff only: the requester gets 403 and uses `GET /my-requests`.
2. **Actions** (`store.ts`): each command action is wrapped by `both(local, remote)`. In remote mode it calls the matching `/api/v1` command (`store/api.ts` `v1`), then reloads the workspace and shows the backend's `notice` as the toast. Commands run one at a time in order (`remote()` queue). A refusal (403/409/422) shows "Not allowed for this role" / "Not possible any more" / the reason, then reloads. The server decides; the browser never saves state.
3. **Optimistic bits:** draft edits show at once and are sent after 700 ms of no typing (one PATCH; flushed before any command); settings values show at once (the re-classification comes back with the reload; reloads are coalesced while more settings changes are queued); read marks are local + fire-and-forget.
4. **Animations are cosmetic:** the server finishes a new invoice / a reply / a confirmed document at once; the ProcessingCard and reply steps replay the result (`animateCard`, `runReply`).
5. **Poll:** every 2.5 s `GET /workspace/revision` (bumped by every write, kept across resets); newer and the tab not busy (`syncFlags.pending`, animations) → reload. Two tabs: the second approval of the same invoice gets 409 instead of overwriting.
6. **Files:** links cannot send the role header, so `useFileUrl` fetches a document's file with the header and uses a blob URL (until login uses cookies).
7. **Local mode** (`syncFlags.mode = 'local'`, when nothing connected): all logic runs in the browser store (the original design: actions mutate state with immer and call `runAgent` / `logAudit` / `addFeed`; `hydrate()` loads a seed). The smoke, render and parity-export scripts use it; `reset` and `uploadDocument` need the backend there.
8. **Per tab (not persisted):** `role`, `speed`, `toasts`, `processing`, `replyProcessing`, `epoch`, `myRequests`. So one tab can be Priya while another is Sophie on the same data. A reset or first load hydrates with a new `epoch`, which cancels running timers and demo flows.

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

- **Flow:** Upload page → `POST /api/v1/documents` (the backend stores + reads the file and creates a `needs_review` DocRecord) → review screen (`DocumentReview`) pre-fills a `DocForm` with `initialForm` (vendor matched by normalised name, or `__new`; PO lines copied for a GRN with no lines) → live `checkForm` in the browser (errors block, warnings explain) → `confirmDocument` → `POST /documents/{id}/confirmation`, where the backend re-checks and runs `confirm_document` (`app/engine/documents.py`, the port of `confirmDocumentDraft`). In local mode (tests) the store's `confirmDocumentDraft` does it.
- **On confirm:**
  - **PO:** creates `pos[no]` (error if it exists); waiting GRN documents for it → linked; `recheckInvoicesForPO`.
  - **GRN:** stored in `grns[poNo]`. If one exists, quantities are **added** and `no` becomes `"GRN-a + GRN-b"` (use `grnNumbers()`). Status is linked if the PO exists, else **waiting** (the GRN is still stored under the PO number, so the PO links it automatically). Rechecks if the PO exists.
  - **Invoice:** creates `INV-{counters.invoice++}` and the agent decides at once on the server; the browser replays the ProcessingCard steps (`animateCard`) unless another animation is busy. (Local mode: created as Processing, then `runProcessing`.)
  - **New supplier:** creates a vendor (slug id, contact "Accounts Receivable team") and its vendorMeta.
- **recheckInvoicesForPO:** open, unapproved invoices on the PO (not human-held) get awaitingReply/humanLocked/manualReview cleared, open request threads closed, then `runAgent` re-runs, with audit "X linked" and a feed entry.
- **Invoice confidence:** `extractionConfidence = formConfidence()` (key fields; edited or typed fields count as 100), so the OCR < 70 rule only bites on low-confidence fields nobody checked.
- **Reader** (backend `app/documents/`, see backend/README.md; the TS original is `frontend/tests/support/extract.ts`): detects the type from a title line (INVOICE / PURCHASE ORDER / GOODS RECEIPT NOTE), then keywords. Reads labels: Invoice No, Invoice Date, PO Number, GRN No, Received Date, Supplier, Currency, Payment Terms, Tax Rate, Requester, Received By, Subtotal/Tax/Total. Table: the header with Description + Qty, rows split on 2+ spaces (GRN: last number = received). Images or undecodable PDFs return ok:false and are entered by hand.
- **Seeded uploads:** DOC-0001 = GRN-8506 for PO-8106, **waiting** (`grns['PO-8106']` exists, no PO); DOC-0002 = Pinecrest invoice PF-91007 (no PO number), **needs review**.
- **Sample scenarios** (`frontend/tests/support/sampleDocs.ts`, files in `backend/app/seed/sample-docs/`; PO-81xx / GRN-85xx reserved):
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

## 10. Seed data (`backend/app/seed/` = Python port of `frontend/tests/support/mockData.ts` + `buildSeed.ts`)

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
npm run typecheck                 # frontend (tsconfig.json + tsconfig.test.json, incl. tests/support)
npm run smoke                     # store-level: F1–F5, rule changes, requester reply, reset, all 10 upload scenarios + guards (prints "ALL CHECKS PASSED")
npm run test:extract              # the TS reference reader vs all 26 sample files
npm run samples                   # regenerate backend/app/seed/sample-docs (hand-written PDFs; PNG via Chrome), then npm run parity:export
npm run smoke:render              # SSR-renders 23 routes × clerk/manager = 46 renders (incl. /upload, /upload/DOC-…), fails on errors or a "Pay" button
npm run build
npm run backend:test              # pytest (473 + 1 skipped; 2 check the differential save against memory after every action/upload step; 7 workspace tests incl. the snapshot = TS seed and TS post-action
                                  # state key for key, null vs missing included; app, engine parity, seed/agent/selector parity, database,
                                  # 69 read API, 78 action parity (38 store steps vs actions_parity.json), 69 command API,
                                  # 114 documents parity (reader on 26 samples, 30 upload steps vs documents_parity.json),
                                  # 49 documents API (upload, fallbacks with a stand-in OCR, verification, file id safety);
                                  # the real-PaddleOCR test is skipped unless PaddleOCR is installed)
npm run parity:export             # regenerate the four parity fixtures from the TS engine, ops.ts, store.ts, documents.ts and seed
                                  # (run after changing engine.ts, ops.ts, store.ts actions, templates or seed; the
                                  # Python side must then be changed to match)
npm run backend:db:upgrade        # Alembic upgrade head on AP_DATABASE_URL (default backend/data/ap.db)
npm run backend:db:seed           # upgrade + seed if empty; `-- --reset` replaces all data with a fresh seed
npm run backend:lint              # ruff check + ruff format --check
npm run test:requirements         # puppeteer vs BASE (default http://localhost:5173, needs npm run dev): 94 PDF requirements;
                                  # talks to /api/v1 (reset, workspace) through the Vite proxy
npm run e2e                       # puppeteer vs BASE (default http://localhost:4173, so start a preview
                                  # or set BASE=http://localhost:5173/); real click-through of F1–F5, roles, upload, no Pay,
                                  # no console errors; clicks retry up to 4 s and results are awaited (commands take ~0.3 s)
```

- e2e and requirements **reset the backend DB before and after**.
- Last known state (2026-12-08, branch `restructure` from main + upload feature + new layout): typecheck OK, extract 26/26, smoke all passed, render 46/46, build OK, backend pytest 9/9, ruff clean, requirements 94/94, e2e passed (incl. upload walkthrough S2).
- Phase 2 (2026-12-08): backend pytest 63/63 (600 seed classifications × 12 settings variants, 16 edge cases, policy, formatting all identical to TS), mutation-checked (changing tolerance logic, a template or the rounding mode makes parity fail); ruff clean, typecheck OK, smoke all passed.
- Phase 3 (2026-12-08): backend pytest 83/83 (Python seed identical to the TS seed at two clocks; 4 rule changes + reclassifyAll identical; seed and a re-classified state survive the database round trip losslessly; migrations match the models), mutation-checked (feed size, re-classify text, KPI maths, a field not saved, a model column without a migration all fail); `npm run backend:db:seed` verified on a real SQLite file (seed, keep, --reset); ruff clean, typecheck OK, smoke all passed.
- Differential save (2026-12-09): commands write only changed rows; backend pytest 473 + 1 skipped (mutation-checked), ruff clean, requirements 94/94 and e2e passed.
- Phase 7 step 2 (2026-12-09): legacy-server removed. Backend pytest 471 + 1 skipped, ruff clean; typecheck, smoke all passed, render 46/46, test:extract 26/26, parity:export OK, build OK; requirements 94/94 and e2e passed twice against FastAPI (after making the remaining post-action e2e checks wait for the result).
- Phase 7 step 1 (2026-12-09): the web app runs on FastAPI. Requirements 94/94 and e2e passed against FastAPI + Vite (port 5174 run); demo Run flows F1–F5 all reach their end state with no console errors; two tabs: a stale second Approve & Send is refused (one email sent), another person's hold shows in the other tab in ~2 s; backend pytest 471 + 1 skipped; smoke all passed, render 46/46, typecheck and build OK, ruff clean. Found and fixed on the way: the snapshot dropped `null` (INV-2220 looked closed: `isClosed` tests `approval !== null`), sample names with upper case (all invoice samples) were refused by the file-id regex.
- Phase 6 (2026-12-09): backend pytest 463 passed + 1 skipped (real PaddleOCR); reader identical to extract.ts on all 26 samples; 30 upload steps (S1–S10 + guards) identical to the TS store; mutation-checked 16/16 (each verification check, low-confidence drop, OCR score cap, pypdf fallback and mode, size limit, file-id regex, requester guards, GRN quantity add, human-hold respect, upload idempotency signature); live server checked (upload, replay, file, 403/415/404, confirm PO-8106 links GRN-8506, 409 on re-confirm, reset deletes uploads); ruff clean.
- Phase 5 (2026-12-08): backend pytest 301/301; the real store driven through 38 steps (F1–F5 and every other action, all three roles) gives identical state and notices in Python and over HTTP; mutation-checked (credit-note maths, audit timestamps, follow-up wording, manager/override guards, idempotency lookup, keys lost on save, requester thread check, clerk on settings, hold state check, draft aliasing all fail); live server checked (403, 409, Idempotent-Replayed, reset); ruff clean, typecheck OK, smoke all passed.
- Phase 4 (2026-12-08): backend pytest 154/154 (22 read endpoints; queue order/actions, KPIs, needs attention, charts and reports identical to the TS selectors at the parity clock), mutation-checked (requester thread leak, queue order, FX in amount filter, requester let into the workspace all fail); live server checked against backend/data/ap.db; ruff clean.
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
- Keep rules deterministic and in `engine.ts`. Seed data changes go in both `backend/app/seed/` (data.py, build.py) and `frontend/tests/support/` (mockData.ts, buildSeed.ts); run `npm run parity:export` + `npm run backend:test` (they must agree), then `npm run db:reset`.
- New persisted state must be added to `AppData` **and** `PERSISTED_KEYS` (and `emptyData()`); otherwise it won't sync.
- Role checks go through `permissions.ts` / `primaryAction`. Don't scatter role ifs.
- Text in the UI: plain, short, consistent terms (Approve for payment release, Awaiting reply, Requires manager approval, ...). The requester view never shows prices.
- Windows/shell gotchas:
  - Heredocs or Python edits can turn `\n` inside JS strings into real newlines; prefer the Edit tool for code.
  - Puppeteer screenshots under virtual time may show empty Recharts; use real time.
- `.gitignore` excludes: node_modules, dist, Python caches and `.venv`, backend/data, *.db, *.tmp, *.log, .env* (except `.env.example`), root *.png, e2e/screenshots, coverage, .vscode, .idea, OS files, *.pdf (except `backend/app/seed/sample-docs/*.pdf`).
- **Branches:** work happens on `restructure` (created 2026-12-08 from the latest `origin/main`, which includes the teammates' permissions.ts, Xccelera logo and settings e2e fix). The upload feature (built earlier on `ui-fix`, which had no commits of its own) was carried over uncommitted and merged; `permissions.ts` now also has an `upload` section. Pushed to **origin/restructure** (its own upstream). **Never push to or change `main`** (explicit user instruction): work and push on separate branches only, always with an explicit target (`git push origin <branch>`). Commit or push only when asked.
- Backend code: REST conventions in `backend/README.md`; one router module per resource; logic in services/engine, never in routers; every route under `/api/v1`; keep `ruff` clean and add pytest for every endpoint.

## 17. Build phases (the user's instruction: small phases, verify every function, ask for APIs/keys when needed)

| Phase | Scope | Status |
| --- | --- | --- |
| 1 | Restructure into frontend/, backend/ (FastAPI skeleton), legacy-server/, e2e/; npm workspaces; docs | **Done 2026-12-08**, all checks green |
| 2 | Port the rule engine to Python (`backend/app/engine`) with a parity test against the TS engine on every seed invoice and settings variant | **Done 2026-12-08** (uncommitted until asked), 63/63 tests, exact parity |
| 3 | Database models (SQLAlchemy + Alembic; SQLite locally, Postgres later) + seed ported to Python | **Done 2026-12-08** (uncommitted until asked), 83/83 tests, seed parity + lossless DB round trip |
| 4 | Read endpoints (`/invoices`, `/invoices/{id}`, `/queue`, `/vendors`, `/purchase-orders`, `/goods-receipts`, `/threads`, `/my-requests`, `/documents`, `/audit-entries`, `/feed`, `/notifications`, `/settings`, `/catalog`, `/reports/*`, `/me`) with server-side role checks | **Done 2026-12-08** (uncommitted until asked), 154/154 tests |
| 5 | Command endpoints (approve, send draft, hold, escalate, reject, duplicate, override, replies, settings) with audit, locking, idempotency | **Done 2026-12-08** (uncommitted until asked), 301/301 tests |
| 6 | Documents: upload API, file storage, digital-PDF reader, **PaddleOCR** for scans/photos, field extraction, verification checks (arithmetic, supplier/PO/currency cross-checks, sanity, duplicates), per-field confidence, fallbacks (text layer → OCR → manual entry; cloud reader off unless the user allows it) | **Done 2026-12-09** (uncommitted until asked), 463 tests + 1 skipped. OCR code is in place but PaddleOCR is **not installed** (no wheels for Python 3.15): needs a Python 3.12/3.13 env + `AP_OCR_PYTHON` (user to decide) |
| 7 | Switch the frontend from the legacy whole-state sync to the FastAPI endpoints, page by page; then delete legacy-server | **Step 1 done 2026-12-09** (uncommitted until asked): the app loads `/workspace`, sends every action as a command, polls `/workspace/revision`; requester page on `/my-requests`. **Step 2 done 2026-12-09:** legacy-server deleted; TS seed/reader moved to `frontend/tests/support/`, sample files to `backend/app/seed/sample-docs/`; legacy client, whole-state sync and `--mode legacy` removed. **Later:** pages on paginated read endpoints instead of the snapshot |
| 8+ | Login (SSO), mail (Gmail API or SMTP/IMAP), ERP export import, LLM, timers: these need decisions or keys from the user (ask first) | |

Phase 5 decisions (2026-12-08): replies are processed at once on the server (the UI animation is cosmetic); every command loads the whole state in one locked transaction (since 2026-12-09 it writes only changed rows); the server adds guards the UI only implied (a clerk cannot "override: approve" an escalated/over-threshold invoice, the manager cannot escalate, follow-ups only after the interval); `/demo/*` routes exist only while `AP_DEMO_MODE` is on (default).

Phase 6 decisions (2026-12-09): uploads keep the legacy flow (upload → needs review → a person confirms; nothing is booked from a read alone); the type is sniffed from bytes; pypdf uses plain extraction (layout mode only if plain finds almost no text, because side-by-side columns break the label parser); verification lowers field confidence to 60 instead of blocking; OCR runs only on the server (in-process or a worker Python), never a cloud service.

Defaults taken while the user had not answered (2026-12-08): documents/OCR is its own phase before the frontend switch; no cloud fallback for document reading (on-premises only).

The HLD/LLD and the development plan are Claude Docs: https://claude.ai/artifact/7A9Sq3a6b99XpUQyg24cbh and https://claude.ai/artifact/TAYYXpkk3a4n4ryCrzXgxc. Decisions so far: FastAPI backend; ERP data may come by CSV export instead of an API; Gmail API preferred if the AP mailbox is on Google Workspace (SMTP + IMAP otherwise).

## 15. Known gaps and edge cases (documented, not yet fixed)

- Line matching needs exact description text (no item codes or fuzzy matching). One GRN per PO (no split deliveries). No multi-PO invoices. No standalone credit notes.
- A PO unit price of 0 gives a meaningless variance % (fails safe as an exception). Tax and freight are not checked. FX is fixed.
- Roles are a header chosen in the UI (no auth until SSO). Fixed with FastAPI: two users can no longer both approve or overwrite each other (the server refuses the second with 409).
- Every command loads the whole workspace and writes only the rows that changed (`save_changes` in `app/db/state_io.py`; a new supplier or catalog change rewrites everything). ~25–50 ms per command in-process at 50 invoices; loading will need targeted reads as data grows.
- Simulated replies are always cooperative; there is no auto-escalation after unanswered follow-ups. An exact vendorRef reuse is always flagged, regardless of date.
- Zero invoices renders cleanly everywhere (verified); the empty Inbox says "No invoices yet" without filters and "No invoices match these filters" with them.

## 16. Future direction (discussed with the user, not built)

- **Real agent:** a server-side background worker triggered by events: mailbox webhook, replies, timers. Pipeline: ingest/extract → ERP lookup of PO/GRN → same deterministic rules (move `engine.ts` server-side) → LLM for diagnosis and drafts via limited tools → server-enforced guardrails (auto-act / propose / escalate) → human approval → send via mail API → parse replies and re-match → scheduled follow-ups and SLA checks. No payment permission in the ERP account; job queue with retries; full audit.
- **Invoice ingestion options:** upload in the app; AP email inbox (Microsoft Graph / Gmail API / IMAP / inbound-email webhooks); shared folder or SFTP; supplier portal; e-invoicing / EDI (Peppol UBL, EDI 810, cXML); an API from other systems.
  - Extraction: Azure Document Intelligence, AWS Textract, Google Document AI, or a vision LLM (Claude) returning JSON, plus validation (totals add up, PO exists) and a human review screen for low-confidence fields.
  - PO/GRN from the ERP API, scheduled sync, or CSV import.
  - Suggested first build: an upload button + `POST /api/invoices/ingest` + extraction + review screen, then CSV PO/GRN import, then the email connector.
- **Production needs:** Postgres instead of SQLite, storage for original PDFs, real auth with server-side role checks, and optimistic locking.
