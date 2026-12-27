import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('$app/environment', () => ({ browser: true }));
vi.mock('$app/paths', () => ({ base: '' }));

class FakeStream {
  static CLOSED = 2;
  static all: FakeStream[] = [];
  readyState = 1;
  onerror: (() => void) | null = null;
  heard: Record<string, (e: { data: string }) => void> = {};
  constructor() {
    FakeStream.all.push(this);
  }
  addEventListener(name: string, fn: (e: { data: string }) => void) {
    this.heard[name] = fn;
  }
  close() {
    this.readyState = 2;
  }
  say(name: string, data = '{}') {
    this.heard[name]({ data });
  }
}

describe('the live status stream', () => {
  let live: typeof import('./status.svelte');

  beforeEach(async () => {
    vi.useFakeTimers();
    vi.resetModules();
    vi.stubGlobal('EventSource', FakeStream);
    FakeStream.all = [];
    live = await import('./status.svelte');
    live.liveStatus.start();
  });

  afterEach(() => {
    live.liveStatus.stop();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('stays with a stream that still pings', () => {
    for (let i = 0; i < 5; i++) {
      vi.advanceTimersByTime(live.SILENT_MS - 1000);
      FakeStream.all[0].say('ping');
    }
    expect(FakeStream.all).toHaveLength(1);
  });

  it('opens a new one after a silence, and shows what it says', () => {
    FakeStream.all[0].say('status', '{"gateways":[]}');
    vi.advanceTimersByTime(live.SILENT_MS + 1);
    expect(FakeStream.all).toHaveLength(2);
    expect(FakeStream.all[0].readyState).toBe(FakeStream.CLOSED);
    FakeStream.all[1].say('status', '{"gateways":["new"]}');
    expect(live.liveStatus.payload?.gateways).toEqual(['new']);
  });

  it('opens a new one a moment after one was refused', () => {
    FakeStream.all[0].readyState = FakeStream.CLOSED;
    FakeStream.all[0].onerror?.();
    vi.advanceTimersByTime(live.REOPEN_MS + 1);
    expect(FakeStream.all).toHaveLength(2);
  });

  it('opens none once stopped', () => {
    live.liveStatus.stop();
    vi.advanceTimersByTime(live.SILENT_MS * 3);
    expect(FakeStream.all).toHaveLength(1);
  });
});
