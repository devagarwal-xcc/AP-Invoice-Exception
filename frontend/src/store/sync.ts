/**
 * Keeps this browser tab in step with the backend.
 * - On start: load the workspace from GET /api/v1/workspace.
 * - Live: GET /api/v1/events (Server-Sent Events) says "the workspace is now at version N"; if that is newer than
 *   what this tab has, it re-reads the workspace. A slow poll stays as a safety net (proxies that buffer streams, drops).
 * The browser never writes the whole workspace back: every change is a server command (see store.ts "server mode"),
 * so the server decides, applies the real role, and keeps the audit trail.
 */
import { useStore } from './store';
import { api, syncFlags } from './api';
import { getToken } from '../auth/session';

const POLL_MS = 15000;

let started = false;

/** Something the user is doing must not be overwritten by a refresh: an animation, or a draft edit not yet saved. */
function busy() {
  const st = useStore.getState();
  return syncFlags.pendingWrites > 0 || (!!st.processing && !st.processing.done) || (!!st.replyProcessing && st.replyProcessing.phase !== 'done');
}

let refreshing = false;
/** Re-read the workspace if the server has a newer version than this tab. Waits while the user is mid-action. */
async function refreshIfNewer(known?: number) {
  const st = useStore.getState();
  if (!st.loaded || refreshing) return;
  if (busy()) {
    setTimeout(() => void refreshIfNewer(known), 600);
    return;
  }
  refreshing = true;
  try {
    const version = known ?? (await api.getVersion()).version;
    if (version > useStore.getState().serverVersion) {
      const res = await api.getState();
      if (!busy() && res.version > useStore.getState().serverVersion) useStore.getState().hydrate(res.data, res.version);
    }
    if (useStore.getState().syncStatus === 'error') useStore.setState({ syncStatus: 'idle' });
  } catch {
    useStore.setState({ syncStatus: 'error' });
  } finally {
    refreshing = false;
  }
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Reads the event stream until it ends or fails; reconnects with a growing pause. fetch (not EventSource) so the bearer token stays in a header. */
async function listen() {
  let pause = 1000;
  for (;;) {
    const token = getToken();
    if (!token) {
      await sleep(2000);
      continue;
    }
    try {
      const res = await fetch('/api/v1/events', { headers: { Authorization: `Bearer ${token}`, Accept: 'text/event-stream' } });
      if (!res.ok || !res.body) throw new Error(`events ${res.status}`);
      pause = 1000;
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let buf = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += value;
        let i: number;
        while ((i = buf.indexOf('\n\n')) >= 0) {
          const block = buf.slice(0, i);
          buf = buf.slice(i + 2);
          if (block.includes('event: version')) {
            const data = /data: (.*)/.exec(block)?.[1];
            if (data) void refreshIfNewer((JSON.parse(data) as { version: number }).version);
          }
        }
      }
    } catch {
      /* fall through to the pause and reconnect; the slow poll covers the gap */
    }
    await sleep(pause);
    pause = Math.min(pause * 2, 15000);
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
  void listen();
  setInterval(() => void refreshIfNewer(), POLL_MS);
}
