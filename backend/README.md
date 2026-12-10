# Backend (FastAPI)

RESTful JSON API for the AP Invoice Exception app. Python, FastAPI, SQLAlchemy 2 + Alembic, PostgreSQL (SQLite for tests/quick runs), PyMuPDF + RapidOCR, pytest.

## Run

```bash
docker compose up -d                  # from the repo root: PostgreSQL :5432 + MinIO :9000 (console :9001). Optional: SQLite and local disk work without Docker
cd backend
py -3.12 -m venv .venv              # Python 3.12 (3.9-3.13): newer versions cannot install the OCR library
.venv/Scripts/activate                # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                # then fill in keys (see below); macOS/Linux: cp
uvicorn app.main:app --reload --port 4000
```

- API: http://localhost:4000/api/v1 · interactive docs: http://localhost:4000/api/docs
- Startup applies Alembic migrations (`python -m app.migrate` does it by hand) and, on an empty database, loads the demo workspace plus three demo accounts (`daniel.weber@northwind-mfg.com` / `Manager@123`, `priya.sharma@northwind-mfg.com` / `Clerk@123`, `sophie.martin@northwind-mfg.com` / `Buyer@123`).
- New migration after changing `app/models.py`: `alembic revision --autogenerate -m "what changed"` (a test fails if models and migrations drift).
- Tests: `pytest` (in-memory SQLite, fake OCR/LLM/mail). To run the whole suite on PostgreSQL (the schema is rebuilt from the Alembic migrations for every test): `docker compose exec -T postgres psql -U ap -d ap_exception -c "CREATE DATABASE ap_test;"` once, then `TEST_DATABASE_URL=postgresql+psycopg://ap:ap@localhost:5432/ap_test pytest`.

## Configuration (`backend/.env`, git-ignored; template in `.env.example`)

| Setting | Purpose |
| --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://ap:ap@localhost:5432/ap_exception` (matches docker-compose) or `sqlite:///./data/app.db` |
| `STORAGE_BACKEND`, `UPLOAD_DIR`, `S3_*` | Original files on local disk or S3/MinIO |
| `OCR_ENGINE`, `OCR_DPI`, `OCR_MIN_TEXT_CHARS` | Scan fallback; `none` disables OCR (scans are typed in by hand) |
| `LLM_PROVIDER`, `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | **Put the Claude key here**, then set `LLM_PROVIDER=anthropic` |
| `MAIL_PROVIDER`, `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, `GMAIL_REFRESH_TOKEN`, `GMAIL_SENDER`, `GMAIL_POLL_SECONDS` | **Put the Gmail credentials here**, then set `MAIL_PROVIDER=gmail`. Scopes needed: `gmail.send` and `gmail.readonly` only. With Gmail on, the server polls for replies every `GMAIL_POLL_SECONDS` |
| `MAIL_WEBHOOK_SECRET` | Shared secret for `POST /mail/inbound` (empty = disabled) |
| `MANAGER_SIGNUP_CODE`, `SESSION_TTL_HOURS` | Sign-up code for managers; session lifetime |
| `CLAMAV_HOST`, `CLAMAV_PORT` | Scan every upload with ClamAV (`docker compose --profile scan up -d clamav`). Empty = no scanning. If set but unreachable, uploads are refused (503), never waved through |
| `EXTRACTION_ISOLATION`, `EXTRACTION_TIMEOUT_SECONDS`, `EXTRACTION_MEMORY_MB` | `process` opens and OCRs untrusted files in a separate worker process (default in production; the compose backend uses it): a crash, hang or runaway parser kills only a worker, the API answers "could not be read safely, enter it by hand" and the worker is replaced. Per-worker memory cap on Linux |
| `OCR_MAX_CONCURRENT`, `OCR_PAGE_TIMEOUT_SECONDS`, `OCR_RETRIES` | OCR capacity: pages read at once, per-page timeout (a slow page is left for a person), bounded retries |
| `MAINTENANCE_SECONDS` | How often due follow-ups are flagged and expired sessions / old idempotency keys are purged |

Never put keys in the frontend or in git.

## Running everything in containers

`docker compose --profile app up -d --build` starts PostgreSQL, MinIO, the backend (image from `backend/Dockerfile`, Python 3.12, non-root, health-checked) and the web app (nginx serving the built frontend and proxying `/api` to the backend, with the live-update stream unbuffered) on http://localhost:8080. Secrets and keys still come from `backend/.env`; the database and storage hosts are overridden for the container network. `docker compose down` removes the containers but keeps the data volumes (`-v` deletes them). CI (`.github/workflows/ci.yml`) runs the backend tests on SQLite and PostgreSQL, the frontend typecheck/smoke/build, and builds both images.

## Production

