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
.venv\Scripts\activate ; pip install -r requirements.txt
uvicorn app.main:app --reload --port 4000     # docs at /api/docs
docker compose up -d                          # (repo root) PostgreSQL + MinIO; set DATABASE_URL in .env to use it
python -m app.migrate                         # apply migrations (also runs at startup)
pytest                                        # in-memory SQLite + fake OCR/mail, 120 tests
```

Frontend (from `frontend/`):

```
npm install
npm run dev            # Vite on :5173, proxies /api -> http://localhost:4000
npm run typecheck      # must pass
npm run smoke          # store-level flow tests, no backend needed
npm run build
npm run seed:export    # regenerate backend/app/seed/workspace.seed.json AND backend/tests/golden/engine_golden.json (always together; the Python engine is tested against them)
```

Port 5173 may already be taken on this machine; Vite then picks 5174/5175 (the proxy still works).

## Backend structure

`app/main.py` wires `app/routers/{auth,workspace,resources,documents}.py` under `/api/v1`. Models in `models.py` (users, sessions, audit_log, documents, workspace); schema changes need an Alembic migration (a test enforces it). `deps.py`: `CurrentUser`, `require_roles`, `STAFF` (clerk/manager; requesters get only Communication). `extraction.py` = PyMuPDF text layer first, OCR (`ocr.py` adapter) for scans/images, method recorded per page and field. `storage.py` = local or S3/MinIO. Full endpoint table: `backend/README.md` (keep it in sync with the routers).

## Data model today (important)

The frontend still runs the agent rules in the browser and persists its whole state as one versioned document: `GET/PUT /api/v1/workspace`. The read-only resource endpoints (`/invoices`, `/vendors`, ...) are views over that document. The seed is built by TypeScript (`frontend/src/mock/buildSeed.ts` + agent engine) and exported to JSON; do not hand-edit the JSON.

Planned direction: real tables per resource, per-record writes, agent rules moved server-side, 409 on stale `baseVersion`. Do this incrementally and keep the frontend working.

## Rules live in two places (on purpose)

In the browser, `useStore` has a `serverMode` flag set once the backend answers: decisions then call `/api/v1/invoices/{id}/actions` etc. and hydrate from the response. With the flag off (smoke tests, the golden exporter) the local TypeScript implementations run; they are the parity oracle. There is no whole-state write: every change is a server command, so an old tab cannot undo a decision; the browser only polls the version and re-reads.

The agent rules exist in TypeScript (`frontend/src/agent/engine.ts`, `store/ops.ts`, `agent/chat.ts`) and Python (`backend/app/domain/`). Change one, change the other, then run `npm run seed:export` and `pytest`: the parity tests fail if they drift. The TypeScript copy is kept as the parity oracle (golden data comes from running it) and for the offline smoke tests; production behaviour is the Python one.

## Conventions

- Frontend API calls go through `frontend/src/store/api.ts` and `frontend/src/auth/session.ts` (`authFetch`); paths there must match the backend routes.
- Adding an endpoint: router + test in `backend/tests/` + a row in `backend/README.md` + a line here if it changes a decision or the data model.
- Don't commit `backend/data/`, `.venv/`, `.env`.
- The frontend `e2e.mjs` / `requirements.mjs` scripts predate the sign-in screen and stop at the login page; they need updating before they are useful.

## Phase plan (design doc v1.1) and status

| # | Phase | Status |
| --- | --- | --- |
| 0 | Foundation: branch, .env, docker-compose (Postgres + MinIO), Alembic, storage adapter | done (Postgres not yet run: Docker was off) |
| 1 | Identity and access: revocable + expiring sessions, audit log, lockout, role gating | done |
| 2 | Extraction: PyMuPDF -> OCR cascade, per-page/field method, magic-byte checks, hash reuse | done (RapidOCR untested on a real scan: needs Python <= 3.13) |
| 3 | Real tables for vendors/POs/GRNs/invoices/threads/exceptions/settings; frontend per-record calls | next |
| 4 | Server-side matching, duplicate detection, classification, agent runner, assistant; **human decisions as server commands** (approve/send/escalate/hold/release/reject/override/not-duplicate, draft reset, bulk, rule + template changes) under the real session role; frontend wired to them ("server mode") | done, parity-tested (25 decision scenarios). Documents too: upload registers in the workspace, confirm/discard + PO linking + late-arrival re-checks are server commands (14 parity scenarios). Replies, follow-ups, requester answers, demo flow, read-state and draft edits too: **`PUT /workspace` is gone**, the browser never writes state. |
| 5 | LLM gateway (Claude) | needs `ANTHROPIC_API_KEY` |
| 6 | Communication: mail adapter (fake + Gmail), outbox with failed/retry (no duplicate sends), follow-ups that continue the email thread, in-app requester replies, inbound webhook + Gmail poller with dedupe, replies/follow-ups ported with parity | built and tested against the fake provider; **GmailProvider not run until credentials are in `.env`**. Not done: automatic follow-up timers |
| 7 | Exception queue, reports, dashboard metrics, assistant endpoint, SSE | planned |
| 8 | Hardening, e2e scripts that sign in, docs | planned |

Work happens on branch `feature/fastapi-backend`; nothing is pushed to `main`.

## Status log

- 2026-12-09: Split into `frontend/` and `backend/`; removed the Express prototype server (still in git history at `bee3dbf`, `server/`).
- 2026-12-09: Built the FastAPI backend (auth, workspace sync, read resources, document upload); frontend switched to `/api/v1` paths.
- 2026-12-09: Phases 0-2 on `feature/fastapi-backend`: .env + docker-compose + Alembic + storage adapter; audit log, session expiry, sign-in lockout, requester gating; PyMuPDF/OCR extraction cascade. 30 pytest tests pass; verified a real server boot with startup migrations and a real PDF upload.
- 2026-12-09: Phase 4a: Python rules engine, agent runner and assistant, parity-tested against golden TS output (50 classifications, 5 rule scenarios, 25 assistant answers); manager-only settings enforced server-side (`PUT /settings`, and via `PUT /workspace`); `GET /assistant/query`. 45 tests pass.
- 2026-12-09: Phase 4c: human decisions are server commands (real role from the session, row-locked, audited); store wired to them; verified in a real browser (clerk approves in the UI, audit shows the clerk). Known prototype strings kept for parity: escalation text names Daniel Weber, and the escalation target is not yet a configurable manager. 80 tests pass.
- 2026-12-09: Phase 4e: documents: upload registers in the workspace (audited), `POST /documents/{id}/confirmations|discards` replace the browser logic (form re-validated server-side). Verified in a real browser: upload a PDF, confirm on the review screen, invoice created and matched. 98 tests pass.
- 2026-12-09: Phase 6: mail layer. Emails go through a provider adapter via an outbox (queued -> sent/failed, retry never duplicates); replies/follow-ups/requester answers are server commands (9 parity scenarios); real inbound email is attached and flagged, never auto-resolved; migration 0002 (inbound_mail). Browser-verified: clerk sends, requester confirms in the app, GRN posted, invoice auto-approved. 117 tests pass.
- 2026-12-09: Last browser-only flows moved to the server (demo invoice flow, read-state, draft edits via debounced PATCH); `PUT /workspace` removed; requesters get a filtered workspace (own threads + what they reference). Browser-verified: draft edit persists through reload, requester view works. 120 tests pass.
