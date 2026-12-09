// Real-browser click-through of flows F1–F5 against `vite preview` (http://localhost:4173).
// Usage: npm run e2e (from the repo root), or: node e2e/e2e.mjs <screenshotDir> [chromePath]
import { mkdirSync } from 'node:fs';
import puppeteer from 'puppeteer-core';

const OUT = process.argv[2] ?? 'screenshots';
mkdirSync(OUT, { recursive: true });
const CHROME = process.argv[3] ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const BASE = process.env.BASE ?? 'http://localhost:4173/';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let failures = 0;
const check = (c, m) => {
  console.log(`${c ? '  ✓' : '  ✗'} ${m}`);
  if (!c) failures++;
};

const browser = await puppeteer.launch({ executablePath: CHROME, headless: 'new', args: ['--hide-scrollbars'] });
const page = await browser.newPage();
await page.setViewport({ width: 1440, height: 1000 });
const errors = [];
page.on('console', (m) => m.type() === 'error' && errors.push(m.text()));
page.on('pageerror', (e) => errors.push(String(e)));

const go = async (hash, wait = 700) => {
  await page.evaluate((h) => (window.location.hash = h), hash);
  await sleep(wait);
};
const shot = (name) => page.screenshot({ path: `${OUT}/${name}.png` });
const text = async () => ({ raw: await page.evaluate(() => document.body.innerText), includes(s) { return this.raw.toLowerCase().includes(s.toLowerCase()); } });
/** wait (up to `ms`) until the page text includes `s`: actions go to the backend, so results take a moment */
const waitText = async (s, ms = 5000) => {
  for (const end = Date.now() + ms; Date.now() < end; await sleep(150)) if ((await text()).includes(s)) return true;
  return (await text()).includes(s);
};
/** click the first visible <button> whose text includes `label` (optionally inside an element containing `within`),
 *  retrying for up to 4 s while it appears */
const click = async (label, within) => {
  let ok = false;
  for (const end = Date.now() + 4000; !ok && Date.now() < end; ) {
    ok = await tryClick(label, within);
    if (!ok) await sleep(150);
  }
  if (!ok) console.log(`    (could not click "${label}"${within ? ` within ${within}` : ''})`);
  return ok;
};
const tryClick = async (label, within) => {
  return page.evaluate(
    (label, within) => {
      const scope = within ? [...document.querySelectorAll('div,section,article,li')].filter((e) => e.innerText?.includes(within)).sort((a, b) => a.innerText.length - b.innerText.length) : [document.body];
      for (const root of scope) {
        const b = [...root.querySelectorAll('button')].find((x) => x.innerText.trim().includes(label) && !x.disabled && x.offsetParent !== null);
        if (b) {
          b.click();
          return true;
        }
      }
      return false;
    },
    label,
    within ?? null,
  );
};

// Start from freshly seeded backend data.
await fetch(`${BASE}api/v1/demo/reset`, { method: 'POST', headers: { 'X-User-Role': 'clerk' } });
await page.goto(BASE, { waitUntil: 'networkidle0' });
await sleep(1800);
await shot('01-dashboard');
check((await text()).includes('What needs your attention'), 'dashboard renders');
const donutPaths = await page.evaluate(() => document.querySelectorAll('.recharts-pie-sector path, .recharts-sector').length);
check(donutPaths >= 4, `donut sectors rendered (${donutPaths})`);
const areaPath = await page.evaluate(() => document.querySelector('.recharts-area-curve')?.getAttribute('d')?.length ?? 0);
check(areaPath > 20, 'resolved-per-day area chart rendered');

await go('#/queue', 700);
await click('Why?');
await sleep(300);
check(await waitText('Checked for duplicates'), 'queue card shows Why reasoning');
await go('#/', 600);
console.log('F1');
await click('Process new invoice');
await sleep(900);
await shot('02-f1-processing');
check(await waitText('Agent at work'), 'processing card visible');
await sleep(2600);
await shot('03-f1-done');
let t = await text();
check(t.includes('INV-2231') && t.includes('Auto-approved'), 'INV-2231 auto-approved in inbox');
await click('4x');