Set `APP_ENV=production`. The server then **refuses to start** unless `MANAGER_SIGNUP_CODE` is a non-default secret of 12+ characters, `CORS_ORIGINS` lists real origins (no `*`), `MAIL_WEBHOOK_SECRET` (if set) is 16+ characters, and `MAIL_PROVIDER` is not `fake`. In production the demo accounts are not created (`SEED_DEMO_USERS` overrides) and `/api/docs` is off. Use `pip install -r requirements.lock` for the exact tested versions.

Every response carries `X-Request-ID` (a caller's id is kept if well-formed; it is also in 413/500 error bodies), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store` for API data. JSON bodies are capped at 1 MB (uploads 20 MB), chunked bodies included. The database pool tests connections before use (`pool_pre_ping`), so a database restart heals without restarting the API. An unexpected error is a JSON 500 with the request id and no internals. Downloaded originals are served with `Content-Security-Policy: sandbox`. Sign-in costs the same for unknown and known emails, 5 failures lock a client+email for 15 minutes (the lockout is audited), and sign-ups are limited per address.

## API (all under `/api/v1`, JSON, `Authorization: Bearer <token>` except where noted)

**Retries:** send an `Idempotency-Key` header (8-100 chars) on any POST/PUT/PATCH. The first answer is stored for 24 hours and replayed (with `Idempotent-Replay: true`) if the same key is sent again, so a retry after a network drop never applies twice. Keys belong to the caller's session and one method+path (reuse for something else: 422 `key_reused`); a still-running first attempt gives 409 `in_progress`; failed requests are not stored, so they can be retried. The web app does this automatically.

Errors always look like `{"error": "message", "code"?: "..."}`.

| Resource | Methods | Notes |
| --- | --- | --- |
| `/users` | `POST` (public), `GET` (manager) | `POST` = sign up. Clerks start `pending`; managers need the sign-up code |
| `/users/me` | `GET` | Signed-in user |
| `/users/{id}` | `PATCH` (manager) | `{"status": "active" \| "rejected"}` approves, declines, revokes (ends sessions) or re-approves a clerk |
| `/dashboard/metrics` | `GET` (clerk/manager) | KPIs, exceptions by type, resolved per day, what needs attention (for the caller's real role), agent acceptance. Optional `asOf` (ms) for reproducible results |
| `/exceptions` | `GET` (clerk/manager) | The exception queue, ranked by priority, with the caller's main action per invoice |
| `/reports/weekly` | `GET` (clerk/manager) | Savings, resolution time, top suppliers by exceptions, acceptance, KPIs |
| `/events` | `GET` (any signed-in role) | Server-Sent Events: `{"version": N}` whenever the workspace changes; the client then re-reads `/workspace`. Carries no business data |
| `/llm/usage` | `GET` (manager) | Model calls by task and outcome (tokens, latency) and the most recent calls |
| `/audit-log?action=` | `GET` (manager) | Append-only: sign-ups, approvals/declines/revocations, document uploads |
| `/sessions` | `POST` (public) | Sign in, returns `{user, token}` (201). 5 failures lock that email+client for 15 min (429 + `Retry-After`) |
| `/sessions/current` | `DELETE` | Sign out (204) |
| `/workspace` | `GET` | The shared state the web app reads (a requester gets only their own requests and what they refer to). **Read-only**: there is no whole-state write; every change is a command below, under the caller's real role, audited and versioned |
| `/workspace/version` | `GET` | Cheap polling |
| `/workspace/resets` | `POST` | Re-seed the demo data (201) |
| `/vendors`, `/vendors/{id}` | `GET` | |
| `/purchase-orders`, `/purchase-orders/{no}` | `GET` | |
| `/goods-receipts`, `/goods-receipts/{po_no}` | `GET` | Keyed by PO number |
| `/invoices?status=&vendorId=&limit=&offset=`, `/invoices/{id}` | `GET` | Newest first, paged (default 100, max 1000; total in `X-Total-Count`); real SQL on indexed columns. Detail includes vendor, PO, GRN, threads, audit |
| `/reports/invoices/{id}` | `GET` (clerk/manager) | The full story of one invoice: source documents (with extraction method), matching, the agent's reasoning, communications, audit trail, resolution, timeline |
| `/threads?invoiceId=`, `/audit-entries?invoiceId=` | `GET` | Staff see all threads; a requester sees only requests addressed to them |
| `/threads/{id}/follow-ups` | `POST` (clerk/manager) | Send a follow-up on a thread awaiting a reply (continues the same email thread) |
| `/threads/{id}/replies` | `POST` (requester) | A requester answers a request from inside the app; only for threads addressed to them. The outcome is applied (GRN posted / PO linked, invoice re-matched) |
| `/threads/{id}/simulated-replies` | `POST` (clerk/manager) | Demo only, `MAIL_PROVIDER=fake`: the supplier/requester "answers" with a canned reply (409 otherwise) |
| `/threads/{tid}/messages/{mid}/deliveries` | `POST` (clerk/manager) | Retry an email whose send failed (409 if already sent: never duplicates) |
| `/mail/inbound` | `POST` (header `X-Mail-Secret`) | A webhook/forwarder delivers one real email: matched to its thread (provider thread id, `In-Reply-To`, then sender + subject), attached, team notified. Deduplicated; **no outcome is applied from free text**. 503 until `MAIL_WEBHOOK_SECRET` is set |
| `/settings` | `GET`, `PUT` (manager) | `PUT` takes a validated partial patch plus a `label` (`escalationManager` names who escalations are assigned to, else the longest-standing active manager); changes the rules and re-evaluates every open invoice. Returns the new workspace |
| `/settings/templates/{key}` | `PUT` (manager) | Replace an email template; refreshes open drafts |
| `/invoices/{id}/actions` | `POST` (clerk/manager) | `{action: approve | send | escalate | hold | release | reject | override | not_duplicate, reason?, note?, alt?}`. Runs under the signed-in user's real role (a clerk cannot approve a manager-level invoice: 403). Returns `{version, data, toasts}` |
| `/demo/invoices`, `/invoices/{id}/processings` | `POST` (clerk/manager) | Demo flow: a supplier invoice arrives, then extraction + the agent's decision. 404 when `APP_ENV=production` |
| `/threads/{id}` | `PATCH` | `{"unread": false}`: mark a thread read (requesters: own threads only) |
| `/notifications/reads` | `POST` (clerk/manager) | `{ids?}`: mark notifications read |
| `/invoices/bulk-actions` | `POST` (clerk/manager) | `{action: "approve", invoiceIds}` |
| `/invoices/{id}/draft` | `PATCH` (clerk/manager) | Edit the draft email (marks it edited). Returns only `{version}` (it is called while typing) |
| `/invoices/{id}/draft-resets` | `POST` (clerk/manager) | Restore the agent's draft |
| `/catalog` | `GET` | |
| `/assistant/query?q=` | `GET` (clerk/manager) | Invoice assistant: status, diagnosis, next step and latest buyer/supplier updates for an invoice or PO number. Read-only, deterministic, from stored data |
| `/documents?name=&hint=` | `POST` (clerk/manager) | Raw file bytes (PDF/PNG/JPG, 20 MB; extension and file signature must agree). Stores the file, reads it with PyMuPDF then OCR, registers it in the workspace review list (audited), returns fields, per-field confidence, method per page/field (`text_layer` / `ocr_rapidocr` / `llm`), plus the new workspace. Fields the rules could not read may be suggested by the model, only if the value appears in the document text, always flagged "check" |
| `/documents/{id}/confirmations` | `POST` (clerk/manager) | Confirm a reviewed document (the form is re-validated server-side): creates the PO / GRN / invoice, links by PO number, merges partial receipts, re-checks waiting invoices and runs the agent on a new invoice. 422 with the reasons, 409 if not awaiting review |
| `/documents/{id}/discards` | `POST` (clerk/manager) | Discard with a reason |
| `/documents/{id}/file` | `GET` | Original file |
| `GET /api/health` | `GET` (public, not versioned) | |

Access: requesters can use only `/threads`, `/workspace*`, `/users/me` and `/sessions`; everything else is clerk/manager. There is no payment endpoint: the agent can only propose, hold or escalate.

## Layout

```
app/
  main.py        app factory, CORS, router wiring, startup seeding
  config.py      settings (env / .env)
  db.py models.py  SQLAlchemy engine + tables (users, sessions, audit_log, documents, workspace)
  migrate.py     applies Alembic migrations (alembic/ holds the versions)
  schemas.py     request/response models
  deps.py        auth dependencies (CurrentUser, require_roles, STAFF)
  errors.py      {"error", "code"} error bodies
  security.py ratelimit.py audit.py   password hashing + tokens, sign-in lockout, audit log helper
  extraction.py  PyMuPDF text layer -> OCR fallback -> label-based field parsing -> (optional) grounded LLM gap-fill
  llm.py llm_tasks.py  LLM adapter (fake / Anthropic) and its tasks: field suggestions (grounded, validated), reply summaries; every call logged
  ocr.py         OCR adapter (RapidOCR; fake in tests; none = manual entry)
  storage.py     file storage adapter (local disk / S3 / MinIO)
  seeding.py     demo users + workspace seed
  workspace_store.py  the record tables <-> the workspace shape the rules use: load, save (writes only changed rows), SQL per-record reads
  domain/        engine.py (3-way match, duplicates, classification, drafts), agent.py (apply the agent's decision, audit, feed), actions.py (human decisions), assistant.py, fmt.py (JS-compatible formatting)
  routers/       auth.py, workspace.py, resources.py, documents.py, assistant.py, commands.py, mail.py, insights.py, events.py, admin.py
  domain/metrics.py  dashboard / queue / report numbers (port of the browser selectors)
  mail.py        mail adapter: FakeMailProvider (tests/demo) and GmailProvider (send + poll)
  outbox.py      queued -> sent / failed delivery, retry; inbound.py: attach a real reply to its thread, deduplicated
  extraction_worker.py  the isolated worker process that opens and OCRs untrusted files
  scanner.py idempotency.py maintenance.py  malware scan adapter (ClamAV), Idempotency-Key middleware, timer jobs (follow-ups due, cleanup)
  domain/followups.py  flags follow-ups that are due (notification only: a person sends them)
  seed/          workspace.seed.json (generated, see below)
tests/           pytest (in-memory SQLite)
```

## Evaluating OCR

`python -m tools.ocr_eval --n 3` generates invoices with known contents in four layouts (plain columns, ruled table, two-column header with a logo box, European formats), damages them five ways (clean, light scan, heavy scan, phone photo with perspective and shadow, fax), reads them with the real pipeline and prints field-level accuracy per layout and per condition (`--save DIR` keeps the images, `--json FILE` the raw scores). Use it before and after any change to extraction or OCR. `tests/test_ocr_synthetic.py` fails if accuracy on a fixed set drops below floors set under the measured values. Synthetic data finds parser bugs and guards regressions; it cannot replace real scans.

## Rules engine and parity tests

`app/domain` is a Python port of the browser's agent rules. `tests/test_engine_parity.py` requires it to reproduce the TypeScript results exactly: all 50 seeded classifications, five rule-change scenarios (audit text and feed entries included), 25 assistant answers and 25 human-decision, 14 document, 9 reply/follow-up, 2 demo-flow scenarios and the dashboard/queue/report numbers (seed and a busy state), all run through the real store with a fixed clock (`test_actions_parity.py`, `test_documents_parity.py`), from golden data written by `npm run seed:export` in `frontend/` (regenerate seed and golden together, always).

## Seed data

`app/seed/workspace.seed.json` is generated from the frontend's TypeScript seed (which runs the agent rules) so both sides agree. Regenerate after changing `frontend/src/mock/`: `cd frontend && npm run seed:export`.

## Known gaps

- The shared state is stored per record (see Layout) and commands still serialise on one row lock, so write throughput is one command at a time. That is fine for an AP team; a per-invoice lock would be the next step if it ever is not.
- The agent rules exist twice on purpose: TypeScript in the browser's local store (the parity oracle for the tests and the offline smoke tests) and Python here (what production runs).
- Follow-ups that are due are *flagged* automatically (a notification per outbound email, every `MAINTENANCE_SECONDS`); sending one is always a person's decision.
- `GmailProvider` is written against the Gmail API but has not been run (no credentials yet); everything else in the mail layer is tested against the fake provider. There is no automatic follow-up timer: follow-ups are sent by a person (the doc requires human approval before sending).
- `AnthropicLlm` is tested against a stub SDK client only (no key yet). Draft rewriting and assistant rephrasing by the model are not built (the doc leaves them optional).
- OCR runs on Python 3.12 (RapidOCR needs 3.9-3.13; on 3.14+ it cannot install and scans fall back to manual entry, which also happens whenever the engine is unavailable). **Measured on synthetic documents** (`python -m tools.ocr_eval`, 4 layouts x 5 conditions, 60 documents): on clean pages, light scans and phone photos the date, PO, supplier and currency are read ~100% of the time, the total 83-100%, the invoice number 75-92% and line items 94-98% (light scans ~70%); on very rough scans and fax-quality images it is poor (line items ~0-14%, invoice number 17-25%): those fall back to manual entry. That is **not** a measure of real suppliers' documents (logos, stamps, handwriting, unusual layouts): a sample of real scans is still needed. Every OCR field is flagged "check" and the review screen warns when line totals do not add up. What the evaluation fixed: table rows are rebuilt from where each text box sits (deskewed), European amounts (`2.499,00`) and a currency symbol after the amount are read, OCR garbling of the currency glyph is tolerated, an unreadable amount is skipped instead of failing the document, the invoice-number label needs a word boundary, a garbled label ("Tnivoice No:") is recovered at lower confidence, and when the symbol is unreadable the supplier's usual currency is used (flagged). Contrast stretching is applied before OCR (the only preprocessing step that helped both rough and clean scans; upscaling and denoising hurt clean ones). Extraction runs inside the request (a job queue is planned).