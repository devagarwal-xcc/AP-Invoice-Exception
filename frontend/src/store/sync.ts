/**
 * Keeps this browser tab and the backend database in step.
 * - On start: load the workspace from GET /api/v1/workspace.
 * - On every change to persisted data: save it (debounced) with PUT /api/v1/workspace.
 * - Every few seconds: if another tab or device saved a newer version, load it.
 * Last write wins: fine for a demo, not for real multi-user editing.
 */
import { useStore } from './store';
import { api, syncFlags } from './api';
import { PERSISTED_KEYS, pickPersisted } from './persist';

const SAVE_DEBOUNCE_MS = 400;
const POLL_MS = 2500;

let started = false;
let saveTimer: ReturnType<typeof setTimeout> | null = null;
let saving = false;
/** Incremented on every local change to persisted data; guards against applying stale server data. */
let localRev = 0;

async function flushSave() {
  saveTimer = null;
  if (saving) {
    scheduleSave();
    return;
  }
  saving = true;
  useStore.setState({ syncStatus: 'saving' });
  try {
    const st = useStore.getState();
    const res = await api.saveState(pickPersisted(st), st.serverVersion);
    useStore.setState({ serverVersion: res.version, syncStatus: 'idle' });
  } catch {
    useStore.setState({ syncStatus: 'error' });
  } finally {
    saving = false;
  }
}

function scheduleSave() {
  if (saveTimer) clearTimeout(saveTimer);
  saveTimer = setTimeout(() => void flushSave(), SAVE_DEBOUNCE_MS);
}

function busy() {
  const st = useStore.getState();
  return saving || !!saveTimer || (!!st.processing && !st.processing.done) || (!!st.replyProcessing && st.replyProcessing.phase !== 'done');
}

async function poll() {
  const st = useStore.getState();
  // Don't pull remote data mid-animation or while our own edits are unsaved.
  if (!st.loaded || saving || saveTimer || (st.processing && !st.processing.done) || (st.replyProcessing && st.replyProcessing.phase !== 'done')) return;
  try {
    const revBefore = localRev;
    const { version } = await api.getVersion();
    if (version > useStore.getState().serverVersion && !busy() && localRev === revBefore) {
      const res = await api.getState();
      // Only apply if nothing changed locally while we were fetching; otherwise our newer edits win and get saved.
      if (!busy() && localRev === revBefore && res.version > useStore.getState().serverVersion) {
        useStore.getState().hydrate(res.data, res.version);
      }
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
  useStore.subscribe((state, prev) => {
    if (syncFlags.applyingRemote || !state.loaded) return;
    if (PERSISTED_KEYS.some((k) => state[k] !== prev[k])) {
      localRev++;
      scheduleSave();
    }
  });
  setInterval(() => void poll(), POLL_MS);
}
