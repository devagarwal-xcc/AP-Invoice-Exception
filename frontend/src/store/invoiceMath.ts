import type { LineItem, LineSpec } from '../types';
import { round2 } from '../agent/format';

export function netDays(terms: string) {
  const m = /Net (\d+)/.exec(terms);
  return m ? parseInt(m[1], 10) : 30;
}

export function buildLines(invId: string, specLines: LineSpec[]): LineItem[] {
  return specLines.map((l, i) => ({ id: `${invId}-L${i + 1}`, description: l[0], qty: l[1], unitPrice: l[2] }));
}

export function totals(lines: LineItem[], taxRate: number) {
  const subtotal = round2(lines.reduce((s, l) => s + l.qty * l.unitPrice, 0));
  const tax = round2(subtotal * taxRate);
  return { subtotal, tax, total: round2(subtotal + tax) };
}
