/**
 * Client for the FastAPI backend (/api/v1; Vite proxies it to port 8000).
 * The app runs in "remote" mode: it loads the workspace, sends every change as a command and polls the revision.
 * "Local" mode (no backend, all logic in the store) is what the store-level and render tests use.
 */
import type { PersistedData } from './persist';
import type { DocType, Notice, RequesterRequest, Role } from '../types';

export interface SampleSetInfo {
  id: string;
  title: string;
  description: string;
  steps: string[];
  expect: string;
  files: { file: string; type: DocType; format: 'pdf' | 'png'; number: string }[];
}

/** Shared flags: `mode` says whether a backend is connected. */
export const syncFlags = {
  mode: 'local' as 'local' | 'remote',
  /** Remote mode: commands in flight, and those plus unsent draft edits (polling waits while this is > 0). */
  inflight: 0,
  pending: 0,
  /** Remote mode: goes up on every local edit not yet sent, so a reload started before it is not applied. */
  localRev: 0,
};
export const isRemote = () => syncFlags.mode === 'remote';

/* ---------------------------------------------------------------------- */
/* FastAPI (/api/v1)                                                       */
/* ---------------------------------------------------------------------- */

let roleSource: () => Role = () => 'clerk';
/** The store tells the client which role this tab is viewing as (sent as X-User-Role until login exists). */
export function setRoleSource(fn: () => Role) {
  roleSource = fn;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function v1call<T>(method: string, path: string, body?: unknown, asRole?: Role): Promise<T> {
  const headers: Record<string, string> = { 'X-User-Role': asRole ?? roleSource() };
  let payload: BodyInit | undefined;
  if (body instanceof FormData) payload = body;
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    payload = JSON.stringify(body);
  }
  const res = await fetch(`/api/v1${path}`, { method, headers, body: payload });
  if (!res.ok) {
    const err = (await res.json().catch(() => null)) as { error?: { message?: string } } | null;
    throw new ApiError(res.status, err?.error?.message ?? `${method} /api/v1${path} failed (${res.status})`);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export interface Answer {
  notice?: Notice;
}
export interface WorkspaceResponse {
  revision: number;
  updatedAt: number | null;
  data: PersistedData;
}
export interface UploadAnswer {
  document: { id: string };
}
export interface ConfirmAnswer extends Answer {
  summary: string;
  rechecked: string[];
  invoice: { invoice: { id: string } } | null;
}

const enc = encodeURIComponent;
const inv = (id: string, rest: string) => `/invoices/${enc(id)}${rest}`;

export const v1 = {
  workspace: () => v1call<WorkspaceResponse>('GET', '/workspace'),
  revision: () => v1call<{ revision: number }>('GET', '/workspace/revision'),
  myRequests: () => v1call<RequesterRequest[]>('GET', '/my-requests'),
  reset: () => v1call<Answer>('POST', '/demo/reset'),
  newInvoice: () => v1call<Answer & { invoice: { invoice: { id: string } } }>('POST', '/demo/invoices'),
  completeProcessing: (id: string) => v1call<Answer>('POST', inv(id, '/processing')),

  approve: (id: string) => v1call<Answer>('POST', inv(id, '/approval'), {}),
  bulkApprove: (ids: string[]) => v1call<Answer>('POST', '/invoices/bulk-approval', { invoiceIds: ids }),
  sendDraft: (id: string) => v1call<Answer>('POST', inv(id, '/email')),
  escalate: (id: string, note: string) => v1call<Answer>('POST', inv(id, '/escalation'), { note }),
  hold: (id: string, reason: string) => v1call<Answer>('POST', inv(id, '/hold'), { reason }),
  releaseHold: (id: string) => v1call<Answer>('DELETE', inv(id, '/hold')),
  reject: (id: string, reason: string) => v1call<Answer>('POST', inv(id, '/recommendation-rejection'), { reason }),
  override: (id: string, action: string, reason: string) => v1call<Answer>('POST', inv(id, '/override'), { action, reason }),
  notDuplicate: (id: string, reason: string) => v1call<Answer>('POST', inv(id, '/not-duplicate'), { reason }),
  updateDraft: (id: string, patch: object) => v1call<Answer>('PATCH', inv(id, '/draft'), patch),
  regenerateDraft: (id: string) => v1call<Answer>('POST', inv(id, '/draft/reset')),

  followUp: (threadId: string) => v1call<Answer>('POST', `/threads/${enc(threadId)}/follow-ups`),
  simulateReply: (threadId: string) => v1call<Answer>('POST', `/threads/${enc(threadId)}/simulated-replies`),
  requesterReply: (threadId: string, note: string) => v1call<Answer>('POST', `/my-requests/${enc(threadId)}/reply`, { note }),
  markThreadRead: (threadId: string) => v1call<void>('POST', `/threads/${enc(threadId)}/read`),
  markNotificationRead: (id: string) => v1call<unknown>('POST', `/notifications/${enc(id)}/read`),
  markAllNotificationsRead: () => v1call<unknown>('POST', '/notifications/read-all'),

  updateSettings: (patch: object, label: string) => v1call<Answer>('PATCH', '/settings', { ...patch, label }),
  updateTemplate: (key: string, tpl: object) => v1call<Answer>('PUT', `/settings/templates/${enc(key)}`, tpl),

  upload: (file: Blob, name: string, type?: DocType) => {
    const fd = new FormData();
    fd.append('file', file, name);
    if (type) fd.append('type', type);
    return v1call<UploadAnswer>('POST', '/documents', fd);
  },
  confirmDocument: (docId: string, form: object) => v1call<ConfirmAnswer>('POST', `/documents/${enc(docId)}/confirmation`, form),
  discardDocument: (docId: string, reason: string) => v1call<Answer>('POST', `/documents/${enc(docId)}/discard`, { reason }),
  samples: () => v1call<SampleSetInfo[]>('GET', '/samples'),
  sampleFile: async (name: string): Promise<Blob> => {
    const res = await fetch(`/api/v1/samples/${enc(name)}`, { headers: { 'X-User-Role': roleSource() } });
    if (!res.ok) throw new ApiError(res.status, `Sample ${name} not found`);
    return res.blob();
  },
  documentFile: async (docId: string): Promise<Blob> => {
    const res = await fetch(`/api/v1/documents/${enc(docId)}/file`, { headers: { 'X-User-Role': roleSource() } });
    if (!res.ok) throw new ApiError(res.status, `File of ${docId} not found`);
    return res.blob();
  },
};
