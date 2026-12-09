import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { authFetch, getToken, setToken, type AuthUser } from './session';
import type { Role } from '../types';

export const useMe = () =>
  useQuery({
    queryKey: ['me'],
    enabled: !!getToken(),
    retry: false,
    staleTime: 60_000,
    queryFn: () => authFetch<{ user: AuthUser }>('/auth/me').then((r) => r.user),
  });

export function useLogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { email: string; password: string }) => authFetch<{ user: AuthUser; token: string }>('/auth/login', { method: 'POST', json: v }),
    onSuccess: (r) => {
      setToken(r.token);
      qc.setQueryData(['me'], r.user);
    },
  });
}

export function useSignup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { name: string; email: string; password: string; role: Role; managerCode?: string }) =>
      authFetch<{ user: AuthUser; token?: string }>('/auth/signup', { method: 'POST', json: v }),
    onSuccess: (r) => {
      if (r.token) {
        setToken(r.token);
        qc.setQueryData(['me'], r.user);
      }
    },
  });
}

export function useLogout() {
  const qc = useQueryClient();
  return () => {
    void authFetch('/auth/logout', { method: 'POST' }).catch(() => undefined);
    setToken(null);
    qc.clear();
    window.location.hash = '/';
    window.location.reload();
  };
}

export const useAccounts = (enabled: boolean) =>
  useQuery({ queryKey: ['accounts'], enabled, refetchInterval: 5000, queryFn: () => authFetch<AuthUser[]>('/auth/users') });

export function useDecideAccount() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; action: 'approve' | 'reject' }) => authFetch<AuthUser>(`/auth/users/${v.id}/${v.action}`, { method: 'POST' }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['accounts'] }),
  });
}
