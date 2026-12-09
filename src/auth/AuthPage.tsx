import { useState, type FormEvent } from 'react';
import { CheckCircle2, Clock, Loader2, ShieldCheck } from 'lucide-react';
import { Wordmark } from '../components/Sidebar';
import { Button, Field, Glow, cx } from '../components/ui';
import { useLogin, useSignup } from './hooks';
import type { Role } from '../types';

const ROLES: { value: Role; title: string; blurb: string }[] = [
  { value: 'clerk', title: 'AP Clerk', blurb: 'Works exceptions. Needs manager approval.' },
  { value: 'manager', title: 'AP Manager', blurb: 'Approvals, settings, access requests.' },
  { value: 'requester', title: 'Requester / Buyer', blurb: 'Communication section only.' },
];

const DEMO = [
  ['Manager', 'daniel.weber@northwind-mfg.com', 'Manager@123'],
  ['Clerk', 'priya.sharma@northwind-mfg.com', 'Clerk@123'],
  ['Requester', 'sophie.martin@northwind-mfg.com', 'Buyer@123'],
];

export function AuthPage() {
  const [mode, setMode] = useState<'login' | 'signup'>('login');
  const [form, setForm] = useState({ name: '', email: '', password: '', role: 'clerk' as Role, managerCode: '' });
  const [pending, setPending] = useState<string | null>(null);
  const login = useLogin();
  const signup = useSignup();
  const busy = login.isPending || signup.isPending;
  const err = (mode === 'login' ? login.error : signup.error) as (Error & { code?: string }) | null;
  const set = (k: keyof typeof form, v: string) => setForm((f) => ({ ...f, [k]: v }));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setPending(null);
    if (mode === 'login') {
      login.mutate({ email: form.email, password: form.password });
    } else {
      signup.mutate(
        { name: form.name, email: form.email, password: form.password, role: form.role, managerCode: form.role === 'manager' ? form.managerCode : undefined },
        { onSuccess: (r) => !r.token && setPending('Account created. A manager must approve your clerk access before you can sign in.') },
      );
    }
  };

  return (
    <div className="glow-wrap relative flex h-full items-center justify-center overflow-y-auto p-6">
      <Glow />
      <div className="card relative w-[460px] max-w-full p-8 shadow-pop">
        <Wordmark />
        <h1 className="mt-5 text-[24px] font-extrabold">{mode === 'login' ? 'Sign in' : 'Create your account'}</h1>
        <p className="mt-1 text-[13px] text-muted">AP Invoice Exception Agent · Northwind Manufacturing</p>

        {pending ? (
          <div className="mt-5 rounded-card border border-warn-fg/30 bg-warn-bg p-4 text-[13px] text-warn-fg">
            <div className="flex items-center gap-2 font-semibold"><Clock size={16} /> Waiting for approval</div>
            <p className="mt-1">{pending}</p>
            <Button className="mt-3" size="sm" onClick={() => { setPending(null); setMode('login'); }}>Back to sign in</Button>
          </div>
        ) : (
          <form onSubmit={submit} className="mt-5 space-y-3.5">
            {mode === 'signup' && (
              <>
                <div><span className="mb-1.5 block text-[12.5px] font-medium text-ink">I am a</span>
                  <div className="grid grid-cols-3 gap-2">
                    {ROLES.map((r) => (
                      <button
                        type="button"
                        key={r.value}
                        onClick={() => set('role', r.value)}
                        className={cx('rounded-ctl border px-2.5 py-2 text-left transition-colors', form.role === r.value ? 'border-primary bg-primary-soft' : 'border-line bg-surface hover:border-line-strong')}
                      >
                        <span className="block text-[12.5px] font-semibold text-ink">{r.title}</span>
                        <span className="mt-0.5 block text-[11px] leading-snug text-muted">{r.blurb}</span>
                      </button>
                    ))}
                  </div>
                </div>
                <Field label="Full name">
                  <input className="input" value={form.name} onChange={(e) => set('name', e.target.value)} required autoComplete="name" />
                </Field>
              </>
            )}
            <Field label="Work email">
              <input className="input" type="email" value={form.email} onChange={(e) => set('email', e.target.value)} required autoComplete="email" />
            </Field>
            <Field label="Password" hint={mode === 'signup' ? 'At least 8 characters' : undefined}>
              <input className="input" type="password" value={form.password} onChange={(e) => set('password', e.target.value)} required minLength={mode === 'signup' ? 8 : 1} autoComplete={mode === 'login' ? 'current-password' : 'new-password'} />
            </Field>
            {mode === 'signup' && form.role === 'manager' && (
              <Field label="Manager sign-up code" hint="Ask your administrator. Prevents anyone self-registering as a manager.">
                <input className="input" value={form.managerCode} onChange={(e) => set('managerCode', e.target.value)} required />
              </Field>
            )}
            {mode === 'signup' && form.role === 'clerk' && (
              <p className="flex items-start gap-2 rounded-ctl bg-subtle px-3 py-2 text-[12px] text-muted"><ShieldCheck size={14} className="mt-0.5 shrink-0 text-primary" /> Clerk accounts are activated only after an AP Manager approves them.</p>
            )}
            {err && (
              <p role="alert" className={cx('rounded-ctl px-3 py-2 text-[12.5px]', err.code === 'pending' ? 'bg-warn-bg text-warn-fg' : 'bg-bad-bg text-bad-fg')}>
                {err.message}
              </p>
            )}
            <Button type="submit" variant="primary" size="lg" className="w-full" disabled={busy}>
              {busy ? <Loader2 size={16} className="animate-spin" /> : null}
              {mode === 'login' ? 'Sign in' : 'Sign up'}
            </Button>
            <p className="text-center text-[13px] text-muted">
              {mode === 'login' ? 'New here?' : 'Already have an account?'}{' '}
              <button type="button" className="font-medium text-primary hover:underline" onClick={() => { login.reset(); signup.reset(); setMode(mode === 'login' ? 'signup' : 'login'); }}>
                {mode === 'login' ? 'Create an account' : 'Sign in'}
              </button>
            </p>
          </form>
        )}

        {mode === 'login' && !pending && (
          <div className="mt-5 rounded-ctl border border-dashed border-line-strong p-3">
            <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted"><CheckCircle2 size={12} /> Prototype demo accounts</div>
            {DEMO.map(([r, e, p]) => (
              <button key={e} type="button" onClick={() => setForm((f) => ({ ...f, email: e, password: p }))} className="flex w-full justify-between gap-2 rounded px-1 py-1 text-left text-[12px] hover:bg-subtle">
                <span className="font-medium text-ink">{r}</span>
                <span className="truncate font-mono text-[11px] text-muted">{e}</span>
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
