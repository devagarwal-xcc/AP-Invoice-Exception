/**
 * SEED BUILDER (TypeScript reference). Turns the mock data in mockData.ts into the initial state, running the same
 * agent rules as the client so seeded history and live actions agree. The backend's seed is its Python port
 * (backend/app/seed/build.py, kept identical by npm run parity:export + pytest); this one feeds the store-level tests.
 */
import type { AppData } from '../../src/store/state';
import type { GRN, Invoice, PO, Thread, Message } from '../../src/types';
import { INVOICE_SPECS, NEW_INVOICE_TEMPLATES, VENDORS, VENDOR_META } from './mockData';
import { buildLines, netDays, totals } from '../../src/store/invoiceMath';
import { defaultSettings } from '../../src/data/templates';
import { AP_MAILBOX, PEOPLE, USERS } from '../../src/data/people';
import { DAY, HOUR, fmtMoney } from '../../src/agent/format';
import { AGENT, addFeed, logAudit, notify, requesterActor, runAgent, supplierActor, uid, userActor } from '../../src/store/ops';
import { computeKpis } from '../../src/store/selectors';
import { readFileSync, statSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { extractDocument } from './extract';
import type { DocRecord } from '../../src/types';

/** Sample documents (backend/app/seed/sample-docs), served by the backend at /api/v1/samples and used by the seeded uploads. */
export const SAMPLE_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', 'backend', 'app', 'seed', 'sample-docs');

/** A seeded upload: the sample file, read by the real extractor. */
function seedDoc(s: AppData, file: string, uploadedAt: number, by: string, source: string, rest: Partial<DocRecord>): DocRecord {
  const path = join(SAMPLE_DIR, file);
  const buf = readFileSync(path);
  const mime = file.endsWith('.pdf') ? 'application/pdf' : 'image/png';
  const doc: DocRecord = {
    id: `DOC-${String(s.counters.doc++).padStart(4, '0')}`,
    type: 'invoice',
    fileId: `sample:${file}`,
    fileName: file,
    mime,
    size: statSync(path).size,
    source,
    uploadedBy: by,
    uploadedAt,
    status: 'needs_review',
    extraction: extractDocument(buf, mime, file),
    ...rest,
  };
  s.documents.push(doc);
  return doc;
}

const MIN = 60_000;

function refFor(prefix: string, n: number) {
  return `${prefix}${(40000 + ((n * 7919) % 9000)).toString()}`;
}

export function buildInitialState(now: number = Date.now()): AppData {
  const settings = defaultSettings();
  const s: AppData = {
    epoch: 0,
    vendors: Object.fromEntries(VENDORS.map((v) => [v.id, v])),
    catalog: { vendorMeta: VENDOR_META, newInvoiceTemplates: NEW_INVOICE_TEMPLATES },
    invoices: {},
    pos: {},
    grns: {},
    threads: [],
    documents: [],
    audit: [],
    feed: [],
    notifications: [],
    toasts: [],
    settings,
    role: 'clerk',
    speed: 1,
    processing: null,
    replyProcessing: null,
    history: {
      resolvedPerDayBase: [7, 9, 6, 10, 8, 4, 3, 11, 9, 12, 10, 13, 11, 6],
      weeklyResolutionDays: [4.6, 4.3, 4.1, 3.8, 3.2, 2.9, 2.5, 2.2],
      weeklySavings: [
        { discounts: 1240, credits: 310 },
        { discounts: 1385, credits: 0 },
        { discounts: 1510, credits: 455 },
        { discounts: 1620, credits: 220 },
        { discounts: 1945, credits: 610 },
        { discounts: 2110, credits: 380 },
        { discounts: 2290, credits: 725 },
        { discounts: 0, credits: 0 },
      ],
      vendorExceptionBase: { acme: 9, meridian: 11, atlas: 7, kestrel: 6, blueharbor: 5, orion: 6, vertex: 4, helios: 3, summit: 3, nordic: 2, brightline: 2, pinecrest: 3 },
      resolvedBase: { n: 46, totalDays: 46 * 2.4 },
    },
    yesterday: { autoMatchedPct: 0, openExceptions: 0, avgDays: 0, duplicates: 0 },
    counters: { invoice: 2231, po: 7791, grn: 5530, cn: 913, newTpl: 0, doc: 1 },
  };

  // --- POs and GRNs --------------------------------------------------------
  const grnCount = INVOICE_SPECS.filter((sp) => !sp.noPO && !sp.noGRN && !sp.samePOas).length;
  let grnNo = 5530 - grnCount;
  let poNo = 7741;
  const poOf: Record<number, string> = {};

  for (const sp of INVOICE_SPECS) {
    if (sp.noPO) continue;
    if (sp.samePOas) {
      poOf[sp.n] = poOf[sp.samePOas];
      continue;
    }
    const receivedAt = now - sp.h * HOUR;
    const meta = VENDOR_META[sp.v];
    const po: PO = {
      no: `PO-${poNo++}`,
      vendorId: sp.v,
      requester: sp.req ?? meta.requester,
      createdAt: receivedAt - 14 * DAY,
      lines: sp.lines.map((l) => ({ description: l[0], qty: l[1], unitPrice: l[3] ?? l[2] })),
    };
    s.pos[po.no] = po;
    poOf[sp.n] = po.no;
    if (!sp.noGRN) {
      const grn: GRN = {
        no: `GRN-${grnNo++}`,
        poNo: po.no,
        receivedAt: receivedAt - 20 * HOUR,
        postedBy: 'Warehouse (SAP MIGO)',
        lines: sp.lines.map((l) => ({ description: l[0], qtyReceived: l[4] ?? l[1] })),
      };
      s.grns[po.no] = grn;
    }
  }

  // --- Invoices --------------------------------------------------------------
  const invDateOf: Record<number, number> = {};
  for (const sp of INVOICE_SPECS) {
    const v = s.vendors[sp.v];
    const meta = VENDOR_META[sp.v];
    const id = `INV-${sp.n}`;
    const receivedAt = now - sp.h * HOUR;
    const lines = buildLines(id, sp.lines);
    const t = totals(lines, meta.tax);
    const invoiceDate = sp.invDateAs ? invDateOf[sp.invDateAs] : receivedAt - (sp.invDays ?? (sp.n % 3) + 1) * DAY;
    invDateOf[sp.n] = invoiceDate;
    const inv: Invoice = {
      id,
      vendorId: sp.v,
      vendorRef: sp.ref ?? refFor(v.refPrefix, sp.n),
      currency: v.currency,
      invoiceDate,
      receivedAt,
      dueDate: invoiceDate + netDays(meta.terms) * DAY,
      terms: meta.terms,
      poNo: sp.noPO ? null : poOf[sp.n],
      requester: sp.req ?? meta.requester,
      lines,
      taxRate: meta.tax,
      ...t,
      extractionConfidence: sp.ocr ?? 94 + (sp.n % 5),
      status: 'Processing',
      approval: null,
      exceptionType: null,
      hadException: false,
      escalated: false,
      awaitingReply: false,
      manualReview: false,
      humanLocked: false,
      draft: null,
      cls: null,
      milestones: { received: receivedAt },
    };
    s.invoices[id] = inv;
    logAudit(s, id, AGENT, 'Invoice received', `PDF received via ${AP_MAILBOX} from ${v.email}`, receivedAt);
    if (sp.processing) continue;

    logAudit(s, id, AGENT, `Extracted ${lines.length} line item${lines.length > 1 ? 's' : ''}`, `OCR confidence ${inv.extractionConfidence}%; header fields, PO reference, totals and terms captured`, receivedAt + 2 * MIN);
    // Before Auto-act was switched on (7 days ago) the agent ran in Suggest-only mode.
    s.settings.autonomy = sp.h > 168 ? 'suggest' : 'auto';
    runAgent(s, inv, receivedAt + 3 * MIN, { quiet: sp.h > 30 });
    s.settings.autonomy = 'auto';

    // Historical closure of plain matched invoices older than a day
    if (inv.status === 'Matched' && inv.approval === null && sp.h > 24) {
      const role = inv.escalated ? 'manager' : 'clerk';
      const ts = receivedAt + (role === 'manager' ? 6 : 2) * HOUR;
      inv.approval = role;
      inv.approvedAt = ts;
      inv.approvedBy = USERS[role].name;
      inv.milestones.resolved = ts;
      logAudit(s, id, userActor(role), role === 'manager' ? 'Approved by manager: approved for payment release' : 'Approved for payment release', 'Agent recommendation accepted', ts, 'accepted');
    }
  }

  const inv = (n: number) => s.invoices[`INV-${n}`];
  const at = (n: number, hoursAfter: number) => inv(n).receivedAt + hoursAfter * HOUR;
  const PRIYA = userActor('clerk');
  const DANIEL = userActor('manager');

  const sendThread = (n: number, ts: number, actor = PRIYA): Thread => {
    const i = inv(n);
    const d = i.draft!;
    const msg: Message = {
      id: uid('msg'),
      direction: 'out',
      fromName: 'Accounts Payable · Northwind',
      fromEmail: AP_MAILBOX,
      toName: d.toName,
      toEmail: d.to,
      cc: d.cc,
      ts,
      subject: d.subject,
      body: d.body,
      draftedByAgent: true,
      approvedBy: actor.name.split(' ')[0],
      kind: 'query',
    };
    const t: Thread = {
      id: uid('th'),
      invoiceId: i.id,
      counterpartName: d.toName,
      counterpartEmail: d.to,
      counterpartType: d.recipientType,
      subject: d.subject,
      status: 'Awaiting reply',
      messages: [msg],
      unread: false,
      lastOutboundAt: ts,
    };
    s.threads.push(t);
    i.awaitingReply = true;
    i.humanLocked = true;
    i.milestones.email = ts;
    logAudit(s, i.id, actor, 'Recommendation approved', i.cls!.recommendedAction, ts - MIN, 'accepted');
    logAudit(s, i.id, actor, `Email sent to ${d.toName}`, d.subject, ts);
    return t;
  };

  const reply = (t: Thread, ts: number, fromName: string, fromEmail: string, body: string) => {
    t.messages.push({
      id: uid('msg'),
      direction: 'in',
      fromName,
      fromEmail,
      toName: 'Accounts Payable',
      toEmail: AP_MAILBOX,
      ts,
      subject: `RE: ${t.subject}`,
      body,
      kind: 'reply',
    });
    t.status = 'Replied';
  };

  // INV-2186: price variance resolved with a credit note (thread: Replied)
  {
    const i = inv(2186);
    const v = s.vendors[i.vendorId];
    const t = sendThread(2186, at(2186, 1.5));
    const rts = at(2186, 40);
    reply(t, rts, v.contact, v.email, `Dear Accounts Payable,\n\nApologies, our system applied the new Q4 list price to your order. We will honour the PO price of €620.00 and have issued credit note CN-0897 for €105.00.\n\nBest regards,\n${v.contact}\n${v.name}`);
    logAudit(s, i.id, supplierActor(v), 'Reply received', 'Supplier agreed to issue credit note CN-0897', rts);
    i.creditNote = { no: 'CN-0897', amount: 105, recordedAt: rts + 10 * MIN };
    logAudit(s, i.id, AGENT, 'Credit note recorded', `CN-0897 for ${fmtMoney(105, 'EUR')} matched to ${i.id}`, rts + 10 * MIN);
    i.status = 'Resolved';
    i.resolution = 'Credit note CN-0897';
    i.resolvedAt = rts + 11 * MIN;
    i.awaitingReply = false;
    i.milestones.reply = rts;
    i.milestones.resolved = i.resolvedAt;
    logAudit(s, i.id, AGENT, 'Resolved', 'Invoice net of credit note matches PO; released for payment approval', i.resolvedAt);
  }

  // INV-2188: qty mismatch, overridden by manager (approve as is)
  {
    const i = inv(2188);
    const ts = at(2188, 20);
    logAudit(s, i.id, DANIEL, 'Override: approve as is', 'Remaining 2 sheets arrived after the GRN cut-off; warehouse confirmed by phone', ts, 'overridden');
    i.status = 'Resolved';
    i.resolution = 'Overridden: approved as is';
    i.approval = 'manager';
    i.approvedAt = ts;
    i.approvedBy = 'Daniel Weber';
    i.resolvedAt = ts;
    i.humanLocked = true;
    i.milestones.resolved = ts;
  }

  // INV-2189: price query sent, follow-up sent 30h ago (thread: Follow-up sent)
  {
    const i = inv(2189);
    const t = sendThread(2189, at(2189, 2));
    const fts = now - 30 * HOUR;
    const v = s.vendors[i.vendorId];
    t.messages.push({
      id: uid('msg'),
      direction: 'out',
      fromName: 'Accounts Payable · Northwind',
      fromEmail: AP_MAILBOX,
      toName: v.contact,
      toEmail: v.email,
      ts: fts,
      subject: `Follow-up: ${t.subject}`,
      body: `Dear ${v.contact},\n\nA gentle reminder about our price query on invoice ${i.vendorRef}. We are holding the invoice until we receive a credit note or a corrected invoice.\n\nKind regards,\nAccounts Payable\nNorthwind Manufacturing`,
      draftedByAgent: true,
      approvedBy: 'Priya',
      kind: 'followup',
    });
    t.status = 'Follow-up sent';
    t.lastOutboundAt = fts;
    logAudit(s, i.id, PRIYA, 'Follow-up sent', `Drafted by Agent: no reply after ${s.settings.followUpHours}h`, fts);
  }

  // INV-2191: exact duplicate of INV-2183, confirmed by Priya
  {
    const i = inv(2191);
    const ts = at(2191, 3);
    logAudit(s, i.id, PRIYA, 'Duplicate confirmed', `Same supplier invoice number as ${i.duplicateOf}; agent recommendation accepted`, ts, 'accepted');
    i.status = 'Rejected';
    i.resolution = `Duplicate of ${i.duplicateOf}`;
    i.resolvedAt = ts;
    i.humanLocked = true;
    i.milestones.resolved = ts;
    const v = s.vendors[i.vendorId];
    const d = i.draft!;
    s.threads.push({
      id: uid('th'),
      invoiceId: i.id,
      counterpartName: v.contact,
      counterpartEmail: v.email,
      counterpartType: 'supplier',
      subject: d.subject,
      status: 'Closed',
      unread: false,
      lastOutboundAt: ts,
      messages: [
        { id: uid('msg'), direction: 'out', fromName: 'Accounts Payable · Northwind', fromEmail: AP_MAILBOX, toName: v.contact, toEmail: v.email, ts, subject: d.subject, body: d.body, draftedByAgent: true, approvedBy: 'Priya', kind: 'notice' },
      ],
    });
    i.milestones.email = ts;
    logAudit(s, i.id, PRIYA, `Duplicate notice sent to ${v.contact}`, d.subject, ts + MIN);
  }

  // INV-2194: qty query sent ~6.6 days ago, still awaiting reply
  sendThread(2194, at(2194, 1));

  // INV-2200: recommendation rejected, put on hold by Priya
  {
    const i = inv(2200);
    const ts = at(2200, 3);
    logAudit(s, i.id, PRIYA, 'Agent recommendation rejected', 'Hours dispute needs a contract review with IT, not a supplier query', ts, 'rejected');
    logAudit(s, i.id, PRIYA, 'Put on hold', 'Disputed service hours: awaiting contract review with IT', ts + MIN);
    i.status = 'On hold';
    i.holdReason = 'Disputed service hours: awaiting contract review with IT';
    i.heldBy = 'Priya Sharma';
    i.humanLocked = true;
  }

  // INV-2217: PO request sent to Marcus, partial reply (thread: Replied, unread)
  {
    const i = inv(2217);
    const t = sendThread(2217, at(2217, 0.6));
    const rts = at(2217, 3.2);
    const p = PEOPLE['Marcus Lee'];
    reply(t, rts, p.name, p.email, `Hi,\n\nThanks for flagging. This was the emergency repair on the Line 3 washroom. I'm raising the PO in Coupa now; it should be approved by tomorrow and I'll send you the number.\n\nMarcus\nFacilities`);
    t.unread = true;
    i.milestones.reply = rts;
    logAudit(s, i.id, requesterActor(p.name), 'Reply received', 'Buyer is raising a PO; expected within 1 business day', rts);
    addFeed(s, 'email', `Priya sent PO request to Marcus Lee for ${i.id}`, i.id, 'Priya Sharma', t.lastOutboundAt);
    addFeed(s, 'reply', `Marcus Lee replied on ${i.id}: PO being raised`, i.id, 'Marcus Lee', rts);
    notify(s, 'reply', `Reply from Marcus Lee on ${i.id}`, 'PO being raised in Coupa; expected tomorrow', '/communications', rts);
  }

  // INV-2202: delivery confirmation request that Sophie answered (her mailbox shows it as Answered)
  {
    const i = inv(2202);
    const p = PEOPLE['Sophie Martin'];
    const t = sendThread(2202, at(2202, 1));
    const rts = at(2202, 20);
    reply(t, rts, p.name, p.email, `Hi,

Yes, confirmed: all 300 pairs of cut-resistant gloves and the 20 boxes of ear plugs arrived in good condition. Please go ahead.

Thanks,
Sophie
Operations`);
    i.milestones.reply = rts;
    logAudit(s, i.id, requesterActor(p.name), 'Reply received', 'Delivery confirmed in full', rts);
    s.grns[i.poNo!] = { no: 'GRN-5480', poNo: i.poNo!, receivedAt: rts, postedBy: `Agent (confirmed by ${p.name})`, lines: i.lines.map((l) => ({ description: l.description, qtyReceived: l.qty })) };
    logAudit(s, i.id, AGENT, 'GRN-5480 posted', `Delivery confirmed by ${p.name} (Requester); goods receipt posted against ${i.poNo}`, rts + MIN);
    i.awaitingReply = false;
    i.humanLocked = false;
    runAgent(s, i, rts + 2 * MIN, { quiet: true });
  }

  // INV-2216: delivery confirmation request sent to Sophie this morning, still waiting for her
  {
    const t = sendThread(2216, at(2216, 1.5));
    addFeed(s, 'email', `Priya sent delivery confirmation request to Sophie Martin for INV-2216`, 'INV-2216', 'Priya Sharma', t.lastOutboundAt);
  }

  // Extra historical feed entries (older user activity)
  addFeed(s, 'email', `Priya sent follow-up to Meridian Chemicals BV for INV-2189`, 'INV-2189', 'Priya Sharma', now - 30 * HOUR);
  notify(s, 'auto', 'Overnight run complete', 'Auto-approved 9 invoices within tolerance', '/inbox', now - 9.5 * HOUR);

  // --- Uploaded documents (Upload page) ----------------------------------------
  // DOC-0001: the warehouse's goods receipt for PO-8106 arrived before the PO (sample set S5): it waits.
  const priya = userActor('clerk');
  const g = seedDoc(s, 's5-nordic-grn-8506.pdf', now - 3 * HOUR, priya.name, 'Warehouse', { type: 'grn' });
  const gl = g.extraction.lines;
  s.grns['PO-8106'] = { no: 'GRN-8506', poNo: 'PO-8106', receivedAt: now - 2 * DAY, postedBy: `${g.extraction.fields.receivedBy ?? 'Warehouse'} · uploaded by ${priya.name}`, lines: gl.map((l) => ({ description: l.description, qtyReceived: l.qty })) };
  Object.assign(g, { status: 'waiting', number: 'GRN-8506', poNo: 'PO-8106', vendorId: 'nordic', recordRef: 'GRN-8506', confirmedBy: priya.name, confirmedAt: now - 3 * HOUR + 4 * MIN, note: 'Waiting for PO-8106' });
  logAudit(s, g.id, priya, 'Document uploaded', `${g.fileName} (goods receipt, detected automatically); read automatically, confidence ${g.extraction.confidence}%`, now - 3 * HOUR);
  logAudit(s, g.id, priya, 'GRN-8506 recorded from upload', 'Goods receipt against PO-8106; source: Warehouse; PO-8106 not in the system yet, waiting', now - 3 * HOUR + 4 * MIN);
  addFeed(s, 'receive', 'Priya uploaded goods receipt GRN-8506 for PO-8106 (waiting for the PO)', undefined, priya.name, now - 3 * HOUR + 4 * MIN);
  // DOC-0002: an invoice without a PO number, uploaded and waiting for review (sample set S6).
  const d2 = seedDoc(s, 's6-pinecrest-invoice-PF-91007.pdf', now - 25 * MIN, priya.name, 'Supplier email', { type: 'invoice' });
  logAudit(s, d2.id, priya, 'Document uploaded', `${d2.fileName} (invoice, detected automatically); read automatically, confidence ${d2.extraction.confidence}%`, now - 25 * MIN);
  s.documents.sort((a, b) => b.uploadedAt - a.uploadedAt);

  s.feed.sort((a, b) => b.ts - a.ts);
  s.feed = s.feed.slice(0, 16);
  s.notifications.sort((a, b) => b.ts - a.ts);
  s.notifications.forEach((n, idx) => (n.read = idx > 3));
  s.audit.sort((a, b) => a.timestamp - b.timestamp);

  const k = computeKpis(s, now);
  const before = Object.values(s.invoices).filter((i) => i.receivedAt < now - DAY && i.status !== 'Processing');
  const pctBefore = (before.filter((i) => !i.hadException).length / Math.max(1, before.length)) * 100;
  s.yesterday = {
    autoMatchedPct: pctBefore,
    openExceptions: k.openExceptions + 2,
    avgDays: k.avgDays + 0.3,
    duplicates: k.duplicates,
  };
  return s;
}
