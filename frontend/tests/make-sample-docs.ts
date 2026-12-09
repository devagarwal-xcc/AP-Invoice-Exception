/**
 * Generates the sample documents in backend/app/seed/sample-docs/ from support/sampleDocs.ts.
 *   npm run samples
 *
 * PDFs are written by hand (no PDF library): one page, standard fonts, FlateDecode content stream.
 * That gives real, text-based PDFs the backend extractor (frontend/tests/support/extract.ts) can read.
 * PNG "scans" are rendered with the installed Chrome via puppeteer-core: images the prototype cannot read.
 */
import { deflateSync } from 'node:zlib';
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';
import { SAMPLE_FILES, type SampleDocSpec } from './support/sampleDocs';

const OUT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'backend', 'app', 'seed', 'sample-docs');
const CHROME = process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';

const BUYER = ['Northwind Manufacturing Inc.', 'Accounts Payable', '1200 Harbor Road, Detroit, MI 48226', 'ap@northwind-mfg.com'];

/* ------------------------------ tiny PDF writer ------------------------------ */
type Font = 'R' | 'B' | 'M' | 'MB';
interface Txt { x: number; y: number; size: number; font: Font; text: string; rgb?: [number, number, number] }
interface Rule { x1: number; y1: number; x2: number; y2: number; w?: number; gray?: number }
interface Fill { x: number; y: number; w: number; h: number; rgb: [number, number, number] }

const esc = (s: string) => s.replace(/\\/g, '\\\\').replace(/\(/g, '\\(').replace(/\)/g, '\\)');

function buildPdf(texts: Txt[], rules: Rule[], fills: Fill[], title: string): Buffer {
  const ops: string[] = [];
  for (const f of fills) ops.push(`${f.rgb.join(' ')} rg ${f.x} ${f.y} ${f.w} ${f.h} re f`);
  for (const r of rules) ops.push(`${r.gray ?? 0.8} G ${r.w ?? 0.6} w ${r.x1} ${r.y1} m ${r.x2} ${r.y2} l S`);
  for (const t of texts) ops.push(`BT /${t.font} ${t.size} Tf ${(t.rgb ?? [0.05, 0.06, 0.08]).join(' ')} rg 1 0 0 1 ${t.x} ${t.y} Tm (${esc(t.text)}) Tj ET`);
  const content = deflateSync(Buffer.from(ops.join('\n'), 'latin1'));

  const fonts: Record<Font, string> = { R: 'Helvetica', B: 'Helvetica-Bold', M: 'Courier', MB: 'Courier-Bold' };
  const objs: Buffer[] = [
    Buffer.from('<< /Type /Catalog /Pages 2 0 R >>'),
    Buffer.from('<< /Type /Pages /Kids [3 0 R] /Count 1 >>'),
    Buffer.from('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /R 5 0 R /B 6 0 R /M 7 0 R /MB 8 0 R >> >> /Contents 4 0 R >>'),
    Buffer.concat([Buffer.from(`<< /Length ${content.length} /Filter /FlateDecode >>\nstream\n`), content, Buffer.from('\nendstream')]),
    ...(['R', 'B', 'M', 'MB'] as Font[]).map((f) => Buffer.from(`<< /Type /Font /Subtype /Type1 /BaseFont /${fonts[f]} /Encoding /WinAnsiEncoding >>`)),
    Buffer.from(`<< /Title (${esc(title)}) /Producer (Northwind sample generator) >>`),
  ];
  const parts: Buffer[] = [Buffer.from('%PDF-1.4\n%\xE2\xE3\xCF\xD3\n', 'latin1')];
  const offsets: number[] = [];
  let len = parts[0].length;
  objs.forEach((o, i) => {
    offsets.push(len);
    const b = Buffer.concat([Buffer.from(`${i + 1} 0 obj\n`), o, Buffer.from('\nendobj\n')]);
    parts.push(b);
    len += b.length;
  });
  const xref = [`xref\n0 ${objs.length + 1}\n`, '0000000000 65535 f \n', ...offsets.map((o) => `${String(o).padStart(10, '0')} 00000 n \n`)].join('');
  parts.push(Buffer.from(`${xref}trailer\n<< /Size ${objs.length + 1} /Root 1 0 R /Info ${objs.length} 0 R >>\nstartxref\n${len}\n%%EOF\n`));
  return Buffer.concat(parts);
}

/* ------------------------------ layouts ------------------------------ */
const money = (n: number) => n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const qty = (n: number) => n.toLocaleString('en-US');
const BLUE: [number, number, number] = [0.18, 0.36, 0.92];
const GREY: [number, number, number] = [0.42, 0.44, 0.5];

