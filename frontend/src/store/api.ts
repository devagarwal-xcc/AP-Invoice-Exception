/** Thin client for the backend (../backend). Vite proxies /api to it in dev and preview. */
import type { PersistedData } from './persist';
import { getToken, UNAUTHORIZED_EVENT } from '../auth/session';

export interface StateResponse {
  version: number;
  updatedAt: string;
  seededAt: string;
  data: PersistedData;
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getToken();
  const { headers: extra, ...rest } = init;
  const res = await fetch(`/api${path}`, { ...rest, headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(extra as Record<string, string> | undefined) } });
  if (res.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as { error?: string };
    throw new Error(body.error ?? `${init?.method ?? 'GET'} /api${path} failed: ${res.status} ${res.statusText}`);
  }
  return (await res.json()) as T;
}

export interface CommandResult {
  version: number;
  data: PersistedData;
  toasts: { tone: 'success' | 'info' | 'warning' | 'error'; title: string; message?: string }[];
}
export type InvoiceActionBody = { action: 'approve' | 'send' | 'escalate' | 'hold' | 'release' | 'reject' | 'override' | 'not_duplicate'; reason?: string; note?: string; alt?: 'approve' | 'reject' | 'resolve' };
const newKey = () => (typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`);
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const inflight = new Map<string, Promise<unknown>>();

/**
 * A write request. It carries an Idempotency-Key, so if the network drops and we send it again the server applies it
 * once and replays its answer. An identical request that is already running (a double click) shares that request
 * instead of sending a second one.
 */
const post = <T>(path: string, body?: unknown, method = 'POST'): Promise<T> => {
  const id = `${method} ${path} ${body === undefined ? '' : JSON.stringify(body)}`;
  const running = inflight.get(id);
  if (running) return running as Promise<T>;
  const init = { method, headers: { 'Idempotency-Key': newKey() }, ...(body === undefined ? {} : { body: JSON.stringify(body) }) };
  const p = (async () => {
    try {
      return await call<T>(path, init);
    } catch (e) {
      if (!(e instanceof TypeError)) throw e; // a rejected fetch = the network failed, not a server answer
      await wait(600);
      return await call<T>(path, init); // same key: safe even if the first attempt reached the server
    }
  })().finally(() => inflight.delete(id));
  inflight.set(id, p);
  return p;
};

export const api = {
  /** Decisions run on the server under the signed-in user's real role; each returns the new workspace. */
  invoiceAction: (id: string, body: InvoiceActionBody) => post<CommandResult>(`/v1/invoices/${encodeURIComponent(id)}/actions`, body),
  bulkApprove: (invoiceIds: string[]) => post<CommandResult>('/v1/invoices/bulk-actions', { action: 'approve', invoiceIds }),
  resetDraft: (id: string) => post<CommandResult>(`/v1/invoices/${encodeURIComponent(id)}/draft-resets`),
  putSettings: (patch: Record<string, unknown>) => post<CommandResult>('/v1/settings', patch, 'PUT'),
  demoInvoice: () => post<CommandResult & { invoiceId: string }>('/v1/demo/invoices'),
  processInvoice: (id: string) => post<CommandResult & { result: string; tone: 'success' | 'warning' }>(`/v1/invoices/${encodeURIComponent(id)}/processings`),
  patchDraft: (id: string, patch: Record<string, string>) => post<{ version: number }>(`/v1/invoices/${encodeURIComponent(id)}/draft`, patch, 'PATCH'),
  markThreadRead: (threadId: string) => post<{ version: number }>(`/v1/threads/${threadId}`, { unread: false }, 'PATCH'),
  markNotificationsRead: (ids?: string[]) => post<{ version: number }>('/v1/notifications/reads', ids ? { ids } : {}),
  followUp: (threadId: string) => post<CommandResult>(`/v1/threads/${threadId}/follow-ups`),
  simulatedReply: (threadId: string) => post<CommandResult>(`/v1/threads/${threadId}/simulated-replies`),
  requesterReply: (threadId: string, body: string) => post<CommandResult>(`/v1/threads/${threadId}/replies`, { body }),
  retryDelivery: (threadId: string, messageId: string) => post<CommandResult>(`/v1/threads/${threadId}/messages/${messageId}/deliveries`),
  confirmDocument: (id: string, form: unknown) => post<CommandResult & { ok: boolean; invoiceId?: string }>(`/v1/documents/${encodeURIComponent(id)}/confirmations`, form),
  discardDocument: (id: string, reason: string) => post<CommandResult>(`/v1/documents/${encodeURIComponent(id)}/discards`, { reason }),
  putTemplate: (key: string, tpl: { name: string; subject: string; body: string }) => post<CommandResult>(`/v1/settings/templates/${key}`, tpl, 'PUT'),
  getState: () => call<StateResponse>('/v1/workspace'),
  getVersion: () => call<{ version: number; updatedAt: string }>('/v1/workspace/version'),
  reset: () => call<StateResponse>('/v1/workspace/resets', { method: 'POST' }),
};

/** Shared flag so applying server data does not trigger a save back to the server. */
export const syncFlags = { applyingRemote: false, /** background writes (draft edits) not yet confirmed by the server */ pendingWrites: 0 };

export interface SampleSetInfo {
  id: string;
  title: string;
  description: string;
  steps: string[];
  expect: string;
  files: { file: string; type: import('../types').DocType; number: string; format: 'pdf' | 'png' }[];
}
export interface UploadedDocument {
  id: string;
  fileName: string;
  mime: string;
  size: number;
  sha256: string;
  duplicateOf?: string;
  extraction: import('../types').Extraction;
  /** Set by the backend: the review-list entry plus the new workspace (the upload is registered server-side). */
  document?: import('../types').DocRecord;
  version?: number;
  data?: PersistedData;
  toasts?: CommandResult['toasts'];
}

export const v1 = {
  samples: () => call<SampleSetInfo[]>('/v1/samples'),
  sampleFile: async (file: string) => {
    const res = await fetch(`/api/v1/samples/${encodeURIComponent(file)}`, { headers: { Authorization: `Bearer ${getToken() ?? ''}` } });
    if (!res.ok) throw new Error(`Sample ${file} not found`);
    return res.blob();
  },
  /** Sends one file; the server stores it and reads what it can from it. */
  uploadDocument: async (blob: Blob, name: string, hint?: string): Promise<UploadedDocument> => {
    const qs = new URLSearchParams({ name });
    if (hint) qs.set('hint', hint);
    const send = () => fetch(`/api/v1/documents?${qs}`, { method: 'POST', body: blob, headers: { 'Content-Type': 'application/octet-stream', 'Idempotency-Key': key, Authorization: `Bearer ${getToken() ?? ''}` } });
    const key = newKey();
    // one retry with the same key if the network drops: the server stores the document once either way
    const res = await send().catch(async (e: unknown) => {
      if (!(e instanceof TypeError)) throw e;
      await wait(600);
      return send();
    });
    const body = await res.json().catch(() => ({}));
    if (res.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    if (!res.ok) throw new Error(body?.error ?? `Upload failed (${res.status})`);
    return body as UploadedDocument;
  },
};
