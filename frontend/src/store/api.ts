/** Thin client for the prototype backend (server/index.ts). Vite proxies /api to it in dev and preview. */
import type { PersistedData } from './persist';
import type { DocType, UploadResult } from '../types';

export interface SampleSetInfo {
  id: string;
  title: string;
  description: string;
  steps: string[];
  expect: string;
  files: { file: string; type: DocType; format: 'pdf' | 'png'; number: string }[];
}

export interface StateResponse {
  version: number;
  updatedAt: string;
  seededAt: string;
  data: PersistedData;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, { headers: { 'Content-Type': 'application/json' }, ...init });
  if (!res.ok) throw new Error(`${init?.method ?? 'GET'} /api${path} failed: ${res.status} ${res.statusText}`);
  return (await res.json()) as T;
}

export const api = {
  getState: () => call<StateResponse>('/state'),
  getVersion: () => call<{ version: number; updatedAt: string }>('/version'),
  saveState: (data: PersistedData, baseVersion: number) => call<{ version: number; updatedAt: string }>('/state', { method: 'PUT', body: JSON.stringify({ baseVersion, data }) }),
  reset: () => call<StateResponse>('/reset', { method: 'POST' }),
  /** Upload one file; the backend stores and reads it. No record is created until a person confirms it. */
  uploadDocument: async (file: Blob, name: string): Promise<UploadResult> => {
    const res = await fetch('/api/documents/upload', {
      method: 'POST',
      headers: { 'Content-Type': file.type || 'application/octet-stream', 'X-File-Name': encodeURIComponent(name) },
      body: file,
    });
    if (!res.ok) {
      const msg = await res.json().catch(() => null);
      throw new Error((msg as { error?: string } | null)?.error ?? `Upload failed (${res.status})`);
    }
    return (await res.json()) as UploadResult;
  },
  samples: () => call<SampleSetInfo[]>('/samples'),
  /** Fetches a sample document as a file, so it can go through the normal upload. */
  sampleFile: async (name: string): Promise<Blob> => {
    const res = await fetch(`/api/samples/${encodeURIComponent(name)}`);
    if (!res.ok) throw new Error(`Sample ${name} not found`);
    return res.blob();
  },
};

/** URL of an uploaded or sample file, for preview and download. */
export const fileUrl = (fileId: string) => `/api/files/${encodeURIComponent(fileId)}`;

/** Shared flag so applying server data does not trigger a save back to the server. */
export const syncFlags = { applyingRemote: false };
