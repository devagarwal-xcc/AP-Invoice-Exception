/**
 * Exports the TypeScript seed (frontend/tests/support/buildSeed.ts) as a fixture for the Python seed port.
 *   npm run parity:export   (writes backend/tests/fixtures/seed_parity.json, next to engine_parity.json)
 *
 * The Python seed (backend/app/seed) must build exactly the same persisted state, and the Python agent
 * (backend/app/engine/agent.py) must apply rule changes (reclassifyAll) exactly as the TypeScript one does.
 * Ids made by uid() contain random characters, so the backend test compares everything except those ids.
 */
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildInitialState } from './support/buildSeed';
import { pickPersisted } from '../src/store/persist';
import { reclassifyAll } from '../src/store/ops';
import { acceptance, computeKpis, exceptionsByType, needsAttention, queueItems, resolvedPerDay, unreadThreads, weeklyReports } from '../src/store/selectors';
import type { AppData } from '../src/store/state';
import type { Role, Settings } from '../src/types';

const HOUR = 3_600_000;
const OUT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'backend', 'tests', 'fixtures', 'seed_parity.json');

// Two clocks: the engine fixture's, and one late in the evening on a month end.
const CLOCKS = [Date.UTC(2026, 11, 8, 9, 0, 0), Date.UTC(2027, 2, 31, 22, 45, 0)];

// Rule changes applied to a fresh seed, then reclassifyAll (the store calls it after every settings change).
const RULE_CHANGES: { name: string; patch: Partial<Settings>; hoursLater: number }[] = [
  { name: 'price_tol_3pct', patch: { priceTolPct: 3 }, hoursLater: 0 },
  { name: 'price_tol_1pct_dup_high', patch: { priceTolPct: 1, dupSensitivity: 'High' }, hoursLater: 2 },
  { name: 'suggest_manager_2000_auto_1000', patch: { autonomy: 'suggest', managerThreshold: 2000, autoApproveUnder: 1000 }, hoursLater: 30 },
  { name: 'qty_tol_25pct_amount_0', patch: { qtyTolPct: 25, priceTolAmt: 0 }, hoursLater: 1 },
];

const ROLES: Role[] = ['clerk', 'manager', 'requester'];

// Queue, dashboard and report figures (selectors.ts) for the Python port.
const selectorsFor = (s: AppData, now: number) => ({
  kpis: computeKpis(s, now),
  queue: Object.fromEntries(ROLES.map((r) => [r, queueItems(s, r, now).map((q) => ({ id: q.inv.id, priority: q.priority, rank: q.rank, action: q.action }))])),
  needsAttention: Object.fromEntries(ROLES.map((r) => [r, needsAttention(s, r, now)])),
  exceptionsByType: exceptionsByType(s),
  resolvedPerDay: resolvedPerDay(s, now),
  acceptance: acceptance(s),
  weeklyReports: weeklyReports(s, now),
  unreadThreads: unreadThreads(s),
});

const seeds = CLOCKS.map((now) => {
  const s = buildInitialState(now);
  return { now, state: pickPersisted(s), selectors: selectorsFor(s, now) };
});

const now = CLOCKS[0];
const ruleChanges = RULE_CHANGES.map((rc) => {
  const s = buildInitialState(now);
  s.settings = { ...s.settings, ...rc.patch };
  const at = now + rc.hoursLater * HOUR;
  const result = reclassifyAll(s, 'Daniel Weber', at);
  return { name: rc.name, patch: rc.patch, at, result, invoices: s.invoices, audit: s.audit, feed: s.feed, notifications: s.notifications };
});

mkdirSync(dirname(OUT), { recursive: true });
writeFileSync(OUT, JSON.stringify({ generatedFrom: 'frontend/tests/support/buildSeed.ts via frontend/tests/export-seed.ts', seeds, ruleChanges }));
console.log(`wrote ${OUT}\n  ${seeds.length} seeds, ${ruleChanges.length} rule changes (${ruleChanges.map((r) => `${r.name}: ${r.result.evaluated} evaluated, ${r.result.changedIds.length} changed`).join('; ')})`);