console.log('F2');
await go('#/invoice/INV-2207?edit=1', 1200);
await shot('04-f2-detail-edit');
await page.evaluate(() => {
  const ta = [...document.querySelectorAll('textarea')].find((x) => x.value.includes('Dear Jonas'));
  ta?.focus();
});
await page.keyboard.press('End');
await page.keyboard.type(' Thank you.');
await sleep(200);
check(await waitText('Edited by Priya'), 'draft shows "Edited by Priya"');
await click('Approve & Send');
await sleep(500);
check(await waitText('Awaiting reply'), 'INV-2207 awaiting reply');
await click('Open thread');
await sleep(600);
await click('Simulate reply');
await sleep(900);
await shot('05-f2-reply-processing');
await sleep(2400);
await shot('06-f2-reply-done');
await go('#/invoice/INV-2207', 800);
t = await text();
check(t.includes('Credit note CN-0912'), 'INV-2207 resolved with CN-0912');
await shot('07-f2-resolved');

console.log('F3');
await go('#/invoice/INV-2209', 800);
await click('Approve & Send');
await sleep(400);
await click('Open thread');
await sleep(500);
check(await waitText('Simulated mailbox for Sophie Martin'), 'Sophie simulated mailbox card');
await click('Simulate reply');
await sleep(3600);
await go('#/invoice/INV-2209', 800);
t = await text();
check(t.includes('GRN-5530') && t.includes('Matched'), 'INV-2209 matched with GRN-5530');
await shot('08-f3-matched');

console.log('F4');
await go('#/invoice/INV-2210', 900);
await shot('09-f4-duplicate');
check((await text()).includes('Side-by-side comparison'), 'duplicate comparison shown');
await click('Confirm duplicate');
await sleep(500);
check(await waitText('Rejected (duplicate)'), 'INV-2210 rejected as duplicate');

console.log('F5');
await go('#/queue', 800);
check((await text()).includes('Requires manager approval'), 'clerk sees "Requires manager approval"');
await page.select('aside select[aria-label="Viewing as"]', 'manager');
await sleep(600);
await shot('10-f5-manager-queue');
check((await text()).includes('Awaiting your approval'), 'pinned "Awaiting your approval"');
await click('Approve (manager)', 'Helios Industrial Supply');
await sleep(500);
await go('#/invoice/INV-2215', 800);
t = await text();
check(t.includes('Approved by manager') && t.includes('Daniel Weber (Manager)'), 'INV-2215 approved by manager, audit actor Daniel');

console.log('Settings / Reports / overlays');
await go('#/settings', 900);
await shot('11-settings');
await page.evaluate(() => document.querySelector('button[aria-label="Increase"]')?.click());
await sleep(600);
await shot('12-settings-reclassified');
check((await text()).includes('Rule changed: price tolerance'), 'rule change written to audit log');
check((await text()).includes('re-classified'), 'settings change shows re-classification toast');
await go('#/reports', 1500);
await shot('13-reports');
await go('#/communications', 800);
await shot('14-communications');
await go('#/', 1000);
await click('Demo guide');
await sleep(500);
await shot('15-demo-guide');
await page.keyboard.press('Escape');
await sleep(300);
await page.click('button[aria-label="Notifications"]');
await sleep(400);
await shot('16-notifications');
await page.keyboard.press('Escape');
await page.mouse.click(700, 500);
await page.type('header input', 'Acme');
await sleep(400);
await shot('17-search');
await page.keyboard.press('Enter');
await sleep(600);
check((await page.evaluate(() => location.hash)).startsWith('#/invoice/'), 'search Enter opens invoice detail');

await page.select('aside select[aria-label="Viewing as"]', 'clerk');
await go('#/queue', 700);
await click('Reject');
await sleep(300);
await page.type('textarea', 'Supplier already agreed the change by phone');
await click('Reject & move to manual review');
await sleep(400);
check(await waitText('Manual review'), 'reject moves item to manual review');
await go('#/settings', 600);
{
  // permissions.ts: clerk cannot open Settings; direct URL falls back to the Dashboard and the nav item is locked.
  const t = await text();
  const navLocked = await page.evaluate(() => [...document.querySelectorAll('aside button')].some((b) => b.innerText.trim() === 'Settings' && b.getAttribute('aria-disabled') === 'true'));
  check(t.includes('What needs your attention') && !t.includes('Rules & Settings') && navLocked, 'clerk blocked from settings (URL falls back to Dashboard, nav locked)');
}

