import { describe, expect, it } from 'vitest';
import type { AccessSource } from '$lib/api/people';
import type { SetupField, SetupItem, SetupValues } from '$lib/api/setup';
import { rightsWords, toSend } from './app-setup';

const SOURCE = {
  id: 'code',
  name: 'CodeHiro',
  kind: 'extension',
  extension_id: 'x',
  connected: true,
  areas: {},
  features: [
    { id: 'reports', name: 'Reports', not_for_owner: false, rights: [{ id: 'see', name: 'See', says: '', personal: false }] },
    {
      id: 'reviews',
      name: 'Code reviews',
      not_for_owner: false,
      rights: [
        { id: 'see', name: 'See', says: '', personal: false },
        { id: 'run', name: 'Run', says: '', personal: false }
      ]
    }
  ]
} satisfies AccessSource;

describe('rightsWords', () => {
  it('says No access, Everything, or each feature given', () => {
    expect(rightsWords(SOURCE, [])).toBe('No access');
    expect(rightsWords(SOURCE, ['reports.see', 'reviews.see', 'reviews.run'])).toBe('Everything');
    expect(rightsWords(SOURCE, ['reports.see', 'reviews.see'])).toBe('Reports: See · Code reviews: See');
  });
});

describe('toSend', () => {
  const field = (over: Partial<SetupField>): SetupField => ({
    key: 'url', label: 'Address', kind: 'address', required: true, value: null, options: [], depends_on: '',
    confirm: false, placeholder: '', hint: '', use: '', ...over
  });
  const item = (level: 'needed' | 'optional', fields: SetupField[]): SetupItem => ({
    id: 'x', title: 'X', level, group: '', done: false, fields, link: { app: 'code', path: '/' }, next: null
  });
  const picked = (f: SetupField, values: SetupValues) => values[f.key] ?? f.options.find((o) => o.recommended)?.value ?? '';
  const ai = field({ key: 'profile', kind: 'ai', required: false, use: 'review',
    options: [{ value: 'cc', label: 'Claude Code', when: '', recommended: true }] });

  it('sends what was typed, and nothing for an item set on its page', () => {
    expect(toSend(item('needed', [field({})]), { url: 'https://github.com/a/b' }, picked)).toEqual({ url: 'https://github.com/a/b' });
    expect(toSend(item('needed', []), {}, picked)).toBeNull();
  });

  it("sends an optional pick shown and not kept yet, and skips one that holds nothing new", () => {
    expect(toSend(item('optional', [ai]), {}, picked)).toEqual({ profile: 'cc' });
    expect(toSend(item('optional', [{ ...ai, value: 'cc' }]), {}, picked)).toBeNull();
    expect(toSend(item('optional', [{ ...ai, options: [] }]), {}, picked)).toBeNull();
  });

  it('skips a needed item already done when nothing new was typed, and sends what is', () => {
    const done = { ...item('needed', [field({})]), done: true };
    expect(toSend(done, {}, picked)).toBeNull();
    expect(toSend(done, { url: 'https://github.com/a/c' }, picked)).toEqual({ url: 'https://github.com/a/c' });
  });
});
