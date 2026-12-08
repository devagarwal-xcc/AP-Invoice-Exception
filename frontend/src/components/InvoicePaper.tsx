import type { ReactNode } from 'react';
import type { Invoice, Vendor } from '../types';
import { fmtDate, fmtMoney, fmtNum, fmtUnit } from '../agent/format';
import { PEOPLE } from '../data/people';
import { cx } from './ui';

export type HoverKey = string | null;

function Ex({ label, field, hover, setHover, children, bad, className }: { label: string; field: string; hover: HoverKey; setHover: (k: HoverKey) => void; children: ReactNode; bad?: boolean; className?: string }) {
  const active = hover === field;
  return (
    <span
      onMouseEnter={() => setHover(field)}
      onMouseLeave={() => setHover(null)}
      className={cx(
        'inline-flex cursor-default items-baseline gap-1 rounded px-1 py-[1px] transition-all duration-150',
        bad ? 'bg-bad-bg text-bad-fg' : 'bg-primary-soft',
        active && (bad ? 'ring-2 ring-[#C2312F]/40' : 'ring-2 ring-primary/40'),
        className,
      )}
    >
      <span className={cx('font-mono text-[7.5px] font-medium uppercase tracking-[0.08em]', bad ? 'text-bad-fg' : 'text-primary/80')}>{label}</span>
      {children}
    </span>
  );
}

