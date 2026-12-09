/**
 * End-to-end smoke test: a real browser against a running frontend + backend (FastAPI), signing in as real users.
 *   cd backend && uvicorn app.main:app --port 4000        (demo accounts are seeded on first start)
 *   cd frontend && npm run dev                            (prints its URL)
 *   BASE=http://localhost:5173/ npm run e2e:smoke
 * Env: BASE (frontend URL), API (backend URL, default http://localhost:4000), CHROME (path to Chrome).
 * It resets the demo workspace first. Exits non-zero if any check fails.
 * (Pages never reach "network idle" once signed in: the live-updates stream stays open, so it waits on domcontentloaded.)
 */
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import puppeteer from 'puppeteer-core';

const BASE = (process.env.BASE ?? 'http://localhost:5173/').replace(/\/$/, '');
const API = (process.env.API ?? 'http://localhost:4000').replace(/\/$/, '') + '/api';
const CHROME = process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const ACCOUNTS = {
  clerk: ['priya.sharma@northwind-mfg.com', 'Clerk@123'],
  manager: ['daniel.weber@northwind-mfg.com', 'Manager@123'],
  buyer: ['sophie.martin@northwind-mfg.com', 'Buyer@123'],
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const results = [];
const check = (name, ok, extra = '') => {
  results.push(ok);
  console.log(`${ok ? '  ✓' : '  ✗'} ${name}${extra ? ` (${extra})` : ''}`);
};
const call = async (token, path, init = {}) => {
  const res = await fetch(API + path, { ...init, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}`, ...(init.headers ?? {}) } });
  return res.json().catch(() => ({}));
};
const statusOf = async (token, path, init = {}) =>
  (await fetch(API + path, { ...init, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}`, ...(init.headers ?? {}) } })).status;
const apiLogin = async (who) =>
  (
    await (
      await fetch(`${API}/v1/sessions`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email: ACCOUNTS[who][0], password: ACCOUNTS[who][1] }) })
    ).json()
  ).token;

/** A one-page PDF with a text layer (no libraries needed). */
function textPdf(lines) {
  const esc = (t) => t.replace(/[\\()]/g, '\\$&');
  const content = `BT /F1 11 Tf 50 750 Td 14 TL ${lines.map((l) => `(${esc(l)}) Tj T*`).join(' ')} ET`;
  const objs = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
    `<< /Length ${content.length} >>\nstream\n${content}\nendstream`,
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
  ];
  let out = '%PDF-1.4\n';
  const offs = [];
  objs.forEach((o, i) => {
    offs.push(out.length);
    out += `${i + 1} 0 obj\n${o}\nendobj\n`;
  });
  const x = out.length;
  out += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n${offs.map((o) => `${String(o).padStart(10, '0')} 00000 n \n`).join('')}trailer\n<< /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${x}\n%%EOF`;
  return Buffer.from(out, 'latin1');
}

const browser = await puppeteer.launch({ executablePath: CHROME, headless: 'new' });
const page = await browser.newPage();
const httpErrors = [];
page.on('response', (r) => {
  if (r.url().includes('/api/') && r.status() >= 400) httpErrors.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`);
});
const text = () => page.evaluate(() => document.body.innerText);
const clickButton = (re) =>
  page.evaluate(
    (src) => {
      const el = [...document.querySelectorAll('button')].find((b) => new RegExp(src, 'i').test(b.innerText.trim()) && !b.disabled);
      if (el) el.click();
      return !!el;
    },
    re.source,
  );
async function signIn(who, ready) {
  await page.goto(BASE + '/', { waitUntil: 'domcontentloaded' });
  await page.evaluate(() => localStorage.clear());
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.type('input[type=email]', ACCOUNTS[who][0]);
  await page.type('input[type=password]', ACCOUNTS[who][1]);
  await page.click('button[type=submit]');
  await page.waitForFunction((t) => document.body.innerText.includes(t), { timeout: 15000 }, ready);
  await sleep(2500);
}