function docPdf(d: SampleDocSpec): Buffer {
  const T: Txt[] = [];
  const R: Rule[] = [];
  const F: Fill[] = [];
  const add = (x: number, y: number, text: string, font: Font = 'R', size = 9.5, rgb?: [number, number, number]) => T.push({ x, y, text, font, size, rgb });
  const kv = (label: string, value: string) => `${label.padEnd(15)}${value}`;
  const issuedByBuyer = d.type !== 'invoice';
  const title = d.type === 'invoice' ? 'INVOICE' : d.type === 'po' ? 'PURCHASE ORDER' : 'GOODS RECEIPT NOTE';

  // Header: the issuer's name is always the first line of text (the extractor relies on it for invoices).
  const issuer = issuedByBuyer ? { name: BUYER[0], address: BUYER.slice(2, 3), email: BUYER[3] } : d.supplier;
  add(50, 792, issuer.name, 'B', 17);
  issuer.address.forEach((l, i) => add(50, 776 - i * 12, l, 'R', 9, GREY));
  add(50, 776 - issuer.address.length * 12, issuer.email, 'R', 9, GREY);
  add(d.type === 'grn' ? 365 : d.type === 'po' ? 380 : 440, 792, title, 'B', d.type === 'invoice' ? 22 : 17, BLUE);
  R.push({ x1: 50, y1: 735, x2: 545, y2: 735, w: 1.2, gray: 0.15 });

  // Key fields
  const keys: [string, string][] = [];
  if (d.type === 'invoice') {
    keys.push(['Invoice No:', d.number], ['Invoice Date:', d.date]);
    if (d.poNo) keys.push(['PO Number:', d.poNo]);
    keys.push(['Currency:', d.currency], ['Payment Terms:', d.terms ?? 'Net 30'], ['Tax Rate:', `${d.taxRate ?? 0}%`]);
  } else if (d.type === 'po') {
    keys.push(['PO Number:', d.number], ['PO Date:', d.date], ['Requester:', d.requester ?? ''], ['Currency:', d.currency]);
  } else {
    keys.push(['GRN No:', d.number], ['PO Number:', d.poNo ?? ''], ['Received Date:', d.date], ['Received By:', d.receivedBy ?? '']);
  }
  keys.forEach(([k, v], i) => add(320, 712 - i * 14, kv(k, v), 'M', 9.5));

  // Counterparty block
  if (d.type === 'invoice') {
    add(50, 712, 'Bill To:', 'B', 9.5);
    BUYER.forEach((l, i) => add(50, 698 - i * 12, l, i === 0 ? 'B' : 'R', 9.5, i === 0 ? undefined : GREY));
  } else {
    add(50, 712, kv('Supplier:', d.supplier.name), 'M', 9.5);
    d.supplier.address.forEach((l, i) => add(50, 698 - i * 12, l, 'R', 9, GREY));
  }

  // Line table (Courier so the columns line up and split on 2+ spaces)
  let y = 610;
  F.push({ x: 50, y: y - 5, w: 495, h: 18, rgb: [0.95, 0.95, 0.97] });
  const head = d.type === 'grn' ? `${'Description'.padEnd(46)}${'Qty Ordered'.padStart(14)}${'Qty Received'.padStart(16)}` : `${'Description'.padEnd(42)}${'Qty'.padStart(8)}${'Unit Price'.padStart(14)}${'Amount'.padStart(14)}`;
  add(56, y, head, 'MB', 9);
  y -= 22;
  let subtotal = 0;
  for (const [desc, a, b] of d.lines) {
    if (d.type === 'grn') add(56, y, `${desc.padEnd(46)}${qty(a).padStart(14)}${qty(b).padStart(16)}`, 'M', 9);
    else {
      subtotal += a * b;
      add(56, y, `${desc.padEnd(42)}${qty(a).padStart(8)}${money(b).padStart(14)}${money(a * b).padStart(14)}`, 'M', 9);
    }
    R.push({ x1: 50, y1: y - 6, x2: 545, y2: y - 6, w: 0.4, gray: 0.88 });
    y -= 20;
  }
  y -= 10;
  if (d.type === 'invoice') {
    const tax = Math.round(subtotal * (d.taxRate ?? 0)) / 100;
    const total = Math.round((subtotal + tax) * 100) / 100;
    add(340, y, `${'Subtotal:'.padEnd(12)}${money(subtotal).padStart(16)}`, 'M', 9.5);
    add(340, y - 15, `${'Tax:'.padEnd(12)}${money(tax).padStart(16)}`, 'M', 9.5);
    R.push({ x1: 340, y1: y - 22, x2: 545, y2: y - 22, w: 0.8, gray: 0.3 });
    add(340, y - 36, `${'Total:'.padEnd(12)}${`${d.currency} ${money(total)}`.padStart(16)}`, 'MB', 10);
    add(50, 130, `Please quote invoice number ${d.number} with your payment.`, 'R', 8.5, GREY);
    add(50, 118, `Questions about this invoice: ${d.supplier.email}`, 'R', 8.5, GREY);
  } else if (d.type === 'po') {
    add(340, y, `${'Total:'.padEnd(12)}${`${d.currency} ${money(subtotal)}`.padStart(16)}`, 'MB', 10);
    add(50, 130, `Please quote ${d.number} on your invoice and delivery note. Deliver to: Receiving, 1200 Harbor Road, Detroit.`, 'R', 8.5, GREY);
    add(50, 118, 'Approved by Procurement, Northwind Manufacturing Inc.', 'R', 8.5, GREY);
  } else {
    if (d.note) add(50, y, `Note: ${d.note}`, 'R', 9);
    add(50, 130, 'Goods checked and counted on arrival. Damaged or missing items are noted above.', 'R', 8.5, GREY);
    add(50, 118, 'Checked by: ______________________', 'R', 8.5, GREY);
  }
  return buildPdf(T, R, F, `${title} ${d.number}`);
}

