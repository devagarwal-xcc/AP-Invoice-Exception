# CLAUDE.md

Guidance for Claude Code in this repo. **Keep this file current**: update it in the same change whenever structure, stack, commands, endpoints or conventions change.

## What this is

AP Invoice Exception: an AI agent resolves supplier-invoice exceptions (price variance, qty mismatch, missing PO/GRN, duplicates) while a human approves every action. The agent never pays; it only proposes, holds or escalates. There is no pay endpoint, and none should be added.

## Layout

```
frontend/   React 18 + Vite 5 + Tailwind + Zustand + TanStack Query (TypeScript)
backend/    FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL (SQLite for tests) + PyMuPDF/RapidOCR (Python)
```

Git repo root is this folder. Windows dev machine (PowerShell/Git Bash).

## Decisions (do not revisit without the user)

- **Backend is FastAPI (Python), RESTful. Never Node/Express.**
- REST rules: plural-noun resources, HTTP verbs for actions, proper status codes (201 create, 204 delete, 401/403/404/409/422), everything under `/api/v1` (only `/api/health` unversioned). Sign-in is `POST /sessions`, not `/login`. Errors are `{"error": str, "code"?: str}` (the web app reads these keys).
- Config and secrets live in `backend/.env` (git-ignored; template `.env.example`). `LLM_PROVIDER` / `MAIL_PROVIDER` stay `fake` until the user fills in the Anthropic key / Gmail credentials. Never put keys in the frontend or in git.
- Auth: bearer token from `POST /sessions`; all routes except health, `POST /users`, `POST /sessions` need it. Roles: `clerk`, `manager`, `requester`. Clerks are `pending` until a manager `PATCH`es them.

## Commands

Backend (from `backend/`, venv at `.venv`):

```
py -3.12 -m venv .venv ; .venv\Scripts\activate ; pip install -r requirements.txt   # use Python 3.12 (OCR needs <= 3.13)
uvicorn app.main:app --reload --port 4000     # docs at /api/docs
docker compose --profile app up -d --build    # the whole app in containers on http://localhost:8080 (nginx -> backend -> Postgres/MinIO)
docker compose up -d                          # (repo root) PostgreSQL 16 + MinIO (dev only); DATABASE_URL / STORAGE_BACKEND in .env point at them
S3_TEST_ENDPOINT=http://localhost:9000 pytest tests/test_s3_real.py   # the S3 adapter against real MinIO
TEST_DATABASE_URL=postgresql+psycopg://ap:ap@localhost:5432/ap_test pytest   # whole suite on Postgres (create ap_test once; see backend/README.md)
docker compose --profile scan up -d clamav ; CLAMAV_TEST_HOST=localhost pytest tests/test_clamav_real.py   # real malware scanner
python -m app.migrate                         # apply migrations (also runs at startup)
pytest                                        # in-memory SQLite + fake OCR/mail/LLM; 228 tests on 3.12 (5 of them need a real S3 or ClamAV server and skip when it is absent)
pip install -r requirements.lock              # exact tested versions (requirements.txt holds the ranges)
```

Frontend (from `frontend/`):

```
npm install
npm run dev            # Vite on :5173, proxies /api -> http://localhost:4000
npm run typecheck      # must pass
npm run smoke          # store-level flow tests, no backend needed
npm run build
npm run e2e:smoke       # real browser vs a running backend+frontend: BASE=http://localhost:5173/ (signs in, 14 checks)
npm run seed:export    # regenerate backend/app/seed/workspace.seed.json AND backend/tests/golden/engine_golden.json (always together; the Python engine is tested against them)
```

Port 5173 may already be taken on this machine; Vite then picks 5174/5175 (the proxy still works).

## Backend structure

`app/main.py` wires `app/routers/{auth,workspace,resources,documents,assistant,commands,mail,insights,events,admin}.py` under `/api/v1`. Models in `models.py` (users, sessions, audit_log, documents (file records), workspace + the record tables, inbound_mail, llm_calls); storage mapping in `workspace_store.py`; `hardening.py` = request ids, security headers, body limits, JSON 500, production start checks; schema changes need an Alembic migration (a test enforces it). `deps.py`: `CurrentUser`, `require_roles`, `STAFF` (clerk/manager; requesters get only Communication). `extraction.py` = PyMuPDF text layer first, OCR (`ocr.py` adapter) for scans/images, method recorded per page and field. `storage.py` = local or S3/MinIO. Full endpoint table: `backend/README.md` (keep it in sync with the routers).

