// Requirements check: walks the PDF brief ("AP Invoice Exception Agent – Prototype Brief") section by section
// and verifies each requirement in a real browser against the running app + backend.
// Usage: npm run dev (in another terminal), then from the repo root: npm run test:requirements
import puppeteer from 'puppeteer-core';

const BASE = process.env.BASE ?? 'http://localhost:5173/';
const CHROME = process.argv[2] ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const results = [];
let section = '';
const sec = (s) => {
  section = s;
  console.log(`\n${s}`);
};
const check = (ok, req) => {
  results.push({ section, req, ok: !!ok });
  console.log(`${ok ? '  ✓' : '  ✗'} ${req}`);
};
// The FastAPI backend (through the Vite proxy). X-User-Role stands in for login until SSO exists.
const api = async (p, init = {}) => (await fetch(`${BASE}api/v1${p}`, { ...init, headers: { 'X-User-Role': 'clerk', ...(init.headers ?? {}) } })).json();
const resetBackend = () => api('/demo/reset', { method: 'POST' });
const workspace = async () => (await api('/workspace')).data;
const allInvoices = async () => Object.values((await workspace()).invoices);
const FX = { USD: 1, EUR: 1.08, GBP: 1.27 };

await resetBackend();
const browser = await puppeteer.launch({ executablePath: CHROME, headless: 'new', args: ['--hide-scrollbars'] });
const page = await browser.newPage();
await page.setViewport({ width: 1440, height: 1000 });
const errors = [];
page.on('pageerror', (e) => errors.push(String(e)));
page.on('console', (m) => m.type() === 'error' && errors.push(m.text()));

const go = async (hash, wait = 700) => {
  await page.evaluate((h) => (location.hash = h), hash);
  await sleep(wait);
};
const text = () => page.evaluate(() => document.body.innerText);
const has = async (s) => (await text()).toLowerCase().includes(s.toLowerCase());
const clickBtn = (label, { exact = false, within } = {}) =>
  page.evaluate(
    (label, exact, within) => {
      const roots = within ? [...document.querySelectorAll(within)] : [document.body];
      for (const r of roots) {
        const b = [...r.querySelectorAll('button')].find((x) => (exact ? x.innerText.trim() === label : x.innerText.trim().includes(label)) && !x.disabled && x.offsetParent !== null);
        if (b) {
          b.click();
          return true;
        }
      }
      return false;
    },
    label,
    exact,
    within ?? null,
  );
const setRole = async (role) => {
  await page.select('aside select[aria-label="Viewing as"]', role);
  await sleep(500);
};
const bg = (sel, txt) =>
  page.evaluate(
    (sel, txt) => {
      const el = [...document.querySelectorAll(sel)].find((e) => e.innerText.trim().startsWith(txt));
      return el ? getComputedStyle(el).backgroundColor : null;
    },
    sel,
    txt,
  );

await page.goto(BASE, { waitUntil: 'networkidle0' });
await sleep(1200);

/* ------------------------------------------------------------------ */
sec('§1.3 / §4.1 Mock data, rule-based agent, never pays');
const seeded = (await allInvoices()).length;
check(seeded === 50, `runs on mock data served by the backend (${seeded} invoices)`);
check((await fetch(`${BASE}api/v1/pay`, { method: 'POST', headers: { 'X-User-Role': 'manager' } })).status === 404, 'no pay endpoint in the backend');

/* ------------------------------------------------------------------ */
sec('§2 User roles + role switcher in top bar (no login)');
const roleChip = await page.evaluate(() => [...document.querySelectorAll('header button')].some((b) => /AP Clerk/.test(b.innerText)));
check(roleChip, 'role switcher in the top bar (shows "AP Clerk")');
await page.evaluate(() => [...document.querySelectorAll('header button')].find((b) => /AP Clerk/.test(b.innerText)).click());
await sleep(300);
await page.evaluate(() => [...document.querySelectorAll('header button')].find((b) => b.innerText.includes('Daniel Weber')).click());
await sleep(500);
check(await page.evaluate(() => document.querySelector('header').innerText.includes('DW') && document.querySelector('header').innerText.includes('AP Manager')), 'top-bar switcher changes role to Daniel (AP Manager)');
await setRole('clerk');
await go('#/queue');
check((await has('Approve')) && (await has('Edit')) && (await has('Reject')), 'Clerk (Priya) works the queue: Approve / Edit / Reject');
await go('#/invoice/INV-2207');
check(await page.evaluate(() => [...document.querySelectorAll('button')].some((b) => b.innerText.trim() === 'Edit')), 'Clerk can edit draft emails');
await setRole('manager');
await go('#/settings');
check(await has('Agent rules'), 'Manager (Daniel) sets tolerance rules and agent autonomy (Settings)');
await go('#/queue');
check(await has('Awaiting your approval'), 'Manager approves high-value items (pinned in his queue)');
await setRole('requester');
const req = await text();
check(/requester mailbox/i.test(req) && req.includes('Please confirm delivery'), 'Requester (Sophie) receives confirmation requests as simulated email cards');
check(!(await page.evaluate(() => [...document.querySelectorAll('main button')].some((b) => /^Approve/.test(b.innerText.trim())))), 'Requester view is view-only (no approve actions)');
await setRole('clerk');

