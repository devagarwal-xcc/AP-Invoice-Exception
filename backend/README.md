# Backend (FastAPI)

The production backend for the AP Invoice Exception Agent. The web app runs on it (it replaced the old Express demo
server in phase 7).

## Run

From the repo root:

```bash
npm run backend:install   # creates backend/.venv and installs requirements-dev.txt
npm run backend:dev       # http://localhost:8000, interactive docs at http://localhost:8000/api/docs
npm run backend:test      # pytest
npm run backend:lint      # ruff check + ruff format --check
npm run backend:db:upgrade  # create / upgrade the database schema (Alembic migrations)
npm run backend:db:seed     # upgrade, then load the demo seed if the database is empty (-- --reset to re-seed)
```

Or directly, inside `backend/` with the venv active: `uvicorn app.main:app --reload --port 8000`, `pytest`, `ruff check .`.

Configuration comes from environment variables with the prefix `AP_` or from `backend/.env` (see `.env.example`).

## Layout

```
app/
  main.py              create_app(): middleware, error handlers, /api/v1 router
  core/config.py       Settings (AP_ENVIRONMENT, AP_API_V1_PREFIX, AP_CORS_ORIGINS, AP_DATABASE_URL)
  core/errors.py       one error format for every failure
  core/middleware.py   X-Request-ID on every response
  api/v1/router.py     includes one module per resource from api/v1/endpoints/
  schemas/             Pydantic request and response models
  engine/              rule engine: pure functions, no I/O (ported from frontend/src/agent/engine.ts)
    models.py          Pydantic domain models (camelCase JSON, same shape as frontend/src/types.ts)
    numbers.py         JavaScript number semantics: Math.round, toFixed, Intl rounding, String(n), x/0
    format.py          FX, money / unit / number / percent / date formatting
    defaults.py        default settings, the 5 email templates, merge fields, requesters
    match.py           three_way_match        duplicate.py  detect_duplicate
    templates.py       render_template, merge_fields, build_draft
    classify.py        classify (AgentContext), confidence_level
    policy.py          status_label, primary_action, is_open/is_closed, priority, SLA, discount and credit maths
    state.py           AppState: the whole workspace (threads, documents, audit, feed, notifications, counters, ...)
    agent.py           run_agent, reclassify_all, is_locked, log_audit / add_feed / notify, invoice maths, compute_kpis
    actions.py         the workflow actions (approve, send, hold, escalate, override, replies, settings, processing)
    documents.py       upload review: initial_form, check_form, confirm_document (PO / goods receipt / invoice), discard
  documents/           reading uploaded files (I/O allowed, no state)
    pdf_text.py        built-in PDF text reader (port of frontend/tests/support/extract.ts) + pypdf fallback
    ocr.py             OCR engines (PaddleOCR in-process or in a worker Python), page rendering, rows from boxes
    ocr_worker.py      standalone PaddleOCR script run by the worker engine
    fields.py          type detection, labelled fields, line table, per-field confidence
    verify.py          internal consistency checks (amounts, tax, dates, currency) that lower confidence
    reader.py          read_document: text layer → pypdf → OCR → manual entry
  seed/                demo data (data.py) and build_initial_state(now) (build.py), ported from frontend/tests/support (mockData.ts, buildSeed.ts)
  models/              SQLAlchemy tables, one module per group (vendor, purchasing, invoice, communication,
                       document, activity, settings)
  db/base.py           Base (constraint naming), EpochMillis (UTC datetime column read as epoch ms), Amount, JsonDoc
  db/session.py        make_engine (SQLite: foreign keys on), get_engine, get_session (FastAPI dependency)
  db/state_io.py       save_state / load_state: the whole workspace into and out of the tables
  db/seed.py           python -m app.db.seed [--reset]: upgrade schema, load the demo seed
  services/            business operations: load, check permission and lock, run engine, write audit
migrations/            Alembic (env.py reads AP_DATABASE_URL; versions/ holds the reviewed migrations)
tests/                 pytest (TestClient)
  fixtures/            TypeScript outputs for the parity tests (npm run parity:export)
```

## Identity and permissions (temporary)