## Data model (important)

Every record type has its own table (`vendors`, `purchase_orders`, `goods_receipts`, `invoices`, `threads`, `audit_entries`, `feed_items`, `notifications`, `review_documents`), each row holding the record as JSON plus a few typed, indexed columns (status, vendor, PO number, received time) and a `seq` that preserves insertion order. A one-row `workspace` table holds the version and the small shared settings. `app/workspace_store.py` is the only code that maps between that and the dict shape the rules use (`load`, `save` = diff by record so only changed rows are written, `replace_all` for reseeding); do not query those tables from elsewhere except through it. Commands load under a row lock, run the Python rules, then save. `GET /invoices`, `/invoices/{id}`, `/vendors`, `/purchase-orders`, `/goods-receipts` are real SQL reads on the indexed columns. The API never writes a whole workspace: every change is a command (row-locked, role-checked, audited, versioned). Note `audit_log` (sign-ups, access decisions, uploads) is a different table from `audit_entries` (the invoice audit trail). The seed is built by TypeScript (`frontend/src/mock/buildSeed.ts` + the agent engine) and exported to JSON; do not hand-edit the JSON.

## Rules live in two places (on purpose)

In the browser, `useStore` has a `serverMode` flag set once the backend answers: decisions then call `/api/v1/invoices/{id}/actions` etc. and hydrate from the response. With the flag off (smoke tests, the golden exporter) the local TypeScript implementations run; they are the parity oracle. There is no whole-state write: every change is a server command, so an old tab cannot undo a decision; the browser only polls the version and re-reads.

The agent rules exist in TypeScript (`frontend/src/agent/engine.ts`, `store/ops.ts`, `agent/chat.ts`) and Python (`backend/app/domain/`). Change one, change the other, then run `npm run seed:export` and `pytest`: the parity tests fail if they drift. The TypeScript copy is kept as the parity oracle (golden data comes from running it) and for the offline smoke tests; production behaviour is the Python one.

## Conventions

- Frontend API calls go through `frontend/src/store/api.ts` and `frontend/src/auth/session.ts` (`authFetch`); paths there must match the backend routes.
- Adding an endpoint: router + test in `backend/tests/` + a row in `backend/README.md` + a line here if it changes a decision or the data model.
- Don't commit `backend/data/`, `.venv*/`, `.env`.
- `docs/implementation-notes.md` records every deliberate difference from the design doc; update it when you add one.
- `frontend/scripts/e2e-smoke.mjs` is the maintained browser test. `e2e:legacy` / `test:requirements:legacy` predate the sign-in screen and cannot run; they are kept only as a reference for the PDF-brief checks.
- Security conventions (design doc section 10): never log or return secrets; new endpoints need a role check and a test for it; every response gets a request id; JSON bodies are capped at 1 MB (uploads 20 MB); production refuses to start with default secrets (see `hardening.validate_production`) and never seeds demo accounts.

## Phase plan (design doc v1.1) and status

