/**
 * Keeps this browser tab and the FastAPI backend in step ("remote" mode).
 *
 * - On start: load the workspace from GET /api/v1/workspace.
 * - Every change is a command the store sends (store.ts `remote`), after which the tab reloads. The server decides;
 *   the browser never saves state.
 * - Every few seconds: if the revision went up (another tab or person changed something) and this tab is not busy
 *   (commands in flight, unsent draft edits, an animation), reload.
 */
import { useStore } from './store';
import { syncFlags, v1 } from './api';

const POLL_MS = 2500;

let started = false;

function busy() {
  const st = useStore.getState();
  return syncFlags.pending > 0 || (!!st.processing && !st.processing.done) || (!!st.replyProcessing && st.replyProcessing.phase !== 'done');
}

async function poll() {
  const st = useStore.getState();
  if (!st.loaded || busy()) return;
  try {
    const revBefore = syncFlags.localRev;
    const { revision } = await v1.revision();
    if (revision > useStore.getState().serverVersion && !busy() && syncFlags.localRev === revBefore) {
      await useStore.getState().refresh();
    }
    if (useStore.getState().syncStatus === 'error') useStore.setState({ syncStatus: 'idle' });
  } catch {
    useStore.setState({ syncStatus: 'error' });
  }
}

export async function connectBackend() {
  syncFlags.mode = 'remote';
  try {
    const res = await v1.workspace();
    useStore.getState().hydrate(res.data, res.revision, { newEpoch: true });
  } catch (e) {
    useStore.setState({ loadError: (e as Error).message });
    return;
  }
  if (started) return;
  started = true;
  setInterval(() => void poll(), POLL_MS);
}