try {
  console.log('Sign in and roles');
  await signIn('clerk', 'Dashboard');
  check('clerk signs in and sees the dashboard', (await text()).includes('Dashboard'));
  const clerk = await apiLogin('clerk');
  const manager = await apiLogin('manager');
  const buyer = await apiLogin('buyer');
  await call(clerk, '/v1/workspace/resets', { method: 'POST' });
  check('a requester cannot read invoices through the API', (await statusOf(buyer, '/v1/invoices')) === 403);
  check('a clerk cannot change rules', (await statusOf(clerk, '/v1/settings', { method: 'PUT', body: JSON.stringify({ priceTolPct: 9 }) })) === 403);

  console.log('Clerk sends a request (the email goes out through the mail provider)');
  await page.goto(`${BASE}/#/invoice/INV-2209`, { waitUntil: 'domcontentloaded' });
  await page.reload({ waitUntil: 'domcontentloaded' });
  await sleep(2500);
  check('clicks Approve & Send', await clickButton(/^approve/));
  await sleep(2500);
  let ws = await call(clerk, '/v1/workspace');
  const th = ws.data.threads.find((t) => t.invoiceId === 'INV-2209' && t.status !== 'Closed');
  check('thread is awaiting a reply and the email was delivered', th?.status === 'Awaiting reply' && th.messages.at(-1).delivery?.status === 'sent');
  check('the audit trail names the clerk', ws.data.audit.some((a) => a.invoiceId === 'INV-2209' && a.actor === 'Priya Sharma' && /Email sent/.test(a.action)));

  console.log('Requester answers inside the app');
  await signIn('buyer', 'INV-2209');
  await page.type('textarea[aria-label=Reply]', 'Yes, everything arrived in good condition.');
  check('clicks Confirm delivery', await clickButton(/^confirm delivery$/));
  await sleep(9000);
  ws = await call(clerk, '/v1/workspace');
  const inv = ws.data.invoices['INV-2209'];
  check('the invoice re-matched and was approved by the agent', inv.status === 'Matched' && inv.approval === 'auto');
  check('a goods receipt was posted', !!ws.data.grns[inv.poNo]?.postedBy?.includes('Sophie Martin'));

  console.log('Document upload, review and confirm');
  const po = Object.values(ws.data.pos).find((p) => ws.data.grns[p.no] && p.no !== inv.poNo);
  const vendor = ws.data.vendors[po.vendorId];
  const lines = po.lines.map((l) => [l.description, ws.data.grns[po.no].lines.find((g) => g.description === l.description).qtyReceived, l.unitPrice]);
  const total = lines.reduce((s, [, q, u]) => s + q * u, 0);
  const pdf = textPdf([
    'Tax Invoice',
    vendor.name,
    'Invoice No: E2E-1',
    'Invoice Date: 2026-03-05',
    po.no,
    'Description  Qty  Unit  Amount',
    ...lines.map(([d, q, u]) => `${d}  ${q}  ${u.toFixed(2)}  ${(q * u).toFixed(2)}`),
    `Total Due: $${total.toFixed(2)}`,
  ]);
  const file = join(mkdtempSync(join(tmpdir(), 'e2e-')), 'e2e-invoice.pdf');
  writeFileSync(file, pdf);
  await signIn('clerk', 'Dashboard');
  await page.goto(`${BASE}/#/upload`, { waitUntil: 'domcontentloaded' });
  await sleep(800);
  await (await page.$('input[type=file]')).uploadFile(file);
  await sleep(3500);
  ws = await call(clerk, '/v1/workspace');
  const doc = ws.data.documents.find((d) => d.extraction.fields.number === 'E2E-1');
  check('the PDF was read (invoice number found) and is waiting for review', doc?.status === 'needs_review');
  check('clicks Confirm & run agent', await clickButton(/^confirm/));
  await sleep(3500);
  ws = await call(clerk, '/v1/workspace');
  const created = Object.values(ws.data.invoices).find((i) => i.vendorRef === 'E2E-1');
  check('an invoice was created, linked and matched', !!created && created.poNo === po.no && created.status === 'Matched', created ? `${created.id} ${created.status}` : 'none');

  console.log('Live updates');
  await page.evaluate(() => { location.hash = "#/queue"; }); // same document: no navigation, so no detached frames
  await sleep(2000);
  const t0 = Date.now();
  await call(manager, '/v1/invoices/INV-2204/actions', { method: 'POST', body: JSON.stringify({ action: 'hold', reason: 'e2e' }) });
  let seen = false;
  for (let i = 0; i < 24 && !seen; i++) {
    await sleep(250);
    seen = (await text()).includes('Held by Daniel');
  }
  check("a manager's change shows up in the clerk's open queue without a reload", seen, seen ? `${Date.now() - t0} ms` : '');

  check('no HTTP errors in the browser', httpErrors.length === 0, httpErrors.join(', '));
} catch (e) {
  check(`unexpected error: ${e.message}`, false);
} finally {
  await browser.close();
}
const failed = results.filter((r) => !r).length;
console.log(failed ? `\n${failed} of ${results.length} checks FAILED` : `\nall ${results.length} checks passed`);
process.exit(failed ? 1 : 0);
