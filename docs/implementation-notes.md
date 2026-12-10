# Implementation notes against the design document (v1.1)

Where the built system matches the AP Invoice Exception Agent design document, and where it deliberately differs.
The authoritative, always-current API reference is `backend/README.md` (and `/api/docs` while running in development).

## Section 8: API surface

The document proposed `/api/...` paths. The built API is RESTful (resources are nouns, verbs are HTTP methods) under
`/api/v1`. Mapping:

| Design doc | Built | Note |
| --- | --- | --- |
| `POST /api/auth/signup` | `POST /api/v1/users` | 201; clerks start `pending` |
| `POST /api/auth/login` | `POST /api/v1/sessions` | 201, returns a token |
| `POST /api/auth/logout` | `DELETE /api/v1/sessions/current` | 204 |
| `GET /api/auth/me` | `GET /api/v1/users/me` | |
| `GET /api/auth/users` | `GET /api/v1/users` | manager only |
| `POST /api/auth/users/{id}/approve`, `/reject` | `PATCH /api/v1/users/{id}` with `{"status": "active" \| "rejected"}` | also revokes and re-approves; audited |
| `POST /api/v1/documents` | `POST /api/v1/documents?name=&hint=` | same; raw body |
| `GET /api/v1/documents/{id}/file` | same | served sandboxed |
| `POST /api/v1/documents/{id}/confirm`, `/discard` | `POST /api/v1/documents/{id}/confirmations`, `/discards` | creating a confirmation / discard record |
| `GET /api/assistant/query?q=` | `GET /api/v1/assistant/query?q=` | read-only |
| `POST /api/invoices/upload` (batch) | not built | the web app uploads each file with `POST /documents`; one request per file keeps errors per file |
| `GET /api/invoices` | `GET /api/v1/invoices` | paged (`limit`, `offset`, `X-Total-Count`) |
| `GET /api/invoices/{id}` | `GET /api/v1/invoices/{id}` | |
| `POST /api/invoices/{id}/extraction/review` | `POST /api/v1/documents/{id}/confirmations` | extraction is reviewed on the document, before an invoice exists |
| `POST /api/invoices/{id}/diagnosis/review` | `POST /api/v1/invoices/{id}/actions` with `reject`, `override`, `not_duplicate` | |
| `POST /api/invoices/{id}/actions` | same | `approve`, `send`, `escalate`, `hold`, `release`, `reject`, `override`, `not_duplicate` |
| `GET /api/exceptions` | `GET /api/v1/exceptions` | ranked, with the caller's main action |
| `GET /api/threads` | `GET /api/v1/threads` | requesters see only their own |
| `POST /api/threads/{id}/send` | `POST /api/v1/invoices/{id}/actions` (`send` / `approve`) | a draft belongs to an invoice; follow-ups: `POST /threads/{id}/follow-ups` |
| `POST /api/mail/inbound` | `POST /api/v1/mail/inbound` | secret header; deduplicated |
| `GET /api/reports/{group_id}` | `GET /api/v1/reports/invoices/{id}` | plus `GET /reports/weekly` |
| `GET /api/dashboard/metrics` | `GET /api/v1/dashboard/metrics` | |
| `GET /api/events` | `GET /api/v1/events` | Server-Sent Events: the version only, never data |
| `GET/PUT /api/settings` | `GET/PUT /api/v1/settings`, `PUT /settings/templates/{key}` | manager only to change; PUT re-evaluates open invoices |

Added beyond the document: `GET /workspace` (+ `/workspace/version`, `POST /workspace/resets`), `/vendors`, `/purchase-orders`,
`/goods-receipts`, `/audit-entries`, `/audit-log`, `/llm/usage`, `POST /threads/{id}/replies`, `/simulated-replies` (demo),
`POST /threads/{tid}/messages/{mid}/deliveries` (retry), `/demo/...`, `PATCH /invoices/{id}/draft`, `/notifications/reads`.

All requests accept an `Idempotency-Key` header (section 10). Every response carries `X-Request-ID`. Errors are `{"error", "code"?, "requestId"?}`.

## Sections 4 and 6: stack

