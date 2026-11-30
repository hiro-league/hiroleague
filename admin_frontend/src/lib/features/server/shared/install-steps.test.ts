import { describe, expect, it } from 'vitest';
import { fixLine } from './install-steps';

describe('fixLine', () => {
  it('ends a fix that ends on a command with a full stop before Check again', () => {
    expect(fixLine('Install it as a service: hiro service install')).toBe(
      'Install it as a service: hiro service install. Then check again.'
    );
  });

  it('keeps a fix that is a full sentence as it is', () => {
    expect(fixLine("Check that the firewall rule is on.")).toBe('Check that the firewall rule is on. Then check again.');
  });
});
