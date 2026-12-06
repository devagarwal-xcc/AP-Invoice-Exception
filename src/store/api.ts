/** Thin client for the prototype backend (server/index.ts). Vite proxies /api to it in dev and preview. */
import type { PersistedData } from './persist';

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
};

/** Shared flag so applying server data does not trigger a save back to the server. */
export const syncFlags = { applyingRemote: false };
