/**
 * SAMPLE DOCUMENTS for testing the Upload page.
 *
 * Each set is a test scenario (complete match, invoice before goods receipt, price variance, ...).
 * The files in backend/app/seed/sample-docs/ are generated from these specs by `npm run samples`
 * (frontend/tests/make-sample-docs.ts) and served by the backend at /api/v1/samples, so testers can add them
 * with one click or download them and upload them like any other file.
 *
 * PO numbers PO-81xx and GRN numbers GRN-85xx are reserved for samples so they never clash with the
 * seed data (PO-77xx, GRN-54xx/55xx). Dates are fixed (late Nov / early Dec 2026).
 */
import type { Currency, DocType } from '../../src/types';
import { VENDORS } from './mockData';

export interface SampleParty {
  name: string;
  address: string[];
  email: string;
}

export interface SampleDocSpec {
  file: string;
  type: DocType;
  /** pdf: text PDF the backend can read · png: a "scanned" image it cannot read (manual entry) */
  format: 'pdf' | 'png';
  supplier: SampleParty;
  /** Supplier invoice number, PO number or GRN number */
  number: string;
  date: string;
  /** Invoice and GRN: the PO they refer to (omit on an invoice to test "no PO number") */
  poNo?: string;
  currency: Currency;
  terms?: string;
  taxRate?: number; // percent
  requester?: string;
  receivedBy?: string;
  /** invoice / po: [description, qty, unitPrice] · grn: [description, qtyOrdered, qtyReceived] */
  lines: [string, number, number][];
  note?: string;
}

export interface SampleSet {
  id: string;
  title: string;
  /** What the set tests */
  description: string;
  /** Suggested upload order and the expected result */
  steps: string[];
  expect: string;
  files: SampleDocSpec[];
}

const vendorParty = (id: string): SampleParty => {
  const v = VENDORS.find((x) => x.id === id)!;
  const parts = v.address.split(', ');
  return { name: v.name, address: [parts[0], parts.slice(1).join(', ')], email: v.email };
};

const summit = vendorParty('summit');
const helios = vendorParty('helios');
const meridian = vendorParty('meridian');
const atlas = vendorParty('atlas');
const nordic = vendorParty('nordic');
const pinecrest = vendorParty('pinecrest');
const brightline = vendorParty('brightline');
const orion = vendorParty('orion');
const kestrel = vendorParty('kestrel');
const granite: SampleParty = { name: 'Granite Tool Co.', address: ['77 Anvil Road', 'Dayton, OH 45402, USA'], email: 'billing@granitetool.com' };