| # | Phase | Status |
| --- | --- | --- |
| 0 | Foundation: branch, .env, docker-compose (Postgres + MinIO), Alembic, storage adapter | done and verified on PostgreSQL 16 (suite, app, e2e smoke, 12 concurrent commands). MinIO runs from `bitnamilegacy/minio` (the official images are gone), dev only; S3 storage verified against it (3 real tests + e2e upload lands in the bucket) |
| 1 | Identity and access: revocable + expiring sessions, audit log, lockout, role gating | done |
| 2 | Extraction: PyMuPDF -> OCR cascade, per-page/field method, magic-byte checks, hash reuse | done. Real RapidOCR verified on Python 3.12 with degraded synthetic scans (image + scanned PDF); not yet measured on real supplier documents |
| 3 | Real tables per record type, diff-based saves, SQL per-record reads, data migration 0004 (with downgrade) | done. Verified on SQLite and PostgreSQL; migrated a live database (51 invoices, 213 audit entries) with every collection identical and ordering preserved |
| 4 | Server-side matching, duplicate detection, classification, agent runner, assistant; **human decisions as server commands** (approve/send/escalate/hold/release/reject/override/not-duplicate, draft reset, bulk, rule + template changes) under the real session role; frontend wired to them ("server mode") | done, parity-tested (25 decision scenarios). Documents too: upload registers in the workspace, confirm/discard + PO linking + late-arrival re-checks are server commands (14 parity scenarios). Replies, follow-ups, requester answers, demo flow, read-state and draft edits too: **`PUT /workspace` is gone**, the browser never writes state. |
| 5 | LLM gateway: adapter (fake default / Anthropic), grounded + validated field suggestions in extraction, reply summaries, usage log (`llm_calls`, `GET /llm/usage`), prompt-injection guard | built and tested with a scripted fake and a stub SDK client; **AnthropicLlm not run until `ANTHROPIC_API_KEY` is in `.env`** |
| 6 | Communication: mail adapter (fake + Gmail), outbox with failed/retry (no duplicate sends), follow-ups that continue the email thread, in-app requester replies, inbound webhook + Gmail poller with dedupe, replies/follow-ups ported with parity | built and tested against the fake provider; **GmailProvider not run until credentials are in `.env`**. Follow-up timers flag what is due; sending stays a person's decision |
| 7 | Exception queue, reports, dashboard metrics (server, parity-tested), SSE live updates (browser listens; poll is a 15 s safety net) | metrics + queue + weekly report endpoints and SSE done. The dashboard/queue/reports pages still render from the same data with the TypeScript selectors (numbers are identical by parity); switching them to the endpoints is optional. Per-invoice report: `GET /reports/invoices/{id}` |
| 8 | Hardening and deployment: request ids, security headers, body limits, JSON 500, constant-time sign-in, signup rate limit, audited lockouts, sandboxed downloads, production start checks, pinned `requirements.lock`, page limit, idempotency keys, optional ClamAV scanning (verified against real ClamAV), OCR capacity limits, untrusted files opened in a separate worker process, pool pre-ping; Dockerfiles + nginx + compose `app` profile, GitHub Actions CI; e2e smoke test that signs in | done. Left (needs outside things): live Gmail/Claude checks (keys), OCR accuracy on real supplier scans (synthetic accuracy is measured, real is not), a hardened seccomp/container-per-file sandbox for the worker, an async job queue (extraction runs inside the upload request), `Decimal` money maths (a decision: it would change results by fractions of a cent) |

Work happens on branch `feature/fastapi-backend`; nothing is pushed to `main`.

## Status log