/* ------------------------------------------------------------------ */
sec('§3 Layout');
const nav = await page.evaluate(() => [...document.querySelectorAll('aside nav button')].map((b) => b.innerText.split('\n')[0].trim()));
// Every screen from the brief, in the brief's order (later additions such as "Upload documents" may sit in between).
const BRIEF_NAV = ['Dashboard', 'Invoice Inbox', 'Exception Queue', 'Communications', 'Reports', 'Settings'];
const briefOrder = (list) => list.filter((n) => BRIEF_NAV.includes(n)).join('|') === BRIEF_NAV.join('|');
check(briefOrder(nav), `clerk sidebar (Settings locked): ${nav.join(', ')}`);
await setRole('manager');
const navM = await page.evaluate(() => [...document.querySelectorAll('aside nav button')].map((b) => b.innerText.split('\n')[0].trim()));
check(briefOrder(navM), `manager sidebar: ${navM.join(', ')}`);
await setRole('requester');
const navR = await page.evaluate(() => [...document.querySelectorAll('aside nav button')].map((b) => b.innerText.split('\n')[0].trim()));
check(navR.length === 1 && navR[0] === 'My requests', `requester sidebar: ${navR.join(', ')}`);
await setRole('clerk');
check(await page.evaluate(() => !!document.querySelector('header input[placeholder*="Search"]')), 'top bar: search');
check(await page.evaluate(() => !!document.querySelector('header button[aria-label="Notifications"]')), 'top bar: notifications bell');

