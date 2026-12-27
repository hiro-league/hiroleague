import { browser } from '$app/environment';
import { base } from '$app/paths';
import type { GatewayRow, WorkspaceRow } from '$lib/api/server';
import { createDegradedDetector } from '$lib/live/degraded.svelte';

export type WorkspaceStatusState = 'stopped' | 'running_disconnected' | 'connected';

export type AdminStatusPayload = {
  workspace: WorkspaceRow | null;
  workspace_status: WorkspaceStatusState;
  workspace_status_label: string;
  workspaces: WorkspaceRow[];
  workspaces_error: string | null;
  gateways: GatewayRow[];
  gateways_error: string | null;
  hosting_workspace_id: string | null;
};

/** How long after the stream was refused it is asked for again. */
export const REOPEN_MS = 5000;
/** A stream silent this long is dead without saying so (the server sends something every 2 s). */
export const SILENT_MS = 15_000;

type Listener = (payload: AdminStatusPayload) => void;

function createLiveStatusStore() {
  let payload = $state<AdminStatusPayload | null>(null);
  let connected = $state(false);
  let error = $state<string | null>(null);
  const degrade = createDegradedDetector();
  let source: EventSource | null = null;
  // Whether the store is "active", so we can drop the connection while the tab is hidden and
  // transparently re-establish it on refocus.
  let active = false;
  let reopen: ReturnType<typeof setTimeout> | null = null;
  let silence: ReturnType<typeof setTimeout> | undefined;
  const listeners = new Set<Listener>();

  function isHidden(): boolean {
    return typeof document !== 'undefined' && document.visibilityState === 'hidden';
  }

  function emit(nextPayload: AdminStatusPayload) {
    payload = nextPayload;
    for (const listener of listeners) {
      listener(nextPayload);
    }
  }

  function close() {
    clearTimeout(silence);
    source?.close();
    source = null;
    connected = false;
  }

  /** The stream said something. Vite's dev proxy keeps one "open" after the server is gone, and the browser then
   * never asks again: a long silence opens a new one (as the kit's live.ts does). */
  function alive() {
    clearTimeout(silence);
    silence = setTimeout(() => {
      close();
      degrade.onDisconnected();
      if (active) start();
    }, SILENT_MS);
  }

  function start() {
    if (!browser) return;
    active = true;
    if (source) return;
    // Don't hold a connection while backgrounded — each open tab also owns the knowledge
    // stream, and at ~3 tabs the per-origin HTTP/1.1 cap is hit, stalling ordinary fetches.
    if (isHidden()) return;
    source = new EventSource(`${base}/api/events/status`);
    alive();
    source.addEventListener('ping', alive);
    source.addEventListener('status', (event) => {
      alive();
      connected = true;
      error = null;
      degrade.onConnected();
      emit(JSON.parse((event as MessageEvent).data) as AdminStatusPayload);
    });
    source.onerror = () => {
      connected = false;
      error = 'Live status disconnected.';
      degrade.onDisconnected();
      // The browser tries again by itself, except after an answer that isn't a stream (a server starting up): then the
      // pages that live on this would stay as they were, with no button to read them again.
      if (source?.readyState === EventSource.CLOSED && !reopen) {
        reopen = setTimeout(() => {
          reopen = null;
          if (!active || source?.readyState !== EventSource.CLOSED) return;
          source = null;
          start();
        }, REOPEN_MS);
      }
    };
  }

  function stop() {
    active = false;
    close();
    degrade.onReset();
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', () => {
      if (isHidden()) {
        // Pause (free the connection) but stay "active" so refocus reconnects automatically.
        close();
        degrade.onReset();
      } else if (active && !source) {
        start();
      }
    });
  }

  function subscribe(listener: Listener) {
    listeners.add(listener);
    if (payload) listener(payload);
    return () => {
      listeners.delete(listener);
    };
  }

  return {
    get payload() {
      return payload;
    },
    get connected() {
      return connected;
    },
    get error() {
      return error;
    },
    get degraded() {
      return degrade.degraded;
    },
    start,
    stop,
    subscribe
  };
}

export const liveStatus = createLiveStatusStore();
