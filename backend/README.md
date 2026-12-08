# Backend (FastAPI)

The production backend for the AP Invoice Exception Agent. It replaces `legacy-server/` phase by phase.

## Run

From the repo root:

```bash
npm run backend:install   # creates backend/.venv and installs requirements-dev.txt
npm run backend:dev       # http://localhost:8000, interactive docs at http://localhost:8000/api/docs
npm run backend:test      # pytest
npm run backend:lint      # ruff check + ruff format --check
```

Or directly, inside `backend/` with the venv active: `uvicorn app.main:app --reload --port 8000`, `pytest`, `ruff check .`.

Configuration comes from environment variables with the prefix `AP_` or from `backend/.env` (see `.env.example`).

## Layout

```
app/
  main.py              create_app(): middleware, error handlers, /api/v1 router
  core/config.py       Settings (AP_ENVIRONMENT, AP_API_V1_PREFIX, AP_CORS_ORIGINS)
  core/errors.py       one error format for every failure
  core/middleware.py   X-Request-ID on every response
  api/v1/router.py     includes one module per resource from api/v1/endpoints/
  schemas/             Pydantic request and response models
  engine/              rule engine: pure functions, no I/O (ported from frontend/src/agent/engine.ts)
  services/            business operations: load, check permission and lock, run engine, write audit
  models/, db/         database models, sessions, seed
tests/                 pytest (TestClient)
```

## REST conventions

- Every route lives under `/api/v1`. A breaking change gets `/api/v2`; v1 keeps working until the frontend moves.
- Resources are plural nouns: `/invoices`, `/invoices/{id}`, `/documents`, `/threads`.
- Reads are `GET`. Workflow actions are `POST` sub-resources on the item, e.g. `POST /invoices/{id}/approval`, `POST /invoices/{id}/hold`.
- Status codes: 200 read, 201 created, 204 no content, 400 bad request, 401, 403 with the reason, 404, 409 conflict, 415, 422 validation.
- Errors always look like `{"error": {"code": "not_found", "message": "...", "details": ...}}`.
- Lists accept `?limit=&offset=` and filters as query parameters.
- There is no payment route. A test fails the build if one appears.
