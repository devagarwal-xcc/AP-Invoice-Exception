// Writes the demo dataset (built by the TypeScript agent rules) to JSON for the FastAPI backend.
// Run from frontend/: npm run seed:export
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { buildInitialState } from '../src/mock/buildSeed';
import { pickPersisted } from '../src/store/persist';

const out = resolve(process.cwd(), '../backend/app/seed/workspace.seed.json');
mkdirSync(dirname(out), { recursive: true });
const data = pickPersisted(buildInitialState());
writeFileSync(out, JSON.stringify(data));
console.log(`wrote ${out} (${Object.keys(data.invoices).length} invoices)`);
