import { describe, expect, it } from 'vitest';
import { approvalAddress } from './approval-address';

const from = (path: string) => approvalAddress(new URL(path, 'http://hiro.local'));

describe('approvalAddress', () => {
  it("sends an app's older link to the Needs approval tab, keeping the rest", () => {
    expect(from('/extensions?show=approval')).toBe('/extensions?tab=approval');
    expect(from('/extensions?name=home&show=approval#row')).toBe('/extensions?name=home&tab=approval#row');
  });

  it('leaves every other address alone', () => {
    expect(from('/extensions')).toBeNull();
    expect(from('/extensions?tab=approval')).toBeNull();
    expect(from('/extensions?show=other')).toBeNull();
  });
});
