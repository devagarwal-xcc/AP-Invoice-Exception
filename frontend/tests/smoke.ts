/* Headless smoke test: drives the real store through demo flows F1–F5 and rule changes. */
import { useStore } from '../src/store/store';
import { buildInitialState } from '../../legacy-server/seed/buildSeed';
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

  seed(); // what POST /api/reset does on the server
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

  await uploadChecks();

  console.log(failures ? `\n${failures} FAILURE(S)` : '\nALL CHECKS PASSED');
  process.exit(failures ? 1 : 0);
}
main().catch((e) => {
  console.error(e);
  process.exit(1);
});

/* ------------------------------------------------------------------ */
/* Upload page: the sample documents, read by the real extractor,      */
/* confirmed through the store exactly as the review screen does it.   */
/* ------------------------------------------------------------------ */
async function uploadChecks() {
  const { readFileSync } = await import('node:fs');
  const { extractDocument } = await import('../../legacy-server/extract');
  const { SAMPLE_DIR } = await import('../../legacy-server/seed/buildSeed');
  const { initialForm, checkForm, NEW_VENDOR } = await import('../src/store/documents');
  const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

  /** Upload a sample file, take the pre-filled review form (optionally adjusted), confirm it. */
  async function upload(file: string, adjust?: (f: ReturnType<typeof initialForm>) => void) {
    const buf = readFileSync(`${SAMPLE_DIR}/${file}`);
    const mime = file.endsWith('.pdf') ? 'application/pdf' : 'image/png';
    const id = S().addUploadedDocument({ fileId: `sample:${file}`, fileName: file, mime, size: buf.length, extraction: extractDocument(buf, mime, file) });
    const doc = S().documents.find((d) => d.id === id)!;
    const form = initialForm(S(), doc);
    adjust?.(form);
    const r = S().confirmDocument(id, form);
    // Wait for the agent's processing animation (speed 4x) to finish on invoices
    for (let k = 0; r.invoiceId && k < 40 && inv(r.invoiceId).status === 'Processing'; k++) await sleep(100);
    if (r.invoiceId) await sleep(150);
    return { id, r, doc: S().documents.find((d) => d.id === id)! };
  }

  console.log('\nUpload documents');
  seed();
  S().setRole('clerk');
  S().setSpeed(4);
  check(S().documents.length === 2 && S().documents.some((d) => d.id === 'DOC-0001' && d.status === 'waiting') && S().documents.some((d) => d.id === 'DOC-0002' && d.status === 'needs_review'), 'seed: DOC-0001 waiting for PO-8106, DOC-0002 needs review');

  // S1 complete set: PO, GRN, invoice → matched + auto-approved
  const p1 = await upload('s1-summit-po-8101.pdf');
  check(p1.r.ok && S().pos['PO-8101']?.lines.length === 3 && p1.doc.status === 'linked', 'S1: PO-8101 created from the uploaded PDF');
  const g1 = await upload('s1-summit-grn-8501.pdf');
  check(g1.r.ok && S().grns['PO-8101']?.no === 'GRN-8501' && g1.doc.status === 'linked', 'S1: GRN-8501 linked to PO-8101');
  const i1 = await upload('s1-summit-invoice-SSG-61001.pdf');
  const s1 = inv(i1.r.invoiceId!);
  check(s1 && s1.status === 'Matched' && s1.approval === 'auto' && s1.vendorRef === 'SSG-61001', `S1: invoice ${s1?.id} → ${s1?.status}/${s1?.approval}`);
  check(S().audit.some((a) => a.invoiceId === s1.id && a.action === 'Invoice uploaded' && a.actor === 'Priya Sharma'), 'S1: audit "Invoice uploaded" by Priya');

  // S2 invoice first (Missing GRN), GRN later re-checks it → Matched
  await upload('s2-helios-po-8102.pdf');
  const i2 = await upload('s2-helios-invoice-HIS-71002.pdf');
  const s2 = i2.r.invoiceId!;
  check(inv(s2).exceptionType === 'Missing GRN', `S2: invoice before goods receipt → ${inv(s2).exceptionType}`);
  const g2 = await upload('s2-helios-grn-8502.pdf');
  check(g2.r.rechecked.includes(s2) && inv(s2).status === 'Matched', `S2: GRN-8502 re-checks ${s2} → ${inv(s2).status}`);
  check(S().audit.some((a) => a.invoiceId === s2 && a.action === 'GRN-8502 linked'), 'S2: audit on the invoice shows the goods receipt link');

  // S3 price variance, S4 short delivery
  await upload('s3-meridian-po-8103.pdf');
  await upload('s3-meridian-grn-8503.pdf');
  const s3 = (await upload('s3-meridian-invoice-MC-51003.pdf')).r.invoiceId!;
  check(inv(s3).exceptionType === 'Price variance' && !!inv(s3).draft, `S3: €90.10 vs €85.00 → ${inv(s3).exceptionType}, draft ready`);
  await upload('s4-atlas-po-8104.pdf');
  await upload('s4-atlas-grn-8504.pdf');
  const s4 = (await upload('s4-atlas-invoice-AE-61004.pdf')).r.invoiceId!;
  check(inv(s4).exceptionType === 'Qty mismatch', `S4: 50 billed, 44 received → ${inv(s4).exceptionType}`);

  // S5 the seeded GRN waits for PO-8106; uploading the PO links it
  const p5 = await upload('s5-nordic-po-8106.pdf');
  check(p5.r.ok && S().documents.find((d) => d.id === 'DOC-0001')!.status === 'linked', 'S5: PO-8106 links the waiting GRN-8506 (DOC-0001)');
  const s5 = (await upload('s5-nordic-invoice-NOS-81006.pdf')).r.invoiceId!;
  check(inv(s5).status === 'Matched', `S5: invoice → ${inv(s5).status}`);

  // S6 the seeded invoice without a PO number
  const d2 = S().documents.find((d) => d.id === 'DOC-0002')!;
  const r6 = S().confirmDocument('DOC-0002', initialForm(S(), d2));
  for (let k = 0; k < 40 && inv(r6.invoiceId!).status === 'Processing'; k++) await sleep(100);
  check(inv(r6.invoiceId!).exceptionType === 'Missing PO', `S6: DOC-0002 (no PO number) → ${inv(r6.invoiceId!).exceptionType}`);

  // S7 duplicate of INV-2226
  const s7 = (await upload('s7-brightline-invoice-BP-45694-copy.pdf')).r.invoiceId!;
  check(inv(s7).status === 'On hold' && inv(s7).duplicateOf === 'INV-2226', `S7: BP-45694 again → ${inv(s7).status}, duplicate of ${inv(s7).duplicateOf}`);

  // S8 over the manager threshold
  await upload('s8-orion-po-8108.pdf');
  await upload('s8-orion-grn-8508.pdf');
  const s8 = (await upload('s8-orion-invoice-OM-61008.pdf')).r.invoiceId!;
  check(inv(s8).escalated && inv(s8).cls?.requiresManager, `S8: €12,672 → escalated to manager`);

  // S9 new supplier created at review
  const p9 = await upload('s9-granite-po-8109.pdf');
  check(p9.r.ok && !!S().vendors['granite-tool-co'], `S9: new supplier created (${S().vendors['granite-tool-co']?.name})`);
  await upload('s9-granite-grn-8509.pdf');
  const s9 = (await upload('s9-granite-invoice-GTC-1009.pdf')).r.invoiceId!;
  check(inv(s9).vendorId === 'granite-tool-co' && inv(s9).status === 'Matched', `S9: invoice matched to the new supplier → ${inv(s9).status}`);

  // S10 scan: nothing read, typed in by hand
  await upload('s10-kestrel-po-8110.pdf');
  await upload('s10-kestrel-grn-8510.pdf');
  const scan = await upload('s10-kestrel-invoice-KIT-71010-scan.png', (f) => {
    Object.assign(f, { type: 'invoice', vendorId: 'kestrel', number: 'KIT-71010', poNo: 'PO-8110', date: '2026-12-05', currency: 'GBP', terms: 'Net 30', taxRate: 20, edited: ['supplier', 'number', 'poNo', 'date', 'currency', 'lines'] });
    f.lines = [{ description: 'Firewall configuration (fixed fee)', qty: 1, unitPrice: 1450 }, { description: 'Network switch 24-port', qty: 2, unitPrice: 310 }];
  });
  check(!scan.doc.extraction.ok && inv(scan.r.invoiceId!).status === 'Matched' && inv(scan.r.invoiceId!).extractionConfidence === 100, `S10: scan entered by hand → ${inv(scan.r.invoiceId!).status} (confidence ${inv(scan.r.invoiceId!).extractionConfidence}%)`);

  // Guard rails
  const again = await upload('s1-summit-po-8101.pdf');
  check(!again.r.ok && /already exists/.test(again.r.error ?? '') && again.doc.status === 'needs_review', `blocked: ${again.r.error}`);
  S().discardDocument(again.id, 'Uploaded twice');
  check(S().documents.find((d) => d.id === again.id)!.status === 'discarded', 'discard keeps the document as Discarded');
  const blank = S().addUploadedDocument({ fileId: 'sample:x', fileName: 'x.png', mime: 'image/png', size: 1, extraction: { ok: false, message: '', detectedType: null, confidence: 0, fields: {}, fieldConfidence: {}, lines: [] } });
  const bd = S().documents.find((d) => d.id === blank)!;
  const errs = checkForm(S(), bd, initialForm(S(), bd)).filter((c) => c.tone === 'error').map((c) => c.text);
  check(errs.length >= 2 && S().confirmDocument(blank, initialForm(S(), bd)).ok === false, `empty form is blocked (${errs.length} errors)`);
  const g = await upload('s3-meridian-grn-8503.pdf', (f) => {
    f.number = 'GRN-8599';
    f.lines = [{ description: 'Glycerine USP 99.5% (25kg)', qty: 5, unitPrice: 0 }];
  });
  check(g.r.ok && S().grns['PO-8103'].no === 'GRN-8503 + GRN-8599' && S().grns['PO-8103'].lines[0].qtyReceived === 35, 'second delivery on a PO adds quantities (GRN-8503 + GRN-8599)');
  const nv = initialForm(S(), bd);
  nv.vendorId = NEW_VENDOR;
  nv.newVendor.name = 'Summit Safety Gear';
  check(checkForm(S(), bd, nv).some((c) => c.tone === 'warning' && /already exists/.test(c.text)), 'warns when a "new" supplier already exists');
  S().setRole('requester');
  check(S().confirmDocument(blank, nv).ok === false, 'requester cannot confirm documents');
  S().setRole('clerk');
  check(!JSON.stringify(S()).match(/"Pay"/), 'still no Pay action after uploads');
}