export const SAMPLE_SETS: SampleSet[] = [
  {
    id: 'S1',
    title: 'Complete set: everything matches',
    description: 'PO, goods receipt and invoice from Summit Safety Gear agree on every line.',
    steps: ['Upload the PO', 'Upload the goods receipt', 'Upload the invoice'],
    expect: 'Matched. Under $5,000 and high confidence, so the agent auto-approves it for payment release.',
    files: [
      { file: 's1-summit-po-8101.pdf', type: 'po', format: 'pdf', supplier: summit, number: 'PO-8101', date: '2026-11-20', currency: 'USD', requester: 'Sophie Martin', lines: [['Safety helmets (white)', 40, 16.5], ['Reflective safety jacket', 60, 12], ['Leather work gloves', 100, 3.2]] },
      { file: 's1-summit-grn-8501.pdf', type: 'grn', format: 'pdf', supplier: summit, number: 'GRN-8501', date: '2026-11-28', poNo: 'PO-8101', currency: 'USD', receivedBy: 'Warehouse, Dock 2 (T. Alvarez)', lines: [['Safety helmets (white)', 40, 40], ['Reflective safety jacket', 60, 60], ['Leather work gloves', 100, 100]] },
      { file: 's1-summit-invoice-SSG-61001.pdf', type: 'invoice', format: 'pdf', supplier: summit, number: 'SSG-61001', date: '2026-12-01', poNo: 'PO-8101', currency: 'USD', terms: '2/10 Net 30', taxRate: 0, lines: [['Safety helmets (white)', 40, 16.5], ['Reflective safety jacket', 60, 12], ['Leather work gloves', 100, 3.2]] },
    ],
  },
  {
    id: 'S2',
    title: 'Invoice first, goods receipt later',
    description: 'Helios Industrial Supply invoices before the warehouse has posted the goods receipt.',
    steps: ['Upload the PO', 'Upload the invoice: the agent flags Missing GRN', 'Upload the goods receipt: the agent re-checks the waiting invoice'],
    expect: 'Missing GRN at first, then Matched automatically when the goods receipt is uploaded.',
    files: [
      { file: 's2-helios-po-8102.pdf', type: 'po', format: 'pdf', supplier: helios, number: 'PO-8102', date: '2026-11-24', currency: 'USD', requester: 'James Carter', lines: [['Ball bearing 6206-2RS', 150, 7.4], ['Timing belt HTD 8M-1200', 20, 36]] },
      { file: 's2-helios-invoice-HIS-71002.pdf', type: 'invoice', format: 'pdf', supplier: helios, number: 'HIS-71002', date: '2026-12-03', poNo: 'PO-8102', currency: 'USD', terms: '1/10 Net 45', taxRate: 0, lines: [['Ball bearing 6206-2RS', 150, 7.4], ['Timing belt HTD 8M-1200', 20, 36]] },
      { file: 's2-helios-grn-8502.pdf', type: 'grn', format: 'pdf', supplier: helios, number: 'GRN-8502', date: '2026-12-05', poNo: 'PO-8102', currency: 'USD', receivedBy: 'Warehouse, Dock 1 (R. Okafor)', lines: [['Ball bearing 6206-2RS', 150, 150], ['Timing belt HTD 8M-1200', 20, 20]] },
    ],
  },
  {
    id: 'S3',
    title: 'Price variance',
    description: 'Meridian Chemicals bills glycerine at €90.10 instead of the PO price of €85.00 (+6%).',
    steps: ['Upload the PO', 'Upload the goods receipt', 'Upload the invoice'],
    expect: 'Price variance exception (over the 2% tolerance) with a drafted price query to the supplier.',
    files: [
      { file: 's3-meridian-po-8103.pdf', type: 'po', format: 'pdf', supplier: meridian, number: 'PO-8103', date: '2026-11-18', currency: 'EUR', requester: 'James Carter', lines: [['Glycerine USP 99.5% (25kg)', 30, 85], ['pH buffer solution 7.0 (1L)', 24, 14.5]] },
      { file: 's3-meridian-grn-8503.pdf', type: 'grn', format: 'pdf', supplier: meridian, number: 'GRN-8503', date: '2026-11-27', poNo: 'PO-8103', currency: 'EUR', receivedBy: 'Warehouse, Chemicals store (L. Brandt)', lines: [['Glycerine USP 99.5% (25kg)', 30, 30], ['pH buffer solution 7.0 (1L)', 24, 24]] },
      { file: 's3-meridian-invoice-MC-51003.pdf', type: 'invoice', format: 'pdf', supplier: meridian, number: 'MC-51003', date: '2026-12-02', poNo: 'PO-8103', currency: 'EUR', terms: 'Net 45', taxRate: 21, lines: [['Glycerine USP 99.5% (25kg)', 30, 90.1], ['pH buffer solution 7.0 (1L)', 24, 14.5]] },
    ],
  },
  {
    id: 'S4',
    title: 'Short delivery',
    description: 'Atlas Electrical invoices 50 LED panels but the goods receipt shows only 44 arrived.',
    steps: ['Upload the PO', 'Upload the goods receipt', 'Upload the invoice'],
    expect: 'Qty mismatch exception (6 panels short) with a drafted quantity query to the supplier.',
    files: [
      { file: 's4-atlas-po-8104.pdf', type: 'po', format: 'pdf', supplier: atlas, number: 'PO-8104', date: '2026-11-19', currency: 'GBP', requester: 'James Carter', lines: [['LED panel 600x600 40W', 50, 28], ['Cable ties 300mm (pack of 100)', 40, 3.5]] },
      { file: 's4-atlas-grn-8504.pdf', type: 'grn', format: 'pdf', supplier: atlas, number: 'GRN-8504', date: '2026-11-29', poNo: 'PO-8104', currency: 'GBP', receivedBy: 'Stores, Building B (K. Singh)', lines: [['LED panel 600x600 40W', 50, 44], ['Cable ties 300mm (pack of 100)', 40, 40]], note: '6 LED panels back-ordered by supplier.' },
      { file: 's4-atlas-invoice-AE-61004.pdf', type: 'invoice', format: 'pdf', supplier: atlas, number: 'AE-61004', date: '2026-12-02', poNo: 'PO-8104', currency: 'GBP', terms: '2/10 Net 30', taxRate: 20, lines: [['LED panel 600x600 40W', 50, 28], ['Cable ties 300mm (pack of 100)', 40, 3.5]] },
    ],
  },
  {
    id: 'S5',
    title: 'Goods receipt arrives before the PO',
    description: 'The warehouse already uploaded GRN-8506 (see DOC-0001, "Waiting for PO-8106"). The PO and invoice from Nordic Office Supplies come later.',
    steps: ['(GRN-8506 is already in the system, waiting)', 'Upload the PO: the waiting goods receipt links automatically', 'Upload the invoice'],
    expect: 'The PO links the waiting goods receipt; the invoice then matches all three.',
    files: [
      { file: 's5-nordic-grn-8506.pdf', type: 'grn', format: 'pdf', supplier: nordic, number: 'GRN-8506', date: '2026-12-06', poNo: 'PO-8106', currency: 'USD', receivedBy: 'Reception, Head office (M. Kowalski)', lines: [['Monitor stand (dual arm)', 10, 10], ['USB-C docking station', 10, 10]] },
      { file: 's5-nordic-po-8106.pdf', type: 'po', format: 'pdf', supplier: nordic, number: 'PO-8106', date: '2026-11-25', currency: 'USD', requester: 'Sophie Martin', lines: [['Monitor stand (dual arm)', 10, 64], ['USB-C docking station', 10, 129]] },
      { file: 's5-nordic-invoice-NOS-81006.pdf', type: 'invoice', format: 'pdf', supplier: nordic, number: 'NOS-81006', date: '2026-12-07', poNo: 'PO-8106', currency: 'USD', terms: '2/10 Net 30', taxRate: 0, lines: [['Monitor stand (dual arm)', 10, 64], ['USB-C docking station', 10, 129]] },
    ],
  },
  {
    id: 'S6',
    title: 'Invoice without a PO number',
    description: 'Pinecrest Facilities invoices cleaning work with no PO reference (also seeded as DOC-0002, waiting for review).',
    steps: ['Upload the invoice'],
    expect: 'Missing PO exception with a drafted PO request to the requester.',
    files: [
      { file: 's6-pinecrest-invoice-PF-91007.pdf', type: 'invoice', format: 'pdf', supplier: pinecrest, number: 'PF-91007', date: '2026-12-05', currency: 'USD', terms: '2/10 Net 30', taxRate: 0, lines: [['Carpet deep cleaning (offices)', 1, 980], ['Pressure washing, car park', 1, 640]] },
    ],
  },
  {
    id: 'S7',
    title: 'Duplicate invoice',
    description: 'Brightline Packaging sends invoice BP-45694 again. It is already in the system as INV-2226.',
    steps: ['Upload the invoice'],
    expect: 'Duplicate: the agent puts it on hold as a likely duplicate of INV-2226.',
    files: [
      { file: 's7-brightline-invoice-BP-45694-copy.pdf', type: 'invoice', format: 'pdf', supplier: brightline, number: 'BP-45694', date: '2026-12-07', poNo: 'PO-7783', currency: 'USD', terms: '2/10 Net 30', taxRate: 0, lines: [['Corrugated shipping boxes 18x12x10', 1500, 1.2]] },
    ],
  },
  {
    id: 'S8',
    title: 'High value: needs the manager',
    description: 'Orion Metals invoices €12,672 of titanium plate. Everything matches, but it is over the $5,000 manager threshold.',
    steps: ['Upload the PO', 'Upload the goods receipt', 'Upload the invoice'],
    expect: 'Matched but escalated: "Requires manager approval" for Priya; Daniel can approve it.',
    files: [
      { file: 's8-orion-po-8108.pdf', type: 'po', format: 'pdf', supplier: orion, number: 'PO-8108', date: '2026-11-21', currency: 'EUR', requester: 'James Carter', lines: [['Titanium plate Gr5 6mm (kg)', 120, 88]] },
      { file: 's8-orion-grn-8508.pdf', type: 'grn', format: 'pdf', supplier: orion, number: 'GRN-8508', date: '2026-12-01', poNo: 'PO-8108', currency: 'EUR', receivedBy: 'Warehouse, Metals bay (P. Laurent)', lines: [['Titanium plate Gr5 6mm (kg)', 120, 120]] },
      { file: 's8-orion-invoice-OM-61008.pdf', type: 'invoice', format: 'pdf', supplier: orion, number: 'OM-61008', date: '2026-12-04', poNo: 'PO-8108', currency: 'EUR', terms: 'Net 45', taxRate: 20, lines: [['Titanium plate Gr5 6mm (kg)', 120, 88]] },
    ],
  },
  {
    id: 'S9',
    title: 'New supplier',
    description: 'Granite Tool Co. is not in the system yet. The review screen creates the supplier.',
    steps: ['Upload the PO (choose "New supplier" in review)', 'Upload the goods receipt', 'Upload the invoice'],
    expect: 'The supplier is created on the first upload; the invoice then matches and is auto-approved.',
    files: [
      { file: 's9-granite-po-8109.pdf', type: 'po', format: 'pdf', supplier: granite, number: 'PO-8109', date: '2026-11-26', currency: 'USD', requester: 'James Carter', lines: [['Torque wrench 1/2in drive', 6, 145], ['Metric socket set (24 pc)', 6, 89]] },
      { file: 's9-granite-grn-8509.pdf', type: 'grn', format: 'pdf', supplier: granite, number: 'GRN-8509', date: '2026-12-03', poNo: 'PO-8109', currency: 'USD', receivedBy: 'Maintenance stores (D. Novak)', lines: [['Torque wrench 1/2in drive', 6, 6], ['Metric socket set (24 pc)', 6, 6]] },
      { file: 's9-granite-invoice-GTC-1009.pdf', type: 'invoice', format: 'pdf', supplier: granite, number: 'GTC-1009', date: '2026-12-05', poNo: 'PO-8109', currency: 'USD', terms: 'Net 30', taxRate: 0, lines: [['Torque wrench 1/2in drive', 6, 145], ['Metric socket set (24 pc)', 6, 89]] },
    ],
  },
  {
    id: 'S10',
    title: 'Scanned invoice (cannot be read)',
    description: 'Kestrel IT Services sends a scanned image. The prototype cannot read images, so the clerk types the fields in.',
    steps: ['Upload the PO', 'Upload the goods receipt', 'Upload the scanned invoice and enter its fields by hand (they are visible in the image)'],
    expect: 'Manual entry; with the fields typed correctly the invoice matches.',
    files: [
      { file: 's10-kestrel-po-8110.pdf', type: 'po', format: 'pdf', supplier: kestrel, number: 'PO-8110', date: '2026-11-27', currency: 'GBP', requester: 'Elena Rossi', lines: [['Firewall configuration (fixed fee)', 1, 1450], ['Network switch 24-port', 2, 310]] },
      { file: 's10-kestrel-grn-8510.pdf', type: 'grn', format: 'pdf', supplier: kestrel, number: 'GRN-8510', date: '2026-12-04', poNo: 'PO-8110', currency: 'GBP', receivedBy: 'IT department (E. Rossi)', lines: [['Firewall configuration (fixed fee)', 1, 1], ['Network switch 24-port', 2, 2]], note: 'Service completed and switches installed.' },
      { file: 's10-kestrel-invoice-KIT-71010-scan.png', type: 'invoice', format: 'png', supplier: kestrel, number: 'KIT-71010', date: '2026-12-05', poNo: 'PO-8110', currency: 'GBP', terms: 'Net 30', taxRate: 20, lines: [['Firewall configuration (fixed fee)', 1, 1450], ['Network switch 24-port', 2, 310]] },
    ],
  },
];

export const SAMPLE_FILES: SampleDocSpec[] = SAMPLE_SETS.flatMap((s) => s.files);

/** Public manifest served by GET /api/samples (no content specs). */
export function sampleManifest() {
  return SAMPLE_SETS.map((s) => ({
    id: s.id,
    title: s.title,
    description: s.description,
    steps: s.steps,
    expect: s.expect,
    files: s.files.map((f) => ({ file: f.file, type: f.type, format: f.format, number: f.number })),
  }));
}
