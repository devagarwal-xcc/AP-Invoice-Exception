import { useEffect, useState } from 'react';
import { useRoute } from './router';
import { useStore } from './store/store';
import { Sidebar } from './components/Sidebar';
import { TopBar } from './components/TopBar';
import { ProcessingCard, Toaster } from './components/Overlays';
import { ChatLauncher } from './components/ChatLauncher';
import { UploadPage } from './pages/Upload';
import { DocumentReview } from './pages/DocumentReview';
import { ApprovalsPage } from './pages/Approvals';
import { AuthPage } from './auth/AuthPage';
import { useMe } from './auth/hooks';
import { applyIdentity, getToken, setToken, UNAUTHORIZED_EVENT, type AuthUser } from './auth/session';
import { useQueryClient } from '@tanstack/react-query';
import { Dashboard } from './pages/Dashboard';
import { InboxPage } from './pages/Inbox';
import { QueuePage } from './pages/Queue';
import { InvoiceDetail } from './pages/InvoiceDetail';
import { Communications } from './pages/Communications';
import { SettingsPage } from './pages/Settings';
import { Reports } from './pages/Reports';
import { RequesterInbox } from './pages/RequesterInbox';
import { canAccess, sectionForSegment } from './permissions';
import { connectBackend } from './store/sync';
import { Button, Glow } from './components/ui';
import { Loader2, ServerCrash } from 'lucide-react';

function Workspace() {
  const route = useRoute();
  const [collapsed, setCollapsed] = useState(false);
  const epoch = useStore((s) => s.epoch);
  const role = useStore((s) => s.role);
  const loaded = useStore((s) => s.loaded);
  const loadError = useStore((s) => s.loadError);

  useEffect(() => {
    void connectBackend();
  }, []);

  // Seeded "Processing" invoices finish in the background so the demo feels live.
  useEffect(() => {
    const speed = useStore.getState().speed;
    const timers = [
      setTimeout(() => useStore.getState().completeSeedProcessing('INV-2228'), 16000 / speed),
      setTimeout(() => useStore.getState().completeSeedProcessing('INV-2229'), 32000 / speed),
    ];
    return () => timers.forEach(clearTimeout);
  }, [epoch]);

  const [first, second] = route.segments;
  let page: JSX.Element;
  switch (first) {
    case undefined:
      page = <Dashboard />;
      break;
    case 'inbox':
      page = <InboxPage />;
      break;
    case 'queue':
      page = <QueuePage />;
      break;
    case 'invoice':
      page = <InvoiceDetail key={second} id={second ?? ''} edit={route.query.get('edit') === '1'} />;
      break;
    case 'communications':
      page = <Communications threadId={second} />;
      break;
    case 'settings':
      page = <SettingsPage />;
      break;
    case 'reports':
      page = <Reports />;
      break;
    case 'upload':
      page = second ? <DocumentReview key={second} id={second} /> : <UploadPage />;
      break;
    case 'approvals':
      page = <ApprovalsPage />;
      break;
    default:
      page = <Dashboard />;
  }

  if (!loaded) {
    return (
      <div className="glow-wrap relative flex h-full items-center justify-center overflow-hidden">
        <Glow />
        <div className="card w-[440px] p-8 text-center shadow-pop">
          {loadError ? (
            <>
              <span className="mx-auto flex h-11 w-11 items-center justify-center rounded-full bg-bad-bg text-bad-fg">
                <ServerCrash size={20} />
              </span>
              <h2 className="mt-3 text-[18px] font-bold">Backend not reachable</h2>
              <p className="mt-1.5 text-[13px] leading-relaxed text-muted">
                The app loads its data from the prototype backend on port 4000. Start everything with <code className="rounded bg-subtle px-1 font-mono text-[12px]">npm run dev</code>, then retry.
              </p>
              <p className="mt-2 font-mono text-[11px] text-label">{loadError}</p>
              <Button variant="primary" className="mt-4" onClick={() => void connectBackend()}>
                Retry
              </Button>
            </>
          ) : (
            <>
              <Loader2 size={22} className="mx-auto animate-spin text-primary" />
              <p className="mt-3 text-[13.5px] text-muted">Loading data from the backend…</p>
            </>
          )}
        </div>
      </div>
    );
  }

  // Sophie (Requester) is view-only: she only ever sees her own mailbox.
  if (role === 'requester') page = <RequesterInbox />;
  // Direct URL access: unauthorised sections fall back to the role's home page.
  else if (!canAccess(role, sectionForSegment(first))) page = <Dashboard />;

  return (
    <div className="flex h-full overflow-hidden">
      <Sidebar path={route.path} collapsed={collapsed} onToggle={() => setCollapsed((c) => !c)} />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar />
        <main id="main-scroll" className="thin-scroll flex-1 overflow-y-auto">
          {page}
        </main>
      </div>
      <ProcessingCard />
      <Toaster />
      {role !== 'requester' && <ChatLauncher />}
    </div>
  );
}

/** Shows the sign-in screen until a valid, approved session exists, then mounts the workspace. */
export default function App() {
  const qc = useQueryClient();
  const hasToken = !!getToken();
  const me = useMe();

  useEffect(() => {
    const out = () => {
      setToken(null);
      qc.clear();
      window.location.reload();
    };
    window.addEventListener(UNAUTHORIZED_EVENT, out);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, out);
  }, [qc]);

  if (hasToken && me.isLoading) {
    return (
      <div className="flex h-full items-center justify-center">
        <Loader2 size={22} className="animate-spin text-primary" />
      </div>
    );
  }
  const user: AuthUser | undefined = hasToken ? me.data : undefined;
  if (!user) return <AuthPage />;

  // Role comes from the account, never from a client-side switcher.
  applyIdentity(user);
  if (useStore.getState().role !== user.role) useStore.setState({ role: user.role });
  return <Workspace key={user.id} />;
}
