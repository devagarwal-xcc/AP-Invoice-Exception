import type { AppData } from './state';
import type { ExceptionType, Invoice, Role } from '../types';
import { amountUSD, creditUSD, discountCapturedUSD, isOpen, primaryAction, priority } from '../agent/engine';
import { DAY, startOfDay } from '../agent/format';

export const EXCEPTION_TYPES: ExceptionType[] = ['Price variance', 'Qty mismatch', 'Missing GRN', 'Missing PO', 'Duplicate'];

export function closureTime(inv: Invoice): number | undefined {
  if (inv.status === 'Resolved' || inv.status === 'Rejected') return inv.resolvedAt;
  if (inv.status === 'Matched' && inv.approval) return inv.approvedAt;
  return undefined;
}

export function computeKpis(s: AppData, now: number) {
  const all = Object.values(s.invoices);
  const today = all.filter((i) => i.receivedAt >= now - DAY).length;
  const yesterdayCount = all.filter((i) => i.receivedAt < now - DAY && i.receivedAt >= now - 2 * DAY).length;
  const done = all.filter((i) => i.status !== 'Processing');
  const autoMatchedPct = (done.filter((i) => !i.hadException).length / Math.max(1, done.length)) * 100;
  const openExceptions = all.filter((i) => i.status === 'Exception' || i.status === 'On hold').length;

  const resolvedLive = all.filter((i) => i.hadException && (i.status === 'Resolved' || i.status === 'Rejected' || (i.status === 'Matched' && i.approval)));
  let totalDays = s.history.resolvedBase.totalDays;
  let n = s.history.resolvedBase.n;
  for (const i of resolvedLive) {
    const t = closureTime(i);
    if (t) {
      totalDays += (t - i.receivedAt) / DAY;
      n++;
    }
  }
  const avgDays = totalDays / Math.max(1, n);

  let discounts = 0;
  let discountsToday = 0;
  let credits = 0;
  let creditsToday = 0;
  for (const i of all) {
    const d = discountCapturedUSD(i);
    discounts += d;
    const t = i.approvedAt ?? i.resolvedAt;
    if (d && t && t >= now - DAY) discountsToday += d;
    const c = creditUSD(i);
    credits += c;
    if (c && i.creditNote && i.creditNote.recordedAt >= now - DAY) creditsToday += c;
  }
  const duplicates = all.filter((i) => i.status === 'Rejected' && i.duplicateOf).length;

  return {
    invoicesToday: today,
    invoicesYesterday: yesterdayCount,
    autoMatchedPct,
    openExceptions,
    avgDays,
    savings: discounts + credits,
    discounts,
    credits,
    savingsToday: discountsToday + creditsToday,
    duplicates,
  };
}

export function queueItems(s: AppData, role: Role, now: number) {
  const open = Object.values(s.invoices).filter(isOpen);
  const sorted = open
    .map((inv) => ({ inv, priority: priority(inv, now), action: primaryAction(inv, role) }))
    .sort((a, b) => b.priority - a.priority);
  return sorted.map((x, idx) => ({ ...x, rank: idx + 1 }));
}

export type QueueItem = ReturnType<typeof queueItems>[number];

export function needsAttention(s: AppData, role: Role, now: number) {
  const items = queueItems(s, role, now).filter((q) => {
    if (q.inv.awaitingReply) return false;
    if (role === 'clerk' && (q.inv.escalated || q.inv.cls?.requiresManager)) return false;
    return true;
  });
  const high = items.filter((q) => amountUSD(q.inv) > s.settings.managerThreshold || now - q.inv.receivedAt > 48 * 3_600_000);
  return { count: items.length, high: high.length, managerPending: items.filter((q) => q.inv.escalated).length };
}

export function exceptionsByType(s: AppData) {
  const open = Object.values(s.invoices).filter((i) => (i.status === 'Exception' || i.status === 'On hold') && i.exceptionType);
  return EXCEPTION_TYPES.map((t) => ({ name: t, value: open.filter((i) => i.exceptionType === t).length }));
}

export function resolvedPerDay(s: AppData, now: number) {
  const out: { day: string; label: string; resolved: number }[] = [];
  const today0 = startOfDay(now);
  const all = Object.values(s.invoices).filter((i) => i.hadException);
  for (let k = 13; k >= 0; k--) {
    const d0 = today0 - k * DAY;
    const d1 = d0 + DAY;
    const live = all.filter((i) => {
      const t = closureTime(i);
      return t !== undefined && t >= d0 && t < d1;
    }).length;
    const base = s.history.resolvedPerDayBase[13 - k] ?? 0;
    const date = new Date(d0);
    out.push({
      day: String(d0),
      label: k === 0 ? 'Today' : date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }),
      resolved: base + live,
    });
  }
  return out;
}

export function acceptance(s: AppData) {
  let accepted = 0;
  let overridden = 0;
  let rejected = 0;
  for (const a of s.audit) {
    if (a.outcome === 'accepted') accepted++;
    else if (a.outcome === 'overridden') overridden++;
    else if (a.outcome === 'rejected') rejected++;
  }
  const total = accepted + overridden + rejected;
  return { accepted, overridden, rejected, total, rate: total ? (accepted / total) * 100 : 0 };
}

export function weeklyReports(s: AppData, now: number) {
  const k = computeKpis(s, now);
  const all = Object.values(s.invoices);
  const weekAgo = now - 7 * DAY;
  let disc = 0;
  let cred = 0;
  for (const i of all) {
    const d = discountCapturedUSD(i);
    const t = i.approvedAt ?? i.resolvedAt;
    if (d && t && t >= weekAgo) disc += d;
    if (i.creditNote && i.creditNote.recordedAt >= weekAgo) cred += creditUSD(i);
  }
  const savings = s.history.weeklySavings.map((w, idx) => {
    const isCurrent = idx === s.history.weeklySavings.length - 1;
    return {
      week: isCurrent ? 'This wk' : `W-${s.history.weeklySavings.length - 1 - idx}`,
      discounts: Math.round(isCurrent ? disc : w.discounts),
      credits: Math.round(isCurrent ? cred : w.credits),
    };
  });
  const resolution = s.history.weeklyResolutionDays.map((d, idx) => {
    const isCurrent = idx === s.history.weeklyResolutionDays.length - 1;
    return { week: isCurrent ? 'This wk' : `W-${s.history.weeklyResolutionDays.length - 1 - idx}`, days: Number((isCurrent ? (d + k.avgDays) / 2 : d).toFixed(2)) };
  });
  const vendorCounts: Record<string, number> = { ...s.history.vendorExceptionBase };
  for (const i of all) if (i.hadException) vendorCounts[i.vendorId] = (vendorCounts[i.vendorId] ?? 0) + 1;
  const topVendors = Object.entries(vendorCounts)
    .map(([id, count]) => ({ id, name: s.vendors[id].name, count }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 5);
  const totalSavings = savings.reduce((x, w) => x + w.discounts + w.credits, 0);
  return { savings, resolution, topVendors, totalSavings };
}

export function unreadThreads(s: AppData) {
  return s.threads.filter((t) => t.unread).length;
}