| Design doc | Built |
| --- | --- |
| React 18 + Vite + TypeScript + Tailwind, Zustand + Immer, TanStack Query, Recharts | as specified |
| FastAPI, Pydantic v2 | as specified |
| PostgreSQL + SQLAlchemy 2 + Alembic, JSONB for payloads | as specified; one table per record type with typed indexed columns plus the record as JSONB (`workspace_store.py`); migrations 0001-0005 tested on SQLite and PostgreSQL |
| PyMuPDF text layer, RapidOCR fallback | as specified; per-page method and per-field provenance recorded |
| S3-compatible storage (boto3; MinIO locally) | as specified; MinIO runs from a frozen archive image for development only (the official images are gone) |
| Postgres-backed job queue (pgqueuer / Procrastinate) | **not built.** Extraction runs inside the upload request, bounded by an OCR worker cap, per-page timeout and bounded retry. A queue would make the upload return immediately and the review screen poll for the result: a UX change not yet needed at current volumes |
| Argon2id or scrypt, revocable bearer sessions | scrypt; sessions stored server-side, expire, revoked when a clerk is revoked |
| Temporal | not evaluated (the doc says only "if workflows become long-running") |
| Gmail API; SMTP/IMAP | Gmail adapter written and tested against a fake; **not run against real Gmail** |
| LLM gateway (Claude) | adapter written and tested against a scripted fake and a stub SDK client; **not run against the real API** |
| SSE for live updates | as specified |
| Hash-based routing, browser-native PDF viewer | as specified (unchanged from the prototype) |

## Section 5: agent workflow

- Deterministic rules own every number and decision; the model only suggests, and only values found in the document text are accepted (always flagged "check").
- Matching uses floats with tolerances as the prototype did, not `Decimal` (section 5.3 asks for `Decimal`). This keeps byte-for-byte parity with the prototype's behaviour (tested against golden data from the TypeScript code); amounts are rounded to cents at the same points. Moving to `Decimal` is a contained change in `domain/engine.py` (and `fmt.py`) but would change results by fractions of a cent in some cases, so it should be a decision, not a side effect.
- OCR quality was measured on synthetic degraded documents (`tools/ocr_eval.py`), which found and fixed real parser bugs; accuracy on real supplier documents remains unmeasured (section 12.2 asks for a sample corpus and section 13 for a decision on languages: only English labels are recognised).
- Exact duplicate files are detected by SHA-256 and the OCR result is reused; duplicate invoice numbers are warned at confirmation.

## Section 10: security and human controls

Implemented: server-side RBAC on every route; salted slow password hashes; revocable expiring sessions; sign-in lockout (audited) and signup rate limit; constant-time sign-in; manager sign-up code; clerk approval; append-only audit log for access decisions and uploads; file extension + signature + size + page-count checks; sandboxed downloads; optional ClamAV scanning that fails closed; request ids, security headers, body limits; idempotency keys; human approval before any email is sent or any extraction becomes a record; production start checks; no payment endpoint.

Partly implemented: the PyMuPDF/OCR parsing runs in a separate worker process (`extraction_worker.py`) with a timeout, kill-and-replace and a Linux memory cap, verified in the Linux container with a real scan (default in production). It is process isolation, not a hardened sandbox (no seccomp, no container per file).

Not implemented: encryption at rest (the deployment's storage/database settings), retention/deletion rules (a policy decision), MFA / SSO / password reset (out of scope in section 2.3).

## Section 12: acceptance criteria

Each criterion maps to an automated check. `frontend/scripts/e2e-smoke.mjs` (a real browser, 14 checks) covers upload, review/confirm, sign-in and role limits, send-and-reply, and live updates; the backend suite covers the rest (extraction methods incl. real OCR, matching reproducibility via parity tests, clerk approval and revocation, requester restriction at the API, the assistant returning "not found" and changing nothing, email never sent without approval, duplicate handling, late-PO re-checks, reports and dashboard derived from stored data).

## Open decisions from section 13 that still need a person

Real Gmail/Claude accounts and keys; the matching policy (tolerances, tax handling, partial deliveries) beyond the prototype defaults; production hosting and secrets management; retention rules; whether an ERP is a PO/GRN source; production identity (SSO/MFA).