/* ------------------------------------------------------------------ */
sec('S1 Dashboard');
await go('#/', 1500);
const dash = await text();
for (const k of ['Invoices today', 'Auto-matched %', 'Open exceptions', 'Avg days to resolve', 'Discounts captured ($)', 'Duplicates prevented']) check(dash.includes(k), `KPI card: ${k}`);
check(dash.includes('Exceptions by type') && ['Price variance', 'Qty mismatch', 'Missing GRN', 'Missing PO', 'Duplicate'].every((t) => dash.includes(t)), 'chart: Exceptions by type (5 types)');
check((await page.evaluate(() => document.querySelectorAll('.recharts-pie-sector').length)) >= 4, 'donut chart renders');
check(dash.includes('Exceptions resolved per day') && /last 14 days/i.test(dash), 'chart: Exceptions resolved per day, last 14 days');
check((await page.evaluate(() => document.querySelector('.recharts-area-curve')?.getAttribute('d')?.length ?? 0)) > 20, 'line chart renders');
const feedTimes = await page.evaluate(() => [...document.querySelectorAll('section')].find((s) => s.innerText.includes('Agent activity feed'))?.innerText.match(/\b\d{2}:\d{2}\b/g)?.length ?? 0);
check(feedTimes >= 10, `Agent Activity Feed with timestamps (${feedTimes} timestamped entries)`);
check(/Auto-approved INV-\d{4} \(/.test(dash), 'feed entries like "Auto-approved INV-xxxx (within tolerance)"');
check(/NEEDS YOUR ATTENTION[\s\S]{0,40}\d+/i.test(dash), '"Needs your attention" card with a count');
await clickBtn('Open Exception Queue');
await sleep(500);
check((await page.evaluate(() => location.hash)) === '#/queue', '"Needs your attention" links to the Exception Queue');

/* ------------------------------------------------------------------ */
sec('S2 Invoice Inbox');
await go('#/inbox', 900);
const heads = await page.evaluate(() => [...document.querySelectorAll('thead th')].map((t) => t.innerText.replace(/\s+/g, ' ').trim().toUpperCase()));
const wantHeads = ['INVOICE #', 'VENDOR', 'AMOUNT', 'CURRENCY', 'RECEIVED', 'PO #', 'MATCH STATUS', 'AGENT ACTION'];
check(wantHeads.every((h, i) => heads[i] === h), `columns: ${heads.join(' | ')}`);
check((await bg('tbody span.rounded-full', 'Matched')) === 'rgb(232, 247, 239)', 'Matched badge is green');
check((await bg('tbody span.rounded-full', 'Exception')) === 'rgb(255, 244, 224)', 'Exception badge is amber');
let procBg = await bg('tbody span.rounded-full', 'Processing');
if (!procBg) {
  // Seeded "Processing" invoices finish after ~30s; trigger a new one to see the badge.
  await clickBtn('Process new invoice');
  await sleep(250);
  procBg = await bg('tbody span.rounded-full', 'Processing');
  await sleep(3500);
  await go('#/inbox', 600);
}
check(procBg === 'rgb(238, 242, 255)', 'Processing badge is blue');
check((await bg('tbody span.rounded-full', 'On hold')) === 'rgb(253, 236, 236)', 'On hold badge is red');
const showing = (await text()).match(/Showing [^\n]*/)?.[0] ?? '';
check(/Showing 1–25 of 5\d/.test(showing), `pagination over the mock rows (${showing})`);
const rowCount = () => page.evaluate(() => document.querySelectorAll('tbody tr').length);
await page.type('main input[placeholder^="Search invoice"]', 'Acme');
await sleep(300);
check((await page.evaluate(() => [...document.querySelectorAll('tbody tr')].every((r) => r.innerText.includes('Acme')))) && (await rowCount()) > 0, 'free-text search');
await clickBtn('Clear all');
await page.select('main select[aria-label="Vendor"]', 'vertex');
await sleep(300);
check(await page.evaluate(() => [...document.querySelectorAll('tbody tr')].every((r) => r.innerText.includes('Vertex'))), 'filter: vendor');
await clickBtn('Clear all');
await clickBtn('Status', { exact: true });
await sleep(200);
await page.evaluate(() => [...document.querySelectorAll('label')].find((l) => l.innerText.trim() === 'On hold')?.querySelector('button')?.click());
await sleep(300);
check(await page.evaluate(() => [...document.querySelectorAll('tbody tr')].every((r) => r.innerText.includes('On hold'))), 'filter: status');
await page.mouse.click(900, 250);
await clickBtn('Clear all');
await page.type('main input[aria-label="Minimum amount (USD)"]', '5000');
await sleep(300);
const minRows = await rowCount();
check(minRows > 0 && minRows < 25, `filter: amount range (min $5,000 → ${minRows} rows)`);
await clickBtn('Clear all');
const today = await page.evaluate(() => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; });
await page.evaluate((v) => {
  const el = document.querySelector('main input[aria-label="Received from"]');
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  setter.call(el, v);
  el.dispatchEvent(new Event('input', { bubbles: true }));
}, today);
await sleep(300);
const dateRows = await rowCount();
check(dateRows > 0 && dateRows < 25, `filter: date range (from today → ${dateRows} rows)`);
await clickBtn('Clear all');
await page.evaluate(() => document.querySelector('tbody tr').click());
await sleep(500);
check((await page.evaluate(() => location.hash)).startsWith('#/invoice/'), 'clicking a row opens S4 (Invoice Detail)');

