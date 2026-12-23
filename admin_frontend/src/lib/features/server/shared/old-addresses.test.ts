import { describe, expect, it } from 'vitest';
import { extensionsAddress, setupAddress } from './old-addresses';

const at = (path: string) => new URL(path, 'http://hiro.local');

describe('extensionsAddress', () => {
  it('opens the Extensions tab, keeping the rest of the address', () => {
    expect(extensionsAddress(at('/extensions'))).toBe('/server?tab=extensions');
    expect(extensionsAddress(at('/extensions/?tab=all'))).toBe('/server?tab=extensions');
    expect(extensionsAddress(at('/extensions?settings=whatsapp#row'))).toBe('/server?settings=whatsapp&tab=extensions#row');
    expect(extensionsAddress(at('/admin/extensions'))).toBe('/admin/server?tab=extensions');
  });

  it('keeps Needs approval on, by either of its names', () => {
    expect(extensionsAddress(at('/extensions?show=approval'))).toBe('/server?show=approval&tab=extensions');
    expect(extensionsAddress(at('/extensions?tab=approval'))).toBe('/server?tab=extensions&show=approval');
  });
});

describe('setupAddress', () => {
  it('sends the old Setup tab to the first one, and leaves every other address alone', () => {
    expect(setupAddress(at('/server?tab=setup'))).toBe('/server?tab=workspaces');
    expect(setupAddress(at('/server?tab=extensions'))).toBeNull();
    expect(setupAddress(at('/server'))).toBeNull();
  });
});
