import type { ReactNode } from 'react';
import type { GRN, Invoice, MatchLine, PO } from '../types';
import { fmtMoney, fmtNum, fmtPct, fmtUnit } from '../agent/format';
import { Badge, Term, cx } from './ui';
import type { HoverKey } from './InvoicePaper';

function Sub({ ok, children, muted }: { ok: boolean | null; children: ReactNode; muted?: boolean }) {
  return (
    <div
      className={cx(
        'whitespace-nowrap rounded px-1 py-0.5 text-[11px] tabular-nums',
        ok === null ? 'bg-subtle text-muted' : ok ? 'bg-ok-bg text-[#166534]' : 'bg-bad-bg font-semibold text-bad-fg',
        muted && 'opacity-80',
      )}
    >
      {children}
    </div>
  );
}

export function overallResult(inv: Invoice): { tone: 'green' | 'amber' | 'red' | 'blue'; text: string } {
  const c = inv.cls;
  if (!c) return { tone: 'blue', text: 'Not matched yet' };
  if (c.status === 'Duplicate') return { tone: 'red', text: 'Held: likely duplicate' };
  if (c.exceptionType === 'Missing PO') return { tone: 'red', text: 'No PO: cannot match' };
  if (c.exceptionType === 'Missing GRN') return { tone: 'amber', text: '2-way only: GRN missing' };
  const bad = c.matchLines.filter((l) => l.status !== 'match').length;
  if (bad) return { tone: 'red', text: `Mismatch on ${bad} of ${c.matchLines.length} line${c.matchLines.length > 1 ? 's' : ''}` };
  if (c.matchLines.some((l) => l.withinTolerance)) return { tone: 'green', text: 'Matched within tolerance' };
  return { tone: 'green', text: 'Full 3-way match' };
}

export function MatchTable({ inv, po, grn, hover, setHover }: { inv: Invoice; po: PO | null; grn: GRN | null; hover: HoverKey; setHover: (k: HoverKey) => void }) {
  const cur = inv.currency;
  const lines: MatchLine[] = inv.cls?.matchLines ?? [];
  const res = overallResult(inv);
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <span className={cx('rounded-full border px-2 py-0.5 font-mono text-[11px]', po ? 'border-primary-soft-border bg-primary-soft text-primary' : 'border-[#F6C7C6] bg-bad-bg text-bad-fg', hover === 'po' && 'ring-2 ring-primary/40')}>
          {po ? po.no : 'No PO'}
        </span>
        <span className={cx('rounded-full border px-2 py-0.5 font-mono text-[11px]', grn ? 'border-primary-soft-border bg-primary-soft text-primary' : 'border-[#F6C7C6] bg-bad-bg text-bad-fg')}>{grn ? grn.no : 'No GRN'}</span>
        <span className="rounded-full border border-line bg-subtle px-2 py-0.5 font-mono text-[11px] text-body">{inv.vendorRef}</span>
        <span className="ml-auto">
          <Badge tone={res.tone}>{res.text}</Badge>
        </span>
      </div>

      <div className="thin-scroll mt-3 overflow-x-auto rounded-ctl border border-line">
        <table className="w-full table-fixed border-collapse">
          <colgroup>
            <col style={{ width: '24%' }} />
            <col style={{ width: '20%' }} />
            <col style={{ width: '12%' }} />
            <col style={{ width: '20%' }} />
            <col style={{ width: '24%' }} />
          </colgroup>
          <thead>
            <tr>
              <th className="th !px-2">Item</th>
              <th className={cx('th !px-1', hover === 'po' && '!bg-primary-soft !text-primary')}>
                <Term k="PO" />
              </th>
              <th className="th !px-1">
                <Term k="GRN" />
              </th>
              <th className="th !px-1">Invoice</th>
              <th className="th !px-1">Variance</th>
            </tr>
          </thead>
          <tbody>
            {/* One row per line item: Item · PO · GRN · Invoice · Variance */}
            {lines.map((l, idx) => {
              const key = `line:${l.lineId}`;
              const active = hover === key;
              const qtyVarText = l.qtyVariance === null ? null : l.qtyVariance === 0 ? 'qty ✓' : `qty ${l.qtyVariance > 0 ? '+' : ''}${fmtNum(l.qtyVariance)}`;
              const cell = cx('px-1 py-2.5 align-top', idx > 0 && 'border-t border-line');
              return (
                <tr key={l.lineId} onMouseEnter={() => setHover(key)} onMouseLeave={() => setHover(null)} className={cx('transition-colors', active && 'bg-primary-soft/70')}>
                  <td className={cx(cell, '!px-2')}>
                    <div className={cx('hyphens-auto text-[12px] font-semibold leading-snug text-ink', active && 'text-primary')}>{l.description}</div>
                  </td>
                  <td className={cell}>
                    {l.pricePO === null ? (
                      <Sub ok={false}>None</Sub>
                    ) : (
                      <div className="space-y-1">
                        <Sub ok>× {fmtNum(l.qtyPO ?? 0)}</Sub>
                        <Sub ok>{fmtUnit(l.pricePO, cur)}</Sub>
                      </div>
                    )}
                  </td>
                  <td className={cell}>
                    {l.qtyGRN === null ? (
                      <Sub ok={l.status === 'no_po' ? null : false}>{l.status === 'no_po' ? 'n/a' : 'None'}</Sub>
                    ) : (
                      <Sub ok={l.qtyOk}>× {fmtNum(l.qtyGRN)}</Sub>
                    )}
                  </td>
                  <td className={cell}>
                    <div className="space-y-1">
                      <Sub ok={l.qtyGRN === null ? null : l.qtyOk}>× {fmtNum(l.qtyInv)}</Sub>
                      <Sub ok={l.pricePO === null ? null : l.priceOk}>{fmtUnit(l.priceInv, cur)}</Sub>
                    </div>
                  </td>
                  <td className={cx(cell, 'text-[11px] leading-snug')}>
                    {l.priceVariancePct === null ? (
                      <span className="text-muted">n/a</span>
                    ) : (
                      <div className={cx(!l.priceOk ? 'font-semibold text-bad-fg' : l.withinTolerance ? 'text-warn-fg' : 'text-ok-fg')}>
                        {Math.abs(l.priceVariancePct) < 0.0001 ? 'price ✓' : fmtPct(l.priceVariancePct)}
                        {l.priceVarianceAmt ? <div className="font-normal opacity-80">{fmtMoney(l.priceVarianceAmt, cur)}</div> : null}
                        {l.withinTolerance && <div className="font-normal text-muted">within tol.</div>}
                      </div>
                    )}
                    {qtyVarText && <div className={cx('mt-0.5', l.qtyOk ? 'text-ok-fg' : 'font-semibold text-bad-fg')}>{qtyVarText}</div>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="mt-2.5 flex items-center justify-between text-[12px] text-muted">
        <span>
          <Term k="Tolerance" /> applied: <span className="font-mono text-[11px] text-body">{inv.cls?.toleranceNote}</span>
        </span>
      </div>
      <p className="mt-1 text-[11.5px] text-label">A line passes on price if it is within EITHER the % limit OR the fixed amount limit.</p>
    </div>
  );
}