/** HTML used for the "scanned" PNG (rendered by Chrome, then saved as an image). */
function scanHtml(d: SampleDocSpec): string {
  const rows = d.lines.map(([desc, a, b]) => `<tr><td>${desc}</td><td class="r">${qty(a)}</td><td class="r">${money(b)}</td><td class="r">${money(a * b)}</td></tr>`).join('');
  const subtotal = d.lines.reduce((s, [, a, b]) => s + a * b, 0);
  const tax = Math.round(subtotal * (d.taxRate ?? 0)) / 100;
  return `<!doctype html><html><head><style>
  body{margin:0;background:#cfcfc9;font-family:Arial,Helvetica,sans-serif}
  .p{width:760px;height:1000px;margin:30px;background:#f6f4ec;padding:46px 52px;box-sizing:border-box;transform:rotate(-0.8deg);filter:blur(0.45px) contrast(0.92);box-shadow:0 2px 8px rgba(0,0,0,.25);color:#222;position:relative}
  .p:after{content:'';position:absolute;inset:0;background:repeating-linear-gradient(0deg,rgba(0,0,0,.018) 0 2px,transparent 2px 4px)}
  h1{margin:0;font-size:24px} .t{position:absolute;right:52px;top:46px;font-size:30px;font-weight:bold;color:#2a4fc4}
  .g{color:#666;font-size:13px;line-height:1.5} .k{margin-top:30px;font-family:'Courier New',monospace;font-size:14px;line-height:1.7}
  table{width:100%;border-collapse:collapse;margin-top:34px;font-size:14px} th{background:#e7e5dc;text-align:left;padding:7px} td{padding:8px 7px;border-bottom:1px solid #ddd9cc} .r{text-align:right}
  .tot{margin-top:24px;margin-left:auto;width:300px;font-family:'Courier New',monospace;font-size:14px;line-height:1.8}
  .stamp{position:absolute;right:90px;bottom:170px;border:3px solid rgba(190,40,40,.55);color:rgba(190,40,40,.6);font-weight:bold;padding:6px 14px;transform:rotate(-12deg);font-size:18px}
  </style></head><body><div class="p">
  <h1>${d.supplier.name}</h1><div class="g">${d.supplier.address.join('<br>')}<br>${d.supplier.email}</div><div class="t">INVOICE</div>
  <div class="k">Invoice No: ${d.number}<br>Invoice Date: ${d.date}<br>${d.poNo ? `PO Number: ${d.poNo}<br>` : ''}Currency: ${d.currency}<br>Payment Terms: ${d.terms}<br>Tax Rate: ${d.taxRate}%</div>
  <div class="g" style="margin-top:22px"><b style="color:#222">Bill To:</b><br>${BUYER.join('<br>')}</div>
  <table><tr><th>Description</th><th class="r">Qty</th><th class="r">Unit Price</th><th class="r">Amount</th></tr>${rows}</table>
  <div class="tot">Subtotal: ${money(subtotal)}<br>Tax: ${money(tax)}<br><b>Total: ${d.currency} ${money(subtotal + tax)}</b></div>
  <div class="stamp">RECEIVED 06 DEC 2026</div>
  </div></body></html>`;
}

async function main() {
  mkdirSync(OUT, { recursive: true });
  const pngs = SAMPLE_FILES.filter((f) => f.format === 'png');
  for (const f of SAMPLE_FILES.filter((x) => x.format === 'pdf')) {
    writeFileSync(join(OUT, f.file), docPdf(f));
    console.log(`  wrote ${f.file}`);
  }
  if (pngs.length) {
    const browser = await puppeteer.launch({ executablePath: CHROME, headless: true });
    const page = await browser.newPage();
    await page.setViewport({ width: 820, height: 1060, deviceScaleFactor: 1 });
    for (const f of pngs) {
      await page.setContent(scanHtml(f));
      await page.screenshot({ path: join(OUT, f.file) as `${string}.png`, clip: { x: 0, y: 0, width: 820, height: 1060 } });
      console.log(`  wrote ${f.file}`);
    }
    await browser.close();
  }
  console.log(`${SAMPLE_FILES.length} sample documents in ${OUT}`);
}
main();
