import { describe, expect, it } from 'vitest';
import { providerLogo } from './provider-logos';

const files = import.meta.glob<string>('./provider-logos/*.svg', { query: '?raw', import: 'default', eager: true });
const idOf = (path: string) => path.split('/').pop()!.replace('.svg', '');

describe('providerLogo', () => {
  it('has a logo for each file', () => {
    expect(Object.keys(files).length).toBeGreaterThan(0);
    for (const path of Object.keys(files)) expect(providerLogo(idOf(path)), path).not.toBeNull();
  });

  it('has none for the built-in local models or a provider it does not know', () => {
    for (const id of ['local', 'someone-new', '', 'constructor']) expect(providerLogo(id)).toBeNull();
  });

  it("draws in the text's colour exactly the logos that have no colour of their own", () => {
    for (const [path, svg] of Object.entries(files)) {
      expect(!!providerLogo(idOf(path))?.mono, path).toBe(svg.includes('currentColor'));
    }
  });

  it('keeps scripts and outside links out of the files', () => {
    for (const [path, svg] of Object.entries(files)) {
      expect(svg, path).not.toMatch(/<script|<image|<foreignObject|\son\w+=|href=|url\((?!#)/i);
    }
  });
});
