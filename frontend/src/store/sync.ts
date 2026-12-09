/**
 * Keeps this browser tab in step with the backend.
 * - On start: load the workspace from GET /api/v1/workspace.
 * - Every few seconds: if someone else (another tab, another user, an incoming email) changed it, load the new version.
 * The browser never writes the whole workspace back: every change is a server command (see store.ts "server mode"),
 * so the server decides, applies the real role, and keeps the audit trail.
 */
import { useStore } from './store';
import { api, syncFlags } from './api';

const POLL_MS = 2500;

let started = false;

/** Something the user is doing must not be overwritten by a poll: an animation, or a draft edit not yet saved. */
function busy() {
  const st = useStore.getState();
  return syncFlags.pendingWrites > 0 || (!!st.processing && !st.processing.done) || (!!st.replyProcessing && st.replyProcessing.phase !== 'done');
}

async function poll() {
  const st = useStore.getState();
  if (!st.loaded || busy()) return;
  try {
    const { version } = await api.getVersion();
    if (version > useStore.getState().serverVersion && !busy()) {
      const res = await api.getState();
      if (!busy() && res.version > useStore.getState().serverVersion) useStore.getState().hydrate(res.data, res.version);
    }
    if (useStore.getState().syncStatus === 'error') useStore.setState({ syncStatus: 'idle' });
  } catch {
    useStore.setState({ syncStatus: 'error' });
  }
}

export async function connectBackend() {
  try {
    const res = await api.getState();
    useStore.getState().hydrate(res.data, res.version, { newEpoch: true });
    useStore.setState({ serverMode: true });
  } catch (e) {
    useStore.setState({ loadError: (e as Error).message });
    return;
  }
  if (started) return;
  started = true;
  setInterval(() => void poll(), POLL_MS);
}
