import { describe, expect, it } from 'vitest';
import { channelStatusMessage, channelStillLinked } from './channel-status-message';

describe('channelStatusMessage', () => {
  it('shows what an error with a code says helps, and nothing else', () => {
    const detail = { code: 'client_outdated', message: "this version is too old. Update Hiro; linking again won't help" };
    expect(channelStatusMessage({ state: 'error', detail })).toBe(
      "Connection error: this version is too old. Update Hiro; linking again won't help."
    );
  });

  it('offers Reconnect for any other error, never a new pairing', () => {
    expect(channelStatusMessage({ state: 'error', detail: { reason: '400', message: 'bad request' } })).toBe(
      'Connection error (400): bad request. Press Reconnect to try again.'
    );
  });

  it('asks for a new link when the account was unlinked', () => {
    expect(channelStatusMessage({ state: 'logged_out', detail: {} })).toContain('re-pair');
  });
});

describe('channelStillLinked', () => {
  it('tells a lost connection from a lost link', () => {
    expect(['error', 'disconnected', 'reconnecting'].every(channelStillLinked)).toBe(true);
    expect(['logged_out', 'replaced', 'banned', undefined].some(channelStillLinked)).toBe(false);
  });
});
