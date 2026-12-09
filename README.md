# AP Invoice Exception

An AI agent that resolves supplier-invoice exceptions (price variance, quantity mismatch, missing PO, missing GRN, duplicates), with a human approving every action.

```
frontend/   React + Vite + Tailwind web app
backend/    FastAPI (Python) REST API
```

## Frontend

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173, proxies /api to http://localhost:4000
```

See [frontend/README.md](frontend/README.md).

## Backend

```bash
cd backend
py -m venv .venv
.venv/Scripts/activate   # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 4000
```

Optional: `docker compose up -d` starts PostgreSQL and MinIO. API keys (Claude, Gmail) go in `backend/.env`, copied from `backend/.env.example`. See [backend/README.md](backend/README.md). Run both together: backend on :4000, then `npm run dev` in `frontend/`.

Project conventions and structure for Claude Code live in [CLAUDE.md](CLAUDE.md).
