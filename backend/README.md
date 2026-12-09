# Backend (FastAPI)

RESTful JSON API for the AP Invoice Exception app. Python, FastAPI, SQLAlchemy 2 + Alembic, PostgreSQL (SQLite for tests/quick runs), PyMuPDF + RapidOCR, pytest.

## Run

```bash
docker compose up -d                  # from the repo root: PostgreSQL :5432 + MinIO :9000 (optional, see .env)
cd backend
py -m venv .venv
.venv/Scripts/activate                # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                # then fill in keys (see below); macOS/Linux: cp
uvicorn app.main:app --reload --port 4000
```

- API: http://localhost:4000/api/v1 · interactive docs: http://localhost:4000/api/docs
- Startup applies Alembic migrations (`python -m app.migrate` does it by hand) and, on an empty database, loads the demo workspace plus three demo accounts (`daniel.weber@northwind-mfg.com` / `Manager@123`, `priya.sharma@northwind-mfg.com` / `Clerk@123`, `sophie.martin@northwind-mfg.com` / `Buyer@123`).
- New migration after changing `app/models.py`: `alembic revision --autogenerate -m "what changed"` (a test fails if models and migrations drift).
- Tests: `pytest` (in-memory SQLite, fake OCR/LLM/mail).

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

Never put keys in the frontend or in git.

## API (all under `/api/v1`, JSON, `Authorization: Bearer <token>` except where noted)

Errors always look like `{"error": "message", "code"?: "..."}`.

| Resource | Methods | Notes |
| --- | --- | --- |
| `/users` | `POST` (public), `GET` (manager) | `POST` = sign up. Clerks start `pending`; managers need the sign-up code |
| `/users/me` | `GET` | Signed-in user |
| `/users/{id}` | `PATCH` (manager) | `{"status": "active" \| "rejected"}` approves, declines, revokes (ends sessions) or re-approves a clerk |
| `/audit-log?action=` | `GET` (manager) | Append-only: sign-ups, approvals/declines/revocations, document uploads |
| `/sessions` | `POST` (public) | Sign in, returns `{user, token}` (201). 5 failures lock that email+client for 15 min (429 + `Retry-After`) |
| `/sessions/current` | `DELETE` | Sign out (204) |
| `/workspace` | `GET` | The shared state the web app reads (a requester gets only their own requests and what they refer to). **Read-only**: there is no whole-state write; every change is a command below, under the caller's real role, audited and versioned |
| `/workspace/version` | `GET` | Cheap polling |
| `/workspace/resets` | `POST` | Re-seed the demo data (201) |
| `/vendors`, `/vendors/{id}` | `GET` | |
| `/purchase-orders`, `/purchase-orders/{no}` | `GET` | |
| `/goods-receipts`, `/goods-receipts/{po_no}` | `GET` | Keyed by PO number |
| `/invoices?status=&vendorId=`, `/invoices/{id}` | `GET` | Detail includes vendor, PO, GRN, threads, audit |
| `/threads?invoiceId=`, `/audit-entries?invoiceId=` | `GET` | Staff see all threads; a requester sees only requests addressed to them |
| `/threads/{id}/follow-ups` | `POST` (clerk/manager) | Send a follow-up on a thread awaiting a reply (continues the same email thread) |
| `/threads/{id}/replies` | `POST` (requester) | A requester answers a request from inside the app; only for threads addressed to them. The outcome is applied (GRN posted / PO linked, invoice re-matched) |
| `/threads/{id}/simulated-replies` | `POST` (clerk/manager) | Demo only, `MAIL_PROVIDER=fake`: the supplier/requester "answers" with a canned reply (409 otherwise) |
| `/threads/{tid}/messages/{mid}/deliveries` | `POST` (clerk/manager) | Retry an email whose send failed (409 if already sent: never duplicates) |
| `/mail/inbound` | `POST` (header `X-Mail-Secret`) | A webhook/forwarder delivers one real email: matched to its thread (provider thread id, `In-Reply-To`, then sender + subject), attached, team notified. Deduplicated; **no outcome is applied from free text**. 503 until `MAIL_WEBHOOK_SECRET` is set |
| `/settings` | `GET`, `PUT` (manager) | `PUT` takes a validated partial patch plus a `label`; changes the rules and re-evaluates every open invoice. Returns the new workspace |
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
| `/documents?name=&hint=` | `POST` (clerk/manager) | Raw file bytes (PDF/PNG/JPG, 20 MB; extension and file signature must agree). Stores the file, reads it with PyMuPDF then OCR, registers it in the workspace review list (audited), returns fields, per-field confidence, method per page/field, plus the new workspace |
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
  extraction.py  PyMuPDF text layer -> OCR fallback -> label-based field parsing
  ocr.py         OCR adapter (RapidOCR; fake in tests; none = manual entry)
  storage.py     file storage adapter (local disk / S3 / MinIO)
  seeding.py     demo users + workspace seed
  domain/        engine.py (3-way match, duplicates, classification, drafts), agent.py (apply the agent's decision, audit, feed), actions.py (human decisions), assistant.py, fmt.py (JS-compatible formatting)
  routers/       auth.py, workspace.py, resources.py, documents.py, assistant.py, commands.py, mail.py
  mail.py        mail adapter: FakeMailProvider (tests/demo) and GmailProvider (send + poll)
  outbox.py      queued -> sent / failed delivery, retry; inbound.py: attach a real reply to its thread, deduplicated
  seed/          workspace.seed.json (generated, see below)
tests/           pytest (in-memory SQLite)
```

## Rules engine and parity tests

`app/domain` is a Python port of the browser's agent rules. `tests/test_engine_parity.py` requires it to reproduce the TypeScript results exactly: all 50 seeded classifications, five rule-change scenarios (audit text and feed entries included), 25 assistant answers and 25 human-decision, 14 document, 9 reply/follow-up and 2 demo-flow scenarios, all run through the real store with a fixed clock (`test_actions_parity.py`, `test_documents_parity.py`), from golden data written by `npm run seed:export` in `frontend/` (regenerate seed and golden together, always).

## Seed data

`app/seed/workspace.seed.json` is generated from the frontend's TypeScript seed (which runs the agent rules) so both sides agree. Regenerate after changing `frontend/src/mock/`: `cd frontend && npm run seed:export`.

## Known gaps

- The workspace is still one versioned JSON document that the web app saves whole (and the agent rules still run in the browser). Real tables, per-record writes and a server-side matching engine are the next phases (see CLAUDE.md). Until then a requester can read the whole workspace through `/workspace`.
- The agent rules still exist twice (TypeScript in the browser's local store, Python here) on purpose: the TypeScript copy is the parity oracle for the tests and runs the offline smoke tests. The browser never writes state itself in normal use.
- `GmailProvider` is written against the Gmail API but has not been run (no credentials yet); everything else in the mail layer is tested against the fake provider. There is no automatic follow-up timer yet: follow-ups are sent by a person (the doc requires human approval before sending).
- RapidOCR needs a Python version ONNX Runtime supports (3.9-3.13). On 3.14+ it cannot install: scans fall back to manual entry. Extraction runs inside the request (a job queue is planned).
- LLM and Gmail adapters are not built yet; `.env` already has their slots.
