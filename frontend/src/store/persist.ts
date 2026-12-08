import type { AppData } from './state';

/**
 * The parts of the app state that live in the backend database.
 * UI-only state (role, speed, toasts, processing animations) stays in each browser tab,
 * so two people can view the same data as different roles.
 */
export const PERSISTED_KEYS = [
  'vendors',
  'catalog',
  'invoices',
  'pos',
  'grns',
  'threads',
  'documents',
  'audit',
  'feed',
  'notifications',
  'settings',
  'history',
  'yesterday',
  'counters',
] as const satisfies readonly (keyof AppData)[];

export type PersistedKey = (typeof PERSISTED_KEYS)[number];
export type PersistedData = Pick<AppData, PersistedKey>;

export function pickPersisted(s: AppData): PersistedData {
  const out = {} as Record<PersistedKey, unknown>;
  for (const k of PERSISTED_KEYS) out[k] = s[k];
  return out as PersistedData;
}

/** Empty placeholder used until the backend responds. */
export function emptyData(): AppData {
  return {
    epoch: 0,
    vendors: {},
    catalog: { vendorMeta: {}, newInvoiceTemplates: [] },
    invoices: {},
    pos: {},
    grns: {},
    threads: [],
    documents: [],
    audit: [],
    feed: [],
    notifications: [],
    toasts: [],
    settings: {
      priceTolPct: 2,
      priceTolAmt: 50,
      qtyTolPct: 0,
      autoApproveUnder: 500,
      managerThreshold: 5000,
      dupSensitivity: 'Medium',
      followUpHours: 48,
      autonomy: 'auto',
      templates: {
        price: { name: '', subject: '', body: '' },
        qty: { name: '', subject: '', body: '' },
        grn: { name: '', subject: '', body: '' },
        po: { name: '', subject: '', body: '' },
        duplicate: { name: '', subject: '', body: '' },
      },
    },
    role: 'clerk',
    speed: 1,
    processing: null,
    replyProcessing: null,
    history: { resolvedPerDayBase: [], weeklyResolutionDays: [], weeklySavings: [], vendorExceptionBase: {}, resolvedBase: { n: 0, totalDays: 0 } },
    yesterday: { autoMatchedPct: 0, openExceptions: 0, avgDays: 0, duplicates: 0 },
    counters: { invoice: 2231, po: 7791, grn: 5530, cn: 913, newTpl: 0, doc: 1 },
  };
}
