import { afterEach, describe, expect, it, vi } from 'vitest';
import { opensAtHttps } from './https';

const ADDRESS = 'https://hiro.local';
const answers = (body: string, status = 200) =>
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(body, { status }))));

afterEach(() => vi.unstubAllGlobals());

describe('opensAtHttps', () => {
  it('is true when Hiro itself answers', async () => {
    answers(JSON.stringify({ on: true, address: ADDRESS }));
    expect(await opensAtHttps(ADDRESS)).toBe(true);
  });

  it("is false for an antivirus's block page, though it answers 200", async () => {
    answers('<html><title>Web Protection by Bitdefender</title></html>');
    expect(await opensAtHttps(ADDRESS)).toBe(false);
  });

  it('asks for an answer it can read, with no sign-in', async () => {
    answers(JSON.stringify({ on: true, address: ADDRESS }));
    await opensAtHttps(ADDRESS);
    const options = vi.mocked(fetch).mock.calls[0][1];
    expect(options?.mode).toBeUndefined(); // no-cors hides whose answer it is
    expect(options?.credentials).toBe('omit');
  });

  it('is false for an answer that is not this Hiro at https', async () => {
    for (const body of ['null', '{}', JSON.stringify({ on: true, address: 'https://other.local' })]) {
      answers(body);
      expect(await opensAtHttps(ADDRESS), body).toBe(false);
    }
    answers(JSON.stringify({ on: true, address: ADDRESS }), 503);
    expect(await opensAtHttps(ADDRESS)).toBe(false);
  });

  it('is false when the browser refuses the certificate', async () => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.reject(new TypeError('Failed to fetch'))));
    expect(await opensAtHttps(ADDRESS)).toBe(false);
  });
});
