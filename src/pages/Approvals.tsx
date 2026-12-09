import { Check, Loader2, UserCheck, X } from 'lucide-react';
import { useAccounts, useDecideAccount } from '../auth/hooks';
import { Badge, Button, Card, EmptyState, MonoLabel } from '../components/ui';
import { fmtRelative } from '../agent/format';

export function ApprovalsPage() {
  const { data, isLoading, error } = useAccounts(true);
  const decide = useDecideAccount();
  const clerks = (data ?? []).filter((u) => u.role === 'clerk');
  const pending = clerks.filter((u) => u.status === 'pending');
  const decided = clerks.filter((u) => u.status !== 'pending');

  return (
    <div className="space-y-6 px-8 py-8">
      <div>
        <MonoLabel>Manager · Access requests</MonoLabel>
        <h1 className="mt-2 text-[30px] font-extrabold">Clerk access approvals</h1>
        <p className="mt-1 text-[14px] text-muted">A clerk can sign in only after a manager approves their account.</p>
      </div>
      {isLoading && <Loader2 className="animate-spin text-primary" />}
      {error && <p className="text-bad-fg">{(error as Error).message}</p>}
      <Card title={`Waiting for approval (${pending.length})`} pad={false}>
        {pending.length === 0 ? (
          <EmptyState icon={<UserCheck size={20} />} title="No pending requests" body="New clerk sign-ups appear here." />
        ) : (
          <ul>
            {pending.map((u) => (
              <li key={u.id} className="flex items-center justify-between gap-4 border-b border-line px-5 py-3 last:border-0">
                <div>
                  <div className="text-[14px] font-semibold text-ink">{u.name}</div>
                  <div className="text-[12.5px] text-muted">{u.email} · requested {fmtRelative(Date.parse(u.createdAt))}</div>
                </div>
                <div className="flex gap-2">
                  <Button size="sm" variant="destructive" icon={<X size={14} />} disabled={decide.isPending} onClick={() => decide.mutate({ id: u.id, action: 'reject' })}>Decline</Button>
                  <Button size="sm" variant="primary" icon={<Check size={14} />} disabled={decide.isPending} onClick={() => decide.mutate({ id: u.id, action: 'approve' })}>Approve</Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>
      {decided.length > 0 && (
        <Card title="Decided" pad={false}>
          <ul>
            {decided.map((u) => (
              <li key={u.id} className="flex items-center justify-between gap-4 border-b border-line px-5 py-3 last:border-0">
                <div>
                  <div className="text-[14px] font-semibold text-ink">{u.name}</div>
                  <div className="text-[12.5px] text-muted">{u.email}{u.decidedBy ? ` · by ${u.decidedBy}` : ''}</div>
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone={u.status === 'active' ? 'green' : 'red'}>{u.status === 'active' ? 'Approved' : 'Declined'}</Badge>
                  {u.status === 'active' ? (
                    <Button size="sm" variant="ghost" onClick={() => decide.mutate({ id: u.id, action: 'reject' })}>Revoke</Button>
                  ) : (
                    <Button size="sm" variant="ghost" onClick={() => decide.mutate({ id: u.id, action: 'approve' })}>Approve</Button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}