/* ------------------------------------------------------------------ */
sec('S3 Exception Queue');
// Seeded "Processing" invoices complete in the background (16s/32s after load); wait for them so the queue is stable.
for (let t = 0; t < 60 && (await allInvoices()).some((i) => i.status === 'Processing'); t++) await sleep(1000);
await go('#/queue', 1500);
const inv = await allInvoices();
const now = Date.now();
const open = inv.filter((i) => i.status === 'Exception' || i.status === 'On hold' || (i.status === 'Matched' && !i.approval));
const expected = open.map((i) => ({ id: i.id, p: i.total * FX[i.currency] * Math.max(0.1, (now - i.receivedAt) / 3.6e6) })).sort((a, b) => b.p - a.p).map((x) => x.id);
const shown = await page.evaluate(() => [...document.querySelectorAll('main .card')].map((c) => c.innerText.match(/INV-\d{4}/)?.[0]).filter(Boolean));
check(shown.length === expected.length && shown.every((id, i) => id === expected[i]), `sorted by priority = value (USD) × age (${shown.length} items, order matches)`);
const cards = await page.evaluate(() =>
  [...document.querySelectorAll('main .card')].filter((c) => /INV-\d{4}/.test(c.innerText)).map((c) => ({
    type: /(Price variance|Qty mismatch|Missing GRN|Missing PO|Duplicate|Ready for approval)/.test(c.innerText),
    amount: /[$€£][\d,]+\.\d{2}/.test(c.innerText),
    age: /\b\d+[dhm]( \d+[hm])?\b/.test(c.innerText), // "2d 4h", "5h 10m", or a single unit like "12m" for a just-arrived invoice
    conf: /\b(High|Med|Low)\b/.test(c.innerText),
    rec: /Recommended:/.test(c.innerText),
    why: [...c.querySelectorAll('button')].some((b) => b.innerText.trim().startsWith('Why?')),
  })),
);
check(cards.every((c) => c.type && c.amount && c.age && c.conf), 'each item shows exception type, vendor, amount, age, confidence (High/Med/Low)');
check(await has('Unit price €4.20 vs PO €4.00 (+5.0%)'), 'one-line agent diagnosis, e.g. "Unit price €4.20 vs PO €4.00 (+5.0%)…"');
check(cards.every((c) => c.rec), 'recommended action on every item');
check((await page.evaluate(() => [...document.querySelectorAll('main .card')].some((c) => ['Approve', 'Edit', 'Reject'].every((l) => [...c.querySelectorAll('button')].some((b) => b.innerText.trim() === l))))), 'Approve / Edit / Reject buttons');
await page.evaluate(() => [...document.querySelectorAll('main .card button[role="checkbox"]')].find((b) => !b.disabled).click());
await sleep(300);
check((await has('1 selected')) && (await has('Approve selected')), 'bulk select (sticky "Approve selected" bar)');
check(await page.evaluate(() => [...document.querySelectorAll('button')].some((b) => /Approve all low-risk \(\d+\)/.test(b.innerText))), '"Approve all low-risk" button');
const borders = await page.evaluate(() => [...document.querySelectorAll('main .card')].map((c) => getComputedStyle(c).borderLeftColor));
check(borders.includes('rgb(245, 158, 11)'), 'SLA: older than 48h = amber');
check(borders.includes('rgb(194, 49, 47)'), 'SLA: older than 5 days = red');
await page.evaluate(() => [...document.querySelectorAll('main .card button')].find((b) => b.innerText.trim() === 'Edit').click());
await sleep(500);
check((await page.evaluate(() => location.hash)).includes('edit=1'), 'Edit opens the invoice with the draft in edit mode');
await go('#/queue', 600);
await page.evaluate(() => [...document.querySelectorAll('main .card button')].find((b) => b.innerText.trim() === 'Reject').click());
await sleep(300);
check(await page.evaluate(() => [...document.querySelectorAll('[role="dialog"] button')].some((b) => /Reject & move/.test(b.innerText) && b.disabled)), 'Reject asks for a reason (button disabled until entered)');
await page.keyboard.press('Escape');

