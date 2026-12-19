import { describe, expect, it } from 'vitest';
import { cantRecord, pageAtHttp } from './https-address';

describe('pageAtHttp', () => {
  it('moves a page open at https to itself at http once https is off', () => {
    expect(pageAtHttp('https://hiro.local/preferences?tab=general#https', false)).toBe(
      'http://hiro.local/preferences?tab=general#https'
    );
  });

  it('leaves a page at http, and any page while https is on', () => {
    expect(pageAtHttp('http://hiro.local/preferences', false)).toBeNull();
    expect(pageAtHttp('https://hiro.local/preferences', true)).toBeNull();
  });
});

describe('cantRecord', () => {
  const address = 'https://hiro.local';

  it('names the address, and the way to record while https is on', () => {
    expect(cantRecord('http://hiro.local', { on: true, address })).toEqual({
      message:
        'This page is open at http://hiro.local, and browsers record only at https. Set up this device to open https://hiro.local.',
      setUp: true
    });
  });

  it('says https is off, with nothing to set up', () => {
    const off = cantRecord('http://hiro.local', { on: false, address });
    expect(off.setUp).toBe(false);
    expect(off.message).toContain('Https is off');
  });

  it('still says why when the core gave no answer', () => {
    expect(cantRecord('http://192.168.1.10', null)).toEqual({
      message: 'This page is open at http://192.168.1.10, and browsers record only at https.',
      setUp: false
    });
  });
});
