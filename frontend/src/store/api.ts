/** Thin client for the backend (../backend). Vite proxies /api to it in dev and preview. */
import type { PersistedData } from './persist';
import { getToken, UNAUTHORIZED_EVENT } from '../auth/session';

export interface StateResponse {
  version: number;
  updatedAt: string;
  seededAt: string;
  data: PersistedData;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  const res = await fetch(`/api${path}`, { headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) }, ...init });
  if (res.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  if (!res.ok) throw new Error(`${init?.method ?? 'GET'} /api${path} failed: ${res.status} ${res.statusText}`);
  return (await res.json()) as T;
}

export const api = {
  getState: () => call<StateResponse>('/v1/workspace'),
  getVersion: () => call<{ version: number; updatedAt: string }>('/v1/workspace/version'),
  saveState: (data: PersistedData, baseVersion: number) => call<{ version: number; updatedAt: string }>('/v1/workspace', { method: 'PUT', body: JSON.stringify({ baseVersion, data }) }),
  reset: () => call<StateResponse>('/v1/workspace/resets', { method: 'POST' }),
};

/** Shared flag so applying server data does not trigger a save back to the server. */
export const syncFlags = { applyingRemote: false };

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
    const res = await fetch(`/api/v1/documents?${qs}`, { method: 'POST', body: blob, headers: { 'Content-Type': 'application/octet-stream', Authorization: `Bearer ${getToken() ?? ''}` } });
    const body = await res.json().catch(() => ({}));
    if (res.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    if (!res.ok) throw new Error(body?.error ?? `Upload failed (${res.status})`);
    return body as UploadedDocument;
  },
};
