import { describe, expect, it } from 'vitest';
import { turnFailure } from './turn-failure';

describe('turnFailure', () => {
  it('says a refused key at once, and where to fix it', () => {
    expect(turnFailure('anthropicauthentication')).toEqual({
      words: "Hiro couldn't answer: the AI provider refused the key. Go back and add the right one.",
      keyRefused: true
    });
    expect(turnFailure('openaiPermissionDenied').keyRefused).toBe(true);
  });

  it('tells a key out of credit from a provider out of reach', () => {
    expect(turnFailure('ratelimit').words).toContain('no credit left');
    expect(turnFailure('apiconnection').keyRefused).toBe(false);
    expect(turnFailure('apitimeout').words).toContain("couldn't be reached");
  });

  it('says something plain for anything else', () => {
    expect(turnFailure('failed').words).toBe("Hiro couldn't answer this time. Try again, or open the Chats page.");
  });
});
