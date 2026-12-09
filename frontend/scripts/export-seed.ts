// Writes the demo dataset (built by the TypeScript agent rules) to JSON for the FastAPI backend, plus golden
// engine results the backend's Python port is tested against.
// Run from frontend/: npm run seed:export   (regenerate both files together)
import './_utc';
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { buildInitialState } from '../src/mock/buildSeed';
import { pickPersisted } from '../src/store/persist';
import { classify } from '../src/agent/engine';
import { contextFor, reclassifyAll } from '../src/store/ops';

const root = resolve(process.cwd(), '../backend');
const write = (rel: string, data: unknown) => {
  const out = resolve(root, rel);
  mkdirSync(dirname(out), { recursive: true });
  writeFileSync(out, JSON.stringify(data));
  return out;
};

const state = buildInitialState();
console.log('wrote', write('app/seed/workspace.seed.json', pickPersisted(state)), `(${Object.keys(state.invoices).length} invoices)`);

const now = Date.now();
const classifyGolden = Object.fromEntries(Object.values(state.invoices).map((i) => [i.id, classify(i, contextFor(state, i), state.settings)]));

const PATCHES: Record<string, Partial<typeof state.settings>> = {
  tol3: { priceTolPct: 3 },
  tol1: { priceTolPct: 1 },
  dupHigh: { dupSensitivity: 'High' },
  auto1000: { autoApproveUnder: 1000 },
  suggest: { autonomy: 'suggest' },
};
const scenarios: Record<string, unknown> = {};
for (const [name, patch] of Object.entries(PATCHES)) {
  const c = structuredClone(state);
  Object.assign(c.settings, patch);
  const auditBefore = c.audit.length;
  const res = reclassifyAll(c, 'Test', now);
  scenarios[name] = {
    patch,
    result: res,
    invoices: Object.fromEntries(
      Object.values(c.invoices).map((i) => [i.id, { status: i.status, exceptionType: i.exceptionType, escalated: i.escalated, approval: i.approval ?? null, heldBy: i.heldBy ?? null, draftTemplate: i.draft?.template ?? null }]),
    ),
    newAudit: c.audit.slice(auditBefore).map((a) => [a.invoiceId, a.actor, a.role, a.timestamp, a.action, a.reason]),
    feedHead: c.feed.slice(0, 5).map((f) => [f.kind, f.text]),
  };
}
console.log('wrote', write('tests/golden/engine_golden.json', { now, classify: classifyGolden, scenarios }));
