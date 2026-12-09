/* Headless smoke test: drives the real store through demo flows F1–F5 and rule changes. */
import { useStore } from '../src/store/store';
import { buildInitialState } from '../src/mock/buildSeed';
import { pickPersisted } from '../src/store/persist';

// Load the backend seed straight into the store (no server needed for this test).
const seed = () => useStore.getState().hydrate(pickPersisted(buildInitialState()), 1, { newEpoch: true });
import { computeKpis, queueItems, acceptance } from '../src/store/selectors';
import { primaryAction } from '../src/agent/engine';

const S = () => useStore.getState();
let failures = 0;
function check(cond: unknown, msg: string) {
  if (cond) console.log(`  ✓ ${msg}`);
  else {
    failures++;
    console.log(`  ✗ ${msg}`);
  }
}
const inv = (id: string) => S().invoices[id];
const kpis = () => computeKpis(S(), Date.now());
const lastToast = () => S().toasts[S().toasts.length - 1];

async function main() {
  seed();
  S().setSpeed(4);
  const all = Object.values(S().invoices);
  const by: Record<string, number> = {};
  all.forEach((i) => (by[i.status] = (by[i.status] ?? 0) + 1));
  console.log('Initial status counts', by);
  const types: Record<string, number> = {};
  all.filter((i) => i.status === 'Exception' || i.status === 'On hold').forEach((i) => (types[i.exceptionType ?? '-'] = (types[i.exceptionType ?? '-'] ?? 0) + 1));
  console.log('Open exception types', types);
  const conf: Record<string, number> = {};
  all.filter((i) => i.cls).forEach((i) => (conf[i.cls!.confidenceLevel] = (conf[i.cls!.confidenceLevel] ?? 0) + 1));
  console.log('Confidence levels', conf);
  console.log('KPIs', kpis());
  console.log('Acceptance', acceptance(S()));
  for (const id of ['INV-2207', 'INV-2209', 'INV-2210', 'INV-2215', 'INV-2219', 'INV-2201', 'INV-2212', 'INV-2224', 'INV-2222', 'INV-2225', 'INV-2220', 'INV-2223', 'INV-2204', 'INV-2217', 'INV-2189', 'INV-2194', 'INV-2200']) {
    const i = inv(id);
    console.log(`  ${id} ${i.status}/${i.approval ?? '-'} ${i.exceptionType ?? ''} conf=${i.cls?.confidence} esc=${i.escalated} :: ${i.cls?.diagnosis} => ${i.cls?.recommendedAction}`);
  }

  console.log('\nF1 auto-resolve');
  const before = kpis();
  await S().processNewInvoice();
  const n = inv('INV-2231');
  check(n && n.status === 'Matched' && n.approval === 'auto', `INV-2231 matched & auto-approved (${n?.status}/${n?.approval})`);
  check(n.total === 3240, `INV-2231 total $3,240.00 (${n.total})`);
  check(S().feed[0].text.includes('Auto-approved INV-2231 (+1.5%, within 2% tolerance)'), `feed: ${S().feed[0].text}`);
  const after = kpis();
  check(after.invoicesToday === before.invoicesToday + 1, `Invoices today +1 (${before.invoicesToday} → ${after.invoicesToday})`);
  check(after.autoMatchedPct !== before.autoMatchedPct, `Auto-matched % changes (${before.autoMatchedPct.toFixed(2)} → ${after.autoMatchedPct.toFixed(2)})`);

  console.log('\nF2 price variance');
  const sav0 = kpis().savings;
  S().updateDraft('INV-2207', { body: inv('INV-2207').draft!.body + '\n\nP.S. Please quote our PO number on the credit note.' });
  check(inv('INV-2207').draft!.edited, 'draft marked edited');
  S().sendDraft('INV-2207');
  check(inv('INV-2207').awaitingReply, 'awaiting reply');
  const t2 = S().threads.find((t) => t.invoiceId === 'INV-2207')!;
  check(t2 && t2.status === 'Awaiting reply', 'thread Awaiting reply');
  await S().simulateReply(t2.id);
  check(inv('INV-2207').status === 'Resolved', `INV-2207 Resolved (${inv('INV-2207').status})`);
  check(inv('INV-2207').creditNote?.no === 'CN-0912', `credit note ${inv('INV-2207').creditNote?.no} ${inv('INV-2207').creditNote?.amount}`);
  const acts = S().audit.filter((a) => a.invoiceId === 'INV-2207').map((a) => a.action);
  console.log('   audit:', acts.join(' | '));
  for (const a of ['Exception raised: Price variance', 'Draft created', 'Draft edited', 'Email sent to Jonas Keller', 'Reply received', 'Credit note recorded', 'Resolved']) check(acts.includes(a), `audit has "${a}"`);
  const sav1 = kpis().savings;
  check(Math.abs(sav1 - sav0 - 108) < 0.5 || sav1 - sav0 >= 108, `savings increased by credit ($${(sav1 - sav0).toFixed(2)})`);

  console.log('\nF3 missing GRN');
  check(inv('INV-2209').exceptionType === 'Missing GRN', 'INV-2209 Missing GRN');
  S().approve('INV-2209');
  const t3 = S().threads.find((t) => t.invoiceId === 'INV-2209')!;
  check(t3?.counterpartName === 'Sophie Martin', `thread to ${t3?.counterpartName}`);
  await S().simulateReply(t3.id);
  check(inv('INV-2209').status === 'Matched', `INV-2209 Matched (${inv('INV-2209').status}/${inv('INV-2209').approval})`);
  check(S().grns[inv('INV-2209').poNo!]?.no === 'GRN-5530', `GRN posted ${S().grns[inv('INV-2209').poNo!]?.no}`);
  check(inv('INV-2209').cls!.matchLines.every((l) => l.status === 'match'), 'all lines green');

  console.log('\nF4 duplicate');
  const d0 = kpis().duplicates;
  check(inv('INV-2210').status === 'On hold' && inv('INV-2210').duplicateOf === 'INV-2198', 'INV-2210 on hold, dup of INV-2198');
  S().approve('INV-2210');
  check(inv('INV-2210').status === 'Rejected', `INV-2210 Rejected (${inv('INV-2210').resolution})`);
  check(kpis().duplicates === d0 + 1, `Duplicates prevented ${d0} → ${kpis().duplicates}`);

  console.log('\nF5 escalation');
  S().setRole('clerk');
  const pa = primaryAction(inv('INV-2215'), 'clerk');
  check(pa.disabled && pa.label === 'Requires manager approval', `clerk sees "${pa.label}"`);
  check(inv('INV-2215').escalated, 'agent escalated INV-2215');
  S().setRole('manager');
  const q = queueItems(S(), 'manager', Date.now()).filter((x) => x.inv.escalated).map((x) => x.inv.id);
  check(q.includes('INV-2215'), `pinned for manager: ${q.join(', ')}`);
  S().approve('INV-2215');
  check(inv('INV-2215').approval === 'manager' && inv('INV-2215').resolution === 'Approved by manager', `INV-2215 ${inv('INV-2215').status} · ${inv('INV-2215').resolution}`);
  const last = S().audit.filter((a) => a.invoiceId === 'INV-2215').pop()!;
  check(last.actor === 'Daniel Weber' && last.role === 'Manager', `audit actor ${last.actor} (${last.role})`);
  check(S().notifications[0].title.includes('approved by Daniel'), `notification: ${S().notifications[0].title}`);

  console.log('\nRules re-classification');
  S().updateSettings({ priceTolPct: 3 }, 'price tolerance → 3%');
  console.log('   toast:', lastToast().title, '|', lastToast().message);
  check(inv('INV-2219').status === 'Matched', `INV-2219 resolved by 3% tolerance (${inv('INV-2219').status})`);
  S().updateSettings({ priceTolPct: 1 }, 'price tolerance → 1%');
  console.log('   toast:', lastToast().title, '|', lastToast().message);
  check(inv('INV-2222').status === 'Exception' && inv('INV-2225').status === 'Exception', `INV-2222/2225 new exceptions at 1% (${inv('INV-2222').status}, ${inv('INV-2225').status})`);
  S().updateSettings({ priceTolPct: 2 }, 'price tolerance → 2%');
  S().updateSettings({ dupSensitivity: 'High' }, 'dup → High');
  console.log('   toast:', lastToast().title, '|', lastToast().message);
  check(inv('INV-2223').status === 'On hold', `INV-2223 fuzzy duplicate at High (${inv('INV-2223').status}, conf ${inv('INV-2223').cls?.confidence})`);
  S().updateSettings({ dupSensitivity: 'Medium' }, 'dup → Medium');
  S().updateSettings({ autoApproveUnder: 1000 }, 'auto-approve → $1000');
  check(inv('INV-2212').status === 'Matched', `INV-2212 accepted under $1,000 (${inv('INV-2212').status})`);
  S().updateSettings({ autonomy: 'suggest' }, 'autonomy → suggest');
  console.log('   toast:', lastToast().title, '|', lastToast().message);

  const rules = S().audit.filter((a) => a.invoiceId === 'RULES');
  check(rules.length >= 6 && rules.every((a) => a.actor && a.timestamp && a.action && a.reason), `rule changes logged in audit (${rules.length})`);
  check(S().audit.every((a) => a.actor && a.timestamp && a.action && a.reason), 'every audit entry has actor, timestamp, action, reason');

  console.log('\nOther actions');
  S().setRole('clerk');
  S().reject('INV-2204', 'Buyer already sent the PO by phone');
  check(inv('INV-2204').manualReview, 'reject → manual review');
  S().override('INV-2204', 'resolve', 'Resolved outside the tool with procurement');
  check(inv('INV-2204').status === 'Resolved', 'override → resolved');
  S().hold('INV-2201', 'Waiting for re-scan of the PDF');
  check(inv('INV-2201').status === 'On hold', 'hold');
  S().releaseHold('INV-2201');
  check(inv('INV-2201').status === 'Exception', `release hold → ${inv('INV-2201').status}`);
  const t194 = S().threads.find((t) => t.invoiceId === 'INV-2194')!;
  S().sendFollowUp(t194.id);
  check(S().threads.find((t) => t.id === t194.id)!.status === 'Follow-up sent', 'follow-up sent');
  await S().simulateReply(t194.id);
  check(inv('INV-2194').status === 'Resolved', `INV-2194 after reply: ${inv('INV-2194').status} ${inv('INV-2194').resolution}`);
  const t217 = S().threads.find((t) => t.invoiceId === 'INV-2217')!;
  await S().simulateReply(t217.id);
  check(inv('INV-2217').status === 'Matched', `INV-2217 after PO reply: ${inv('INV-2217').status} (PO ${inv('INV-2217').poNo})`);
  const low = queueItems(S(), 'clerk', Date.now()).filter((x) => x.inv.cls?.isLowRisk && !x.action.disabled && x.action.kind !== 'manual' && x.action.kind !== 'none').map((x) => x.inv.id);
  S().bulkApprove(low);
  console.log('   bulk:', low.join(', '), '|', lastToast().message);
  console.log('Acceptance', acceptance(S()));
  check(!JSON.stringify(S()).match(/"Pay"/), 'no Pay action in state');

  seed(); // what POST /api/v1/workspace/resets does on the server
  check(inv('INV-2207').status === 'Exception' && !inv('INV-2231'), 'reset restores initial data');

  console.log('\nRequester (Sophie) view');
  S().setRole('clerk');
  S().approve('INV-2209');
  S().setRole('requester');
  const ts = S().threads.find((t) => t.invoiceId === 'INV-2209' && t.counterpartName === 'Sophie Martin')!;
  check(!!ts, 'Sophie has the delivery confirmation request');
  await S().requesterReply(ts.id, 'Yes, all chairs, lamps and markers arrived.');
  check(inv('INV-2209').status === 'Matched' && S().grns[inv('INV-2209').poNo!]?.no === 'GRN-5530', `Sophie's own reply posts GRN-5530 → ${inv('INV-2209').status}`);
  const ra = S().audit.filter((a) => a.invoiceId === 'INV-2209' && a.role === 'Requester').pop();
  check(!!ra && ra.actor === 'Sophie Martin' && ra.reason.includes('requester mailbox'), `audit: ${ra?.actor} (${ra?.role}) · ${ra?.reason}`);
  S().setRole('clerk');

  console.log(failures ? `\n${failures} FAILURE(S)` : '\nALL CHECKS PASSED');
  process.exit(failures ? 1 : 0);
}
main().catch((e) => {
  console.error(e);
  process.exit(1);
});
