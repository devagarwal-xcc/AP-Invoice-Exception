import type { Currency } from '../types';

export const FX: Record<Currency, number> = { USD: 1, EUR: 1.08, GBP: 1.27 };
export const CURRENCY_SYMBOL: Record<Currency, string> = { USD: '$', EUR: '€', GBP: '£' };

export const HOUR = 3_600_000;
export const DAY = 24 * HOUR;

export const round2 = (n: number) => Math.round(n * 100) / 100;
export const toUSD = (amount: number, currency: Currency) => amount * FX[currency];

const fmtCache: Record<string, Intl.NumberFormat> = {};
export function fmtMoney(amount: number, currency: Currency = 'USD', opts: { compact?: boolean; noCents?: boolean } = {}) {
  const key = `${currency}-${opts.compact ? 'c' : ''}-${opts.noCents ? 'n' : ''}`;
  if (!fmtCache[key]) {
    fmtCache[key] = new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency,
      notation: opts.compact ? 'compact' : 'standard',
      minimumFractionDigits: opts.noCents || opts.compact ? 0 : 2,
      maximumFractionDigits: opts.compact ? 1 : opts.noCents ? 0 : 2,
    });
  }
  return fmtCache[key].format(amount);
}

export function fmtUnit(amount: number, currency: Currency) {
  const digits = Math.abs(amount * 100 - Math.round(amount * 100)) > 1e-6 ? 3 : 2;
  return new Intl.NumberFormat('en-US', { style: 'currency', currency, minimumFractionDigits: 2, maximumFractionDigits: digits }).format(amount);
}

export const fmtNum = (n: number, digits = 0) =>
  n.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });

export const fmtPct = (n: number, digits = 1, signed = true) => `${signed && n > 0 ? '+' : ''}${n.toFixed(digits)}%`;

export function fmtAge(ms: number) {
  const mins = Math.max(0, Math.floor(ms / 60000));
  if (mins < 60) return `${mins}m`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ${mins % 60}m`;
  const days = Math.floor(hours / 24);
  return `${days}d ${hours % 24}h`;
}

export function fmtDate(ts: number) {
  return new Date(ts).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}
export function fmtDateShort(ts: number) {
  return new Date(ts).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}
export function fmtTime(ts: number) {
  return new Date(ts).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
}
export function fmtDateTime(ts: number) {
  const d = new Date(ts);
  return `${d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short' })} ${fmtTime(ts)}`;
}
export function fmtRelative(ts: number, now = Date.now()) {
  const diff = now - ts;
  if (diff < 45_000) return 'just now';
  if (diff < HOUR) return `${Math.round(diff / 60000)}m ago`;
  if (diff < DAY) return `${Math.round(diff / HOUR)}h ago`;
  return `${Math.round(diff / DAY)}d ago`;
}
export function isoDay(ts: number) {
  const d = new Date(ts);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
export function startOfDay(ts: number) {
  const d = new Date(ts);
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}

export function fxNote(currency: Currency) {
  return currency === 'USD' ? 'Amount in USD' : `Converted at fixed demo rate ${currency}→USD ${FX[currency].toFixed(2)}`;
}
