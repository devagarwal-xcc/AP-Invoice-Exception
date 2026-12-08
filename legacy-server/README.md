# Legacy server (Express) — temporary

The demo backend from the prototype. The frontend still talks to it (port 4000, through Vite's `/api` proxy) while the FastAPI backend in `backend/` is built. It is deleted once FastAPI serves everything the frontend needs.

- `index.ts`: state, reset, upload, files, samples and read-only endpoints; JSON-file storage in `data/db.json`.
- `extract.ts`: document reader for uploads.
- `seed/`: seed data (`mockData.ts`, `buildSeed.ts`) and the 26 sample documents (`sampleDocs.ts`, `sample-docs/`).
- `scripts/`: `extract-check.ts` (`npm run test:extract`), `make-sample-docs.ts` (`npm run samples`).

It imports types and the rule engine from `../frontend/src`, so the seed is built by the same rules the app runs.

Do not add features here: new work goes into `backend/`.
