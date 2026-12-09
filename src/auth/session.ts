import type { Role } from '../types';
import { USERS } from '../data/people';

export type AccountStatus = 'pending' | 'active' | 'rejected';
export interface AuthUser {
  id: string;
  name: string;
  email: string;
  role: Role;
  status: AccountStatus;
  createdAt: string;
  decidedBy?: string;
  decidedAt?: string;
}

const KEY = 'ap-session-token';
export const getToken = () => localStorage.getItem(KEY);
export const setToken = (t: string | null) => (t ? localStorage.setItem(KEY, t) : localStorage.removeItem(KEY));

/** Fired when the server rejects the token, so the app can return to the sign-in screen. */
export const UNAUTHORIZED_EVENT = 'ap-unauthorized';

export class ApiError extends Error {
  constructor(message: string, public status: number, public code?: string) {
    super(message);
  }
}

export async function authFetch<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (init.json !== undefined) {
    headers.set('Content-Type', 'application/json');
    init.body = JSON.stringify(init.json);
  }
  const res = await fetch(`/api${path}`, { ...init, headers });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 && token) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    throw new ApiError(body?.error ?? `${res.status} ${res.statusText}`, res.status, body?.code);
  }
  return body as T;
}

/**
 * The audit trail and drafts attribute actions to USERS[role]. After sign-in we overwrite that
 * persona with the real signed-in person so "Acting as" and audit entries show their name.
 */
export function applyIdentity(u: AuthUser) {
  const parts = u.name.trim().split(/\s+/);
  const p = USERS[u.role];
  p.name = u.name;
  p.first = parts[0];
  p.initials = (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase();
  p.email = u.email;
  p.label = `${u.name} (${p.title.replace(' (view only)', '')})`;
}