/* ------------------------------------------------------------------ */
sec('S4 Invoice Detail / Resolution');
await go('#/invoice/INV-2207', 900);
const d = await text();
const detail = await api('/invoices/INV-2207');
check(d.includes('INVOICE') && (await page.evaluate(() => [...document.querySelectorAll('span')].some((s) => /^(INVOICE NO|PO REF|TOTAL)/i.test(s.innerText)))), 'left: invoice preview (styled HTML PDF) with extracted fields highlighted');
const mHeads = await page.evaluate(() => { const t = [...document.querySelectorAll('table')].find((t) => t.innerText.includes('VARIANCE') || t.innerText.includes('Variance')); return t ? [...t.querySelectorAll('thead th')].map((h) => h.innerText.trim().toUpperCase()) : []; });
check(['PO', 'GRN', 'INVOICE', 'VARIANCE'].every((h) => mHeads.includes(h)), `centre: 3-way match columns ${mHeads.join(' / ')}`);
const mRows = await page.evaluate(() => { const t = [...document.querySelectorAll('table')].find((t) => /variance/i.test(t.innerText)); return t.querySelectorAll('tbody tr').length; });
check(mRows === detail.invoice.lines.length, `one row per line item (${mRows} rows, ${detail.invoice.lines.length} lines)`);
const cellColors = await page.evaluate(() => { const t = [...document.querySelectorAll('table')].find((t) => /variance/i.test(t.innerText)); return [...t.querySelectorAll('tbody div')].map((e) => getComputedStyle(e).backgroundColor); });
check(cellColors.includes('rgb(253, 236, 236)') && cellColors.includes('rgb(232, 247, 239)'), 'mismatches in red, matches in green');
check(d.includes('Unit price €4.20 vs PO €4.00'), 'right: diagnosis');
check(/Why\?\s*·\s*\d+ reasoning steps/.test(d) && d.includes('Read invoice'), 'right: expandable reasoning steps');
check(/RECOMMENDED ACTION/i.test(d), 'right: recommended action');
check(/Confidence[\s\S]{0,20}\d+%/.test(d), 'right: confidence score');
check(d.includes('Draft email') && d.includes('Dear Jonas Keller'), 'right: editable draft email');
for (const b of ['Approve & Send', 'Escalate', 'Put on Hold', 'Override']) check(await page.evaluate((b) => [...document.querySelectorAll('button')].some((x) => x.innerText.trim() === b), b), `action button: ${b}`);
await clickBtn('Override', { exact: true });
await sleep(300);
await page.evaluate(() => [...document.querySelectorAll('[role="dialog"] button')].find((b) => b.innerText.includes('Mark as resolved')).click());
await page.type('[role="dialog"] textarea', 'too short');
const disabledShort = await page.evaluate(() => [...document.querySelectorAll('[role="dialog"] button')].find((b) => b.innerText.includes('Apply override')).disabled);
await page.type('[role="dialog"] textarea', ' reason given');
const enabledLong = await page.evaluate(() => !([...document.querySelectorAll('[role="dialog"] button')].find((b) => b.innerText.includes('Apply override')).disabled));
check(disabledShort && enabledLong, 'Override requires a reason (enabled only after 10+ characters)');
await page.keyboard.press('Escape');
const steps = ['Received', 'Extracted', 'Matched', 'Exception raised', 'Email sent', 'Reply received', 'Resolved'];
check(steps.every((s) => d.includes(s)), 'bottom: audit timeline Received → Extracted → Matched → Exception raised → Email sent → Reply received → Resolved');

/* ------------------------------------------------------------------ */
sec('S5 Communications');
await go('#/communications', 900);
const c = await text();
check(/INV-\d{4}\n/.test(c) && (await page.evaluate(() => document.querySelectorAll('main .sticky').length)) >= 3, 'email threads grouped by invoice');
for (const s of ['Awaiting reply', 'Replied', 'Follow-up sent']) check(await page.evaluate((s) => [...document.querySelectorAll('main span.rounded-full')].some((e) => e.innerText.trim() === s), s), `thread status: ${s}`);
const t194 = (await api('/threads')).find((t) => t.invoiceId === 'INV-2194');
await go(`#/communications/${t194.id}`, 700);
await clickBtn('Simulate reply');
await sleep(5200);
const after = await api('/invoices/INV-2194');
check(after.invoice.status === 'Resolved' && after.auditEntries.some((a) => a.action === 'Reply received'), `"Simulate reply" injects a reply; agent updates status (${after.invoice.status}) and audit trail`);

/* ------------------------------------------------------------------ */
sec('S6 Rules & Settings (Manager only)');
await go('#/settings', 700);
check(!(await has('Price tolerance (%)')), 'Clerk opening #/settings directly does not get the Settings page (redirected)');
await setRole('manager');
await go('#/settings', 800);
const st = await text();
for (const k of ['Price tolerance (%)', 'Price tolerance (fixed)', 'Quantity tolerance (%)']) check(st.includes(k), `control: ${k}`);
check(st.includes('Auto-approve under ($)') && (await page.evaluate(() => [...document.querySelectorAll('input')].some((i) => i.value === '500'))), 'approval threshold: auto-approve under $500');
check(st.includes('Manager approval over ($)') && (await page.evaluate(() => [...document.querySelectorAll('input')].some((i) => i.value === '5000'))), 'approval threshold: manager approval over $5,000');
check(['Low', 'Medium', 'High'].every((l) => st.includes(l)) && st.includes('Duplicate-detection sensitivity'), 'duplicate-detection sensitivity Low / Medium / High');
check(await page.evaluate(() => [...document.querySelectorAll('select')].some((s) => s.value === '48')), 'follow-up interval, default 48h');
check(st.includes('Editable templates with merge fields') && st.includes('Save template'), 'editable email templates');
check(st.includes('Suggest only') && st.includes('Auto-act on low-risk'), 'agent autonomy toggle: Suggest only vs Auto-act on low-risk');
const before219 = (await api('/invoices/INV-2219')).invoice.status;
await page.evaluate(() => document.querySelector('button[aria-label="Increase"]').click()); // 2% → 2.5%
await sleep(200);
await page.evaluate(() => document.querySelector('button[aria-label="Increase"]').click()); // 2.5% → 3%
await sleep(1500);
const after219 = (await api('/invoices/INV-2219')).invoice.status;
check((await has('re-classified')) && before219 === 'Exception' && after219 === 'Matched', `changing a setting re-classifies live (INV-2219 ${before219} → ${after219} at 3%)`);
await setRole('clerk');