Until login exists (phase 8), every call except `/api/v1/health` sends `X-User-Role: clerk | manager | requester`
(Priya Sharma, Daniel Weber, Sophie Martin). Missing or unknown: 401. The docs page has an **Authorize** button for it.
Permissions are checked on the server (`app/api/deps.py`, mirroring the frontend's `permissions.ts`): clerk and manager
read the AP workspace; the requester gets 403 there and sees only `/my-requests` and her own `/threads` (other threads
answer 404). Role-dependent output (the main action button, needs-attention counts) follows the caller's role.

## Read endpoints (phase 4)

| Endpoint | What |
|---|---|
| `GET /me` | caller, role, sections they may open |
| `GET /invoices` | `q`, `status` (repeatable), `vendorId`, `exceptionType`, `receivedFrom`/`receivedTo` (dates, inclusive), `minAmountUsd`/`maxAmountUsd`, `sort` (`id, vendor, amount, currency, received, po, status`, `-` for descending), `limit`/`offset` → `{items, total, limit, offset}` |
| `GET /invoices/{id}` | invoice + summary, supplier, PO, goods receipt, possible original (duplicates), threads, audit trail, the caller's main action, priority |
| `GET /queue` | open invoices by priority with rank, the caller's action, reasoning; `exceptionType`; counts per type |
| `GET /vendors`, `/vendors/{id}` | suppliers |
| `GET /purchase-orders`, `/{no}`, `/{no}/goods-receipt` | `vendorId`, paginated |
| `GET /goods-receipts` | `waiting=true`: receipts whose PO is not in the system yet |
| `GET /threads`, `/threads/{id}` | `invoiceId`, `status`; newest activity first |
| `GET /my-requests` | requester only: her requests, items and quantities, never prices |
| `GET /documents`, `/documents/{id}` | `status`, `type` (see Documents below for the rest) |
| `GET /audit-entries` | `subjectId` (invoice, DOC-…, RULES), `role`, paginated, newest first |
| `GET /feed`, `/notifications` | `limit`; `unread=true` |
| `GET /settings`, `/catalog` | agent rules and templates; supplier defaults and demo invoice templates |
| `GET /reports/dashboard`, `/reports/overview` | KPIs, needs attention, charts, activity; savings, resolution, acceptance, top suppliers |

Queue and report figures are tested equal to the frontend's `selectors.ts` (via `seed_parity.json`).

## Database

SQLite file `backend/data/ap.db` locally (git-ignored); Postgres in production via `AP_DATABASE_URL`
(e.g. `postgresql+psycopg://user:password@host:5432/ap`, which also needs the `psycopg` package).

- Tables: vendors, purchase_orders (+ lines), goods_receipts (+ lines, keyed by PO number, no foreign key so a receipt
  can wait for its PO), invoices (+ lines; the agent's classification, draft and milestones as JSON), email_threads
  (+ messages), documents, audit_entries (append-only), feed_items, notifications, agent_settings (one row),
  email_templates, counters, demo_invoice_templates, report_baselines.
- Timestamps are real UTC datetimes in the database; Python code sees epoch milliseconds, like the engine and the
  frontend. Money and quantities are `NUMERIC(18,6)`. Check constraints guard every status / enum column.
- Schema changes: edit `app/models`, then `cd backend && .venv/Scripts/python -m alembic revision --autogenerate -m "..."`,
  read and fix the generated file, and run the tests (`test_migrations_create_exactly_the_models_schema` fails if
  models and migrations differ).


## Engine and seed parity

The Python engine must make the same decisions and write the same text as the TypeScript engine, character for character.
`npm run parity:export` (from the repo root) runs `frontend/tests/export-parity.ts`, which builds the real seed and records the
TypeScript engine's output in `tests/fixtures/engine_parity.json`:

- the 50 seed invoices classified under 12 settings variants (tolerances, duplicate sensitivity, thresholds, autonomy, custom templates);
- 16 hand-made edge cases (borderline variance, exactly at the manager threshold, low OCR, fuzzy duplicates, fractional cents, ...);
- role policy and queue maths per seed invoice;
- number formatting, including halves and `-0`.

It then runs `frontend/tests/export-seed.ts`, which writes `tests/fixtures/seed_parity.json`: the full persisted seed state at
two clocks, and four rule changes followed by `reclassifyAll` (audit, feed and notifications included).

`tests/test_engine_parity.py` and `tests/test_seed_parity.py` compare the full output field by field (seed: everything except
the random `uid()` ids). Re-export the fixtures whenever the TypeScript engine, templates, `ops.ts` or seed change; until the
frontend moves to this backend, both sides must change together.

## Command endpoints (phase 5)

Workflow actions are `POST` sub-resources. Each checks the caller's role (403) and the invoice's state (409),
validates input (422, unknown fields rejected), writes the audit trail, and answers with `outcome`, a `notice`
(the text the UI shows) and the updated invoice. A refused action changes nothing. There is no payment action.

| Endpoint | Who | What |
|---|---|---|
| `POST /invoices/{id}/approval` `{note?}` | clerk, manager | Approve & Send: send the draft, approve for payment release, confirm duplicate, escalate, or approve as manager |
| `POST /invoices/bulk-approval` `{invoiceIds}` | clerk, manager | approve several; skipped items are reported |
| `POST /invoices/{id}/email` | clerk, manager | send the (edited) draft; also ends manual review |
| `PATCH /invoices/{id}/draft` · `POST /invoices/{id}/draft/reset` | clerk, manager | edit the draft (first edit audited) · restore the agent's version |
| `POST /invoices/{id}/escalation` `{note?}` | clerk | escalate to the AP Manager |
| `POST /invoices/{id}/hold` `{reason}` · `DELETE /invoices/{id}/hold` | clerk, manager | hold · release (agent re-evaluates) |
| `POST /invoices/{id}/recommendation-rejection` `{reason}` | clerk, manager | reject the recommendation → manual review |
| `POST /invoices/{id}/override` `{action: approve\|reject\|resolve, reason (10+)}` | clerk, manager | overrule the agent (approve over the threshold: manager only) |
| `POST /invoices/{id}/not-duplicate` `{reason (10+)}` | clerk, manager | release an agent duplicate hold |
| `POST /invoices/{id}/processing` | clerk, manager | finish an invoice still Processing |
| `POST /threads/{id}/follow-ups` · `/simulated-replies` · `/read` | clerk, manager | follow-up after the interval · simulated reply (processed at once) · mark read (204) |
| `POST /my-requests/{threadId}/reply` `{note}` | requester | answer her own request (no prices in the answer) |
| `POST /notifications/{id}/read` · `POST /notifications/read-all` | clerk, manager | read marks |
| `PATCH /settings` `{priceTolPct?, ..., label?}` · `PUT /settings/templates/{key}` | manager | change rules / templates; open invoices re-classified at once, audited under `RULES` |
| `POST /demo/invoices` · `POST /demo/reset` | staff · anyone | demo only (`AP_DEMO_MODE`, default on) |

- `Idempotency-Key` header (optional): a retry with the same key returns the first answer with
  `Idempotent-Replayed: true`; the same key for a different request is a 422. Keys survive saves; reset clears them.
- One command at a time: each loads the state, applies `app/engine/actions.py` and saves in one transaction, so a
  second approval of the same invoice gets 409.

## The web app on this API (phase 7)

| Endpoint | Who | What |
|---|---|---|
| `GET /workspace` | clerk, manager | the whole workspace in the web app's shape (`store/persist.ts` keys) and its `revision` |
| `GET /workspace/revision` | anyone | a number that goes up on every write (commands, read marks, uploads, reset, `db:seed`); never goes back |

The app loads `/workspace`, sends each action as the command above, reloads after it, and polls the revision every
2.5 s to pick up other people's changes. The snapshot is written by `app/engine/ts_json.py`, which reproduces
`JSON.stringify` of the TypeScript state: fields typed `T | null` in `frontend/src/types.ts` are `null` when empty, other
empty fields are left out (the frontend tests both, e.g. `approval !== null`). `tests/test_api_workspace.py` checks the
snapshot against the TypeScript seed and the state after the 38-step action scenario, key for key. The requester never
gets the snapshot (prices): her page uses `/my-requests`.

## Documents (phase 6)

Upload any PO, goods receipt or invoice (PDF, PNG, JPG, up to `AP_MAX_UPLOAD_MB`, default 20). The file is stored under
`AP_UPLOAD_DIR` (default `backend/data/uploads`, deleted by the demo reset) as `F-<20 hex>.<ext>`; the type is decided by
the file's bytes, not its name. Uploading creates a document that **needs review**: nothing enters the books until a
person confirms the form.

| Endpoint | Who | What |
|---|---|---|
| `POST /documents` (multipart `file`, optional `type`) | clerk, manager | store + read the file → document (201) and its pre-filled review form |
| `GET /documents/reader` | clerk, manager | which readers are available (OCR on or off), size limit, accepted types |
| `GET /documents/{id}/file` | clerk, manager | the original file |
| `GET /documents/{id}/review?type=` | clerk, manager | the pre-filled form and its checks (supplier, PO, goods receipt, duplicates, sums) |
| `POST /documents/{id}/checks` `{form}` | clerk, manager | re-run the checks on an edited form (live validation) |
| `POST /documents/{id}/confirmation` `{form}` | clerk, manager | create the PO / goods receipt / invoice; linked records are re-checked, invoices run through the agent |
| `POST /documents/{id}/discard` `{reason?}` | clerk, manager | discard without creating anything |
| `GET /samples`, `/samples/{file}` | clerk, manager | the 10 test scenarios (26 files) |

**Reading, in fallback order** (`app/documents/reader.py`), each result says which `method` was used:

1. `pdf-text`: the built-in text-layer reader (identical to the TypeScript reader on all 26 samples).
2. `pdf-text-pypdf`: pypdf, for PDFs whose fonts the built-in reader cannot decode.
3. `ocr`: scans and photos (and image-only PDFs, pages rendered with pypdfium2). OCR line scores cap the confidence
   of the fields read from them.
4. `none`: manual entry, with a message that says why.

**Verification** (`app/documents/verify.py`): line items vs subtotal, subtotal + tax vs total, tax vs tax rate, total vs
lines × (1 + rate), quantities > 0, dates that are impossible / far in the future / over 400 days old, a currency label
that disagrees with the symbols on the page. A failed check adds a warning and drops the fields involved to low
confidence (60), so the review screen highlights them. The review form then checks against the system: supplier known,
PO exists and matches the supplier and currency, duplicate invoice numbers, goods receipt quantities.

**OCR setup.** `AP_OCR_ENGINE=auto` (default) uses PaddleOCR when it is importable in the backend's Python; otherwise,
if `AP_OCR_PYTHON` points to another Python with PaddleOCR installed, runs `app/documents/ocr_worker.py` there
(`AP_OCR_LANG`, `AP_OCR_TIMEOUT_SECONDS`). `AP_OCR_ENGINE=off` disables OCR. PaddleOCR has no wheels for Python 3.14+,
so on this machine use a separate Python 3.12 or 3.13 environment:

```bash
py -3.12 -m venv backend/.venv-ocr
backend/.venv-ocr/Scripts/python -m pip install -r backend/requirements-ocr.txt
# backend/.env:  AP_OCR_PYTHON=.venv-ocr/Scripts/python.exe
```

No document leaves the server (no cloud reader). Without OCR, scans are entered by hand on the review screen.

Tests: `tests/test_documents_parity.py` (reader and the 30-step upload scenario identical to the TypeScript store, from
`documents_parity.json`), `tests/test_api_documents.py` (the API, upload validation, idempotency, file id safety, the
fallbacks with a stand-in OCR engine, row layout, the worker engine, verification). A real PaddleOCR test runs only where
PaddleOCR is installed.

## REST conventions

- Every route lives under `/api/v1`. A breaking change gets `/api/v2`; v1 keeps working until the frontend moves.
- Resources are plural nouns: `/invoices`, `/invoices/{id}`, `/documents`, `/threads`.
- Reads are `GET`. Workflow actions are `POST` sub-resources on the item, e.g. `POST /invoices/{id}/approval`, `POST /invoices/{id}/hold`.
- Status codes: 200 read, 201 created, 204 no content, 400 bad request, 401, 403 with the reason, 404, 409 conflict, 415, 422 validation.
- Errors always look like `{"error": {"code": "not_found", "message": "...", "details": ...}}`.
- Lists accept `?limit=&offset=` and filters as query parameters.
- There is no payment route. A test fails the build if one appears.