export function InvoicePaper({ inv, vendor, hover, setHover }: { inv: Invoice; vendor: Vendor; hover: HoverKey; setHover: (k: HoverKey) => void }) {
  const cur = inv.currency;
  const requester = PEOPLE[inv.requester];
  const lowOcr = inv.extractionConfidence < 70;
  return (
    <div className={cx('paper relative rounded-[6px] bg-white px-4 pb-5 pt-5 text-[11.5px] leading-relaxed text-[#2A2D38]', lowOcr && 'bg-[#FDFDFB]')}>
      {lowOcr && (
        <div className="absolute right-4 top-4 rotate-[4deg] rounded border-2 border-dashed border-[#C2312F]/50 px-2 py-0.5 font-mono text-[9px] uppercase tracking-[0.12em] text-[#C2312F]/80">
          Scanned · OCR {inv.extractionConfidence}%
        </div>
      )}
      <div className="flex items-start justify-between gap-3 border-b border-[#E9EAF0] pb-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-[#0E0F14] font-display text-[13px] font-extrabold text-white">{vendor.name[0]}</span>
            <span className="font-display text-[13.5px] font-extrabold leading-tight tracking-[-0.01em] text-[#0E0F14]">{vendor.name}</span>
          </div>
          <div className="mt-1.5 max-w-[240px] text-[10px] leading-snug text-[#6B6F80]">
            {vendor.address}
            <br />
            {vendor.email}
          </div>
        </div>
        <div className="shrink-0 text-right">
          <div className="font-display text-[13px] font-extrabold tracking-[0.08em] text-[#0E0F14]">INVOICE</div>
        </div>
      </div>

      <div className="mt-4 grid grid-cols-[1fr_auto] gap-3">
        <div>
          <div className="font-mono text-[8.5px] uppercase tracking-[0.12em] text-[#8A8E9E]">Bill to</div>
          <div className="mt-1 font-semibold text-[#0E0F14]">Northwind Manufacturing Inc.</div>
          <div className="text-[10.5px] text-[#6B6F80]">
            Accounts Payable
            <br />
            1200 Harbor Road, Detroit, MI 48226
            <br />
            Attn: {inv.requester}
            {requester ? ` (${requester.department})` : ''}
          </div>
        </div>
        <div className="flex flex-col items-end gap-1.5 pt-1">
          <div>
            <Ex label="Invoice no" field="invno" hover={hover} setHover={setHover} className="font-mono font-semibold">
              {inv.vendorRef}
            </Ex>
          </div>
          <div>
            <Ex label="Invoice date" field="date" hover={hover} setHover={setHover}>
              {fmtDate(inv.invoiceDate)}
            </Ex>
          </div>
          <div>
            {inv.poNo ? (
              <Ex label="PO ref" field="po" hover={hover} setHover={setHover} className="font-mono">
                {inv.poNo}
              </Ex>
            ) : (
              <Ex label="PO ref" field="po" hover={hover} setHover={setHover} bad>
                not stated
              </Ex>
            )}
          </div>
        </div>
      </div>

      <table className="mt-6 w-full border-collapse text-[10px]">
        <thead>
          <tr className="border-y border-[#E9EAF0] text-left font-mono text-[8.5px] uppercase tracking-[0.1em] text-[#8A8E9E]">
            <th className="py-1.5 font-medium">Description</th>
            <th className="py-1.5 text-right font-medium">Qty</th>
            <th className="py-1.5 text-right font-medium">Unit price</th>
            <th className="py-1.5 text-right font-medium">Amount</th>
          </tr>
        </thead>
        <tbody>
          {inv.lines.map((l, idx) => {
            const m = inv.cls?.matchLines.find((x) => x.lineId === l.id);
            const key = `line:${l.id}`;
            const active = hover === key;
            return (
              <tr key={l.id} onMouseEnter={() => setHover(key)} onMouseLeave={() => setHover(null)} className={cx('border-b border-[#F1F2F6] transition-colors', active ? 'bg-primary-soft' : idx % 2 ? 'bg-[#FCFCFD]' : '')}>
                <td className="py-1.5 pr-2">
                  <span className={cx('rounded px-0.5', 'bg-primary-soft/60')}>{l.description}</span>
                </td>
                <td className={cx('whitespace-nowrap py-1.5 pl-1 text-right tabular-nums', m && !m.qtyOk && 'font-semibold text-bad-fg')}>{fmtNum(l.qty)}</td>
                <td className={cx('whitespace-nowrap py-1.5 pl-1 text-right tabular-nums', m && !m.priceOk && 'font-semibold text-bad-fg')}>{fmtUnit(l.unitPrice, cur)}</td>
                <td className="whitespace-nowrap py-1.5 pl-1 text-right tabular-nums">{fmtMoney(l.qty * l.unitPrice, cur)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>

      <div className="mt-3 flex justify-end">
        <div className="w-[210px] space-y-1 text-[10.5px]">
          <div className="flex justify-between">
            <span className="text-[#6B6F80]">Subtotal</span>
            <span className="tabular-nums">{fmtMoney(inv.subtotal, cur)}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-[#6B6F80]">{cur === 'USD' ? 'Sales tax' : 'VAT'} {(inv.taxRate * 100).toFixed(0)}%</span>
            <span className="tabular-nums">{fmtMoney(inv.tax, cur)}</span>
          </div>
          <div className="flex items-center justify-between border-t border-[#E9EAF0] pt-1.5">
            <span className="font-semibold text-[#0E0F14]">Total due</span>
            <Ex label="Total" field="total" hover={hover} setHover={setHover} className="font-display text-[13px] font-bold text-[#0E0F14]">
              {fmtMoney(inv.total, cur)}
            </Ex>
          </div>
        </div>
      </div>

      <div className="mt-6 grid grid-cols-2 gap-4 border-t border-[#E9EAF0] pt-5 text-[10px] text-[#6B6F80]">
        <div>
          <div className="font-mono text-[8.5px] uppercase tracking-[0.12em] text-[#8A8E9E]">Payment terms</div>
          <div className="mt-2">
            <Ex label="Terms" field="terms" hover={hover} setHover={setHover} className="font-semibold text-[#0E0F14]">
              {inv.terms}
            </Ex>
          </div>
          <div className="mt-1">Due {fmtDate(inv.dueDate)}</div>
        </div>
        <div>
          <div className="font-mono text-[8.5px] uppercase tracking-[0.12em] text-[#8A8E9E]">Remit to</div>
          <div className="mt-1 font-mono">
            {cur === 'USD' ? 'ACH · Routing 0720 0032 6' : cur === 'EUR' ? 'IBAN DE89 3704 0044 0532 0130 00' : 'Sort 20-00-00 · Acc 5577 3301'}
          </div>
        </div>
      </div>
    </div>
  );
}