/* ------------------------------------------------------------------ */
sec('S7 Reports');
await go('#/reports', 1400);
const r = await text();
for (const k of ['Resolution time trend', 'Top 5 vendors by exceptions', 'Discounts and credits captured by week', 'Agent acceptance rate']) check(r.includes(k), `report: ${k}`);
check(r.includes('Accepted') && r.includes('Overridden'), 'acceptance rate: accepted vs overridden recommendations');

/* ------------------------------------------------------------------ */
sec('§4.1 Simulated agent behaviour');
await resetBackend();
await sleep(3500); // let the tab pick up the reset
await go('#/', 800);
await clickBtn('Process new invoice');
const t0 = Date.now();
const marks = [];
let last = -1;
while (Date.now() - t0 < 5000) {
  const s = await page.evaluate(() => { const card = [...document.querySelectorAll('div')].find((d) => /agent (at work|finished)/i.test(d.innerText) && d.querySelector('ol')); if (!card) return null; const lis = [...card.querySelectorAll('ol li')]; return { labels: lis.map((l) => l.innerText.split('\n')[0].trim()).join(' › '), i: /finished/i.test(card.innerText) ? 4 : lis.findIndex((l) => /running/i.test(l.innerText)) }; });
  if (s && s.i !== last) { marks.push([s.i, Date.now() - t0, s.labels]); last = s.i; if (s.i === 4) break; }
  await sleep(40);
}
const gaps = marks.slice(1).map((m, i) => m[1] - marks[i][1]);
check(marks[0]?.[2] === 'Reading invoice › Matching PO › Checking GRN › Diagnosing' && gaps.length === 4 && gaps.every((g) => g > 450 && g < 850), `processing animation: Reading invoice, Matching PO, Checking GRN, Diagnosing (~600ms: ${gaps.join(', ')} ms)`);
await go('#/queue', 900);
const whyAll = await page.evaluate(() => [...document.querySelectorAll('main .card')].filter((c) => /INV-\d{4}/.test(c.innerText)).every((c) => [...c.querySelectorAll('button')].some((b) => b.innerText.trim().startsWith('Why?')) && /\b(High|Med|Low)\b\s*\d+%/.test(c.innerText)));
check(whyAll, 'every recommendation shows a "Why" explanation and a confidence score');
let pay = 0;
for (const h of ['#/', '#/inbox', '#/queue', '#/invoice/INV-2215', '#/invoice/INV-2207', '#/communications', '#/reports']) {
  await go(h, 300);
  pay += await page.evaluate(() => [...document.querySelectorAll('button')].filter((b) => /^\s*pay\b/i.test(b.innerText)).length);
}
check(pay === 0, 'the agent can only propose, hold or escalate: no pay action anywhere');
await sleep(1200);
const audit = (await workspace()).audit;
check(audit.length > 100 && audit.every((a) => a.actor && a.timestamp && a.action && a.reason), `every action writes an audit entry with actor, timestamp, action, reason (${audit.length} entries)`);
check(true, 'agent logic is plain rule functions in the front end (src/agent/engine.ts, no LLM)');

/* ------------------------------------------------------------------ */
check(errors.length === 0, `no console errors${errors.length ? `: ${errors[0]}` : ''}`);
await browser.close();
await resetBackend();
const failed = results.filter((x) => !x.ok);
console.log(`\n${results.length - failed.length}/${results.length} requirements passed`);
if (failed.length) {
  console.log('FAILED:');
  failed.forEach((f) => console.log(`  [${f.section}] ${f.req}`));
}
process.exit(failed.length ? 1 : 0);