console.log('Requester view');
await click('Reset demo');
await sleep(600);
await go('#/invoice/INV-2209', 800);
await click('Approve & Send');
await sleep(400);
await page.select('aside select[aria-label="Viewing as"]', 'requester');
await sleep(700);
let tr = await text();
check(tr.includes('Requester mailbox') && tr.includes('Nordic Office Supplies AB') && !tr.includes('Exception Queue'.toUpperCase() + 'X'), 'Sophie sees her mailbox with the INV-2209 request');
check(!(await page.$('header input')), 'search hidden in requester view');
await shot('20-requester-mailbox');
await click('Confirm delivery');
await sleep(3800);
tr = await text();
check(tr.includes('Accounts Payable has what it needs') || tr.includes('Nothing else needed from you'), 'requester reply processed');
await shot('21-requester-done');
await page.select('aside select[aria-label="Viewing as"]', 'clerk');
await go('#/invoice/INV-2209', 800);
tr = await text();
check(tr.includes('GRN-5530') && tr.includes('Sophie Martin (Requester)'), 'INV-2209 matched after Sophie confirmed; audit shows Sophie (Requester)');

console.log('Upload documents');
// Scenario S2: PO, then invoice (Missing GRN), then goods receipt → the waiting invoice is re-checked → Matched.
const addSample = async (file) => {
  await go('#/upload', 900);
  if (!(await page.$(`button[aria-label="Add ${file}"]`))) await click('Invoice first');
  await sleep(300);
  await page.evaluate((f) => document.querySelector(`button[aria-label="Add ${f}"]`)?.click(), file);
  await sleep(2200);
};
await go('#/upload', 900);
let tu = await text();
check(tu.includes('Drop files here') && tu.includes('DOC-0001') && tu.includes('Waiting for PO-8106'), 'upload page lists seeded documents (DOC-0001 waiting for PO-8106)');
await shot('22-upload');
await addSample('s2-helios-po-8102.pdf');
check((await page.evaluate(() => location.hash)).startsWith('#/upload/DOC-'), 'adding a sample opens its review screen');
check((await text()).includes('Read automatically'), 'review shows what was read automatically');
await click('Confirm purchase order');
await sleep(800);
await addSample('s2-helios-invoice-HIS-71002.pdf');
await shot('23-review-invoice');
await click('Confirm & run agent');
await sleep(4200);
const upInv = (await page.evaluate(() => location.hash)).split('/').pop();
check(/^INV-\d+$/.test(upInv) && (await text()).includes('Missing GRN'), `uploaded invoice ${upInv} → Missing GRN`);
await addSample('s2-helios-grn-8502.pdf');
await click('Confirm goods receipt');
await sleep(1200);
await go(`#/invoice/${upInv}`, 1000);
tu = await text();
check(/Auto-approved|Ready for approval/.test(tu.raw) && tu.includes('GRN-8502'), `goods receipt upload re-checks ${upInv} → matched`);
await shot('24-uploaded-invoice');

await page.setViewport({ width: 1280, height: 900 });
await go('#/invoice/INV-2219', 900);
await shot('18-detail-1280');
await go('#/', 1200);
await shot('19-dashboard-1280');

const pay = await page.evaluate(() => [...document.querySelectorAll('button')].some((b) => /^\s*pay\b/i.test(b.innerText)));
check(!pay, 'no Pay button anywhere');
check(errors.length === 0, `no console errors${errors.length ? `: ${errors.slice(0, 5).join(' | ')}` : ''}`);
await browser.close();
// Leave the backend database clean for the next demo.
await fetch(`${BASE}api/v1/demo/reset`, { method: 'POST', headers: { 'X-User-Role': 'clerk' } });
console.log(failures ? `${failures} FAILURE(S)` : 'E2E PASSED');
process.exit(failures ? 1 : 0);