- 2026-12-09: Split into `frontend/` and `backend/`; removed the Express prototype server (still in git history at `bee3dbf`, `server/`).
- 2026-12-09: Built the FastAPI backend (auth, workspace sync, read resources, document upload); frontend switched to `/api/v1` paths.
- 2026-12-09: Phases 0-2 on `feature/fastapi-backend`: .env + docker-compose + Alembic + storage adapter; audit log, session expiry, sign-in lockout, requester gating; PyMuPDF/OCR extraction cascade. 30 pytest tests pass; verified a real server boot with startup migrations and a real PDF upload.
- 2026-12-09: Phase 4a: Python rules engine, agent runner and assistant, parity-tested against golden TS output (50 classifications, 5 rule scenarios, 25 assistant answers); manager-only settings enforced server-side (`PUT /settings`, and via `PUT /workspace`); `GET /assistant/query`. 45 tests pass.
- 2026-12-09: Phase 4c: human decisions are server commands (real role from the session, row-locked, audited); store wired to them; verified in a real browser (clerk approves in the UI, audit shows the clerk). Known prototype strings kept for parity: escalation text names Daniel Weber, and the escalation target is not yet a configurable manager. 80 tests pass.
- 2026-12-09: Phase 4e: documents: upload registers in the workspace (audited), `POST /documents/{id}/confirmations|discards` replace the browser logic (form re-validated server-side). Verified in a real browser: upload a PDF, confirm on the review screen, invoice created and matched. 98 tests pass.
- 2026-12-09: Phase 6: mail layer. Emails go through a provider adapter via an outbox (queued -> sent/failed, retry never duplicates); replies/follow-ups/requester answers are server commands (9 parity scenarios); real inbound email is attached and flagged, never auto-resolved; migration 0002 (inbound_mail). Browser-verified: clerk sends, requester confirms in the app, GRN posted, invoice auto-approved. 117 tests pass.
- 2026-12-09: Phase 7: server-side dashboard metrics, exception queue and weekly report (parity with the browser selectors for the seed and a busy state), `GET /events` SSE; the browser re-reads within about a second of anyone's change (verified with two sessions). 140 tests pass.
- 2026-12-10: OCR evaluation on synthetic data (`python -m tools.ocr_eval`): found and fixed table rows never reassembled (line items 0% -> ~95% on clean/light/photo), European number formats, garbled currency glyph, unreadable amounts crashing a document, an invoice-number label bug ("No" + "rdic"), a garbled-label fallback; contrast stretch before OCR; supplier-default currency. `tests/test_extraction_parsing.py` (33 unit tests) and a gated corpus accuracy test. Still unmeasured: real supplier documents; very rough scans/fax stay poor (manual entry). 228 tests pass on Postgres.
- 2026-12-09: Untrusted files are opened in a separate worker process (`extraction_worker.py`, `EXTRACTION_ISOLATION=process`, default in production and in the compose backend): timeout, kill-and-replace on hang/crash, Linux memory cap; tested incl. a killed worker and real OCR inside the worker; verified in the Linux container (worker pid has the 4 GiB cap, e2e 14/14 through nginx).
- 2026-12-09: Deployment: `backend/Dockerfile`, `frontend/Dockerfile` + `nginx.conf`, compose `app` profile (verified: e2e smoke 14/14 through nginx in containers, SSE intact), GitHub Actions CI (`.github/workflows/ci.yml`: backend on SQLite + Postgres, frontend, image build). Also: per-invoice report endpoint, paged invoice list, `pool_pre_ping` (a Postgres restart no longer leaves the API returning 500s), `docs/implementation-notes.md` (design doc vs built, incl. the section 8 path mapping).
- 2026-12-09: Escalation target is a real, configurable manager (no hard-coded names in the rules); timer loop flags due follow-ups (notification only) and purges expired sessions/idempotency keys; `Idempotency-Key` middleware (migration 0005) + browser sends keys, retries once, merges double clicks; optional ClamAV scanning (fails closed, verified against real ClamAV via `--profile scan`); OCR concurrency cap, per-page timeout, bounded retry. 176 tests pass.
- 2026-12-09: Phase 3: the workspace JSON document is replaced by one table per record type (`workspace_store.py`, migration 0004 moves existing data and can move it back). Saves write only changed rows; invoice/vendor/PO/GRN reads are indexed SQL. 161 tests pass on PostgreSQL; e2e 14/14; 12 concurrent commands, no lost update.
- 2026-12-09: MinIO back in `docker-compose.yml` via the pinned `bitnamilegacy/minio:2025.7.23` (the official `minio/minio` and quay.io images refuse pulls, the download returns 410). The app now stores originals in the `ap-documents` bucket (`STORAGE_BACKEND=s3` in `.env`); e2e smoke 14/14 with the upload in MinIO. Dev-only: frozen image, no security updates; production uses managed S3.
- 2026-12-09: Docker up: PostgreSQL 16 verified (154 tests on it with migrations per test, app running on it via `backend/.env`, e2e smoke 14/14, 12 concurrent commands with no lost update). MinIO removed from `docker-compose.yml` (`minio/minio` and quay.io both refuse pulls now). Conftest takes `TEST_DATABASE_URL`.
- 2026-12-09: Python 3.12 installed (winget, user scope); `backend/.venv312` created (git-ignored via `backend/.venv*/`). RapidOCR reads degraded scans for real; fuzzy supplier match for OCR near-misses; `requirements.lock` regenerated from 3.12; the running app uses the 3.12 environment. 154 tests pass there (3.15 environment: 151 + 1 skipped).
- 2026-12-09: Phase 8 hardening (see the table) + `npm run e2e:smoke` (14 checks, all passing against the live servers). 151 tests pass.
- 2026-12-09: Phase 5: LLM gateway. The model only suggests: values must appear in the document text, output is schema-validated, rule-read fields always win, failures fall back to rules. Migration 0003. 131 tests pass.
- 2026-12-09: Last browser-only flows moved to the server (demo invoice flow, read-state, draft edits via debounced PATCH); `PUT /workspace` removed; requesters get a filtered workspace (own threads + what they reference). Browser-verified: draft edit persists through reload, requester view works. 120 tests pass.
