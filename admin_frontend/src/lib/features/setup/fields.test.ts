import { describe, expect, it } from 'vitest';
import type { SetupField } from '$lib/api/setup';
import { asked, optionsFor, pickOptions, recommendedFor, signInFrom, valueOf } from './fields';

const provider: SetupField = {
  key: 'provider',
  label: 'Provider',
  kind: 'choice',
  required: true,
  value: null,
  depends_on: '',
  confirm: false,
  placeholder: '',
  hint: '',
    use: '',
  options: [
    { value: 'openai', label: 'OpenAI', when: '', recommended: false },
    { value: 'anthropic', label: 'Anthropic', when: '', recommended: false }
  ]
};
const listen: SetupField = {
  key: 'listen_model',
  label: 'Hiro listens with',
  kind: 'ai',
  required: false,
  value: null,
  depends_on: 'provider',
  confirm: false,
  placeholder: '',
  hint: '',
    use: '',
  options: [
    { value: 'openai:a', label: 'A', when: 'openai', recommended: false },
    { value: 'openai:b', label: 'B', when: 'openai', recommended: true }
  ]
};

describe('a field that depends on another', () => {
  it('offers only the options that go with that field’s value', () => {
    expect(optionsFor(listen, { provider: 'openai' }).map((o) => o.value)).toEqual(['openai:a', 'openai:b']);
    expect(optionsFor(listen, { provider: 'anthropic' })).toEqual([]);
  });

  it('is asked once the other field has a value it has options for', () => {
    expect(asked(listen, {})).toBe(false);
    expect(asked(listen, { provider: 'openai' })).toBe(true);
    expect(asked(listen, { provider: 'anthropic' })).toBe(false);
  });

  it('holds the recommended option until the person picks another', () => {
    expect(recommendedFor(listen, { provider: 'openai' })).toBe('openai:b');
    expect(valueOf(listen, { provider: 'openai' })).toBe('openai:b');
    expect(valueOf(listen, { provider: 'openai', listen_model: 'openai:a' })).toBe('openai:a');
  });

  it('says which option is recommended', () => {
    expect(pickOptions(listen, { provider: 'openai' }).map((o) => o.label)).toEqual(['A', 'B (recommended)']);
  });
});

describe('a field on its own', () => {
  it('offers every option and is always asked', () => {
    expect(optionsFor(provider, {})).toHaveLength(2);
    expect(asked(provider, {})).toBe(true);
    expect(recommendedFor(provider, {})).toBe('');
  });
});

describe('signInFrom', () => {
  it('takes the first word of the name, in small letters', () => {
    expect(signInFrom('Michel Habib')).toBe('michel');
    expect(signInFrom('  Zoé  ')).toBe('zoé');
  });

  it('keeps only what a sign-in name may hold', () => {
    expect(signInFrom("O'Brien Jr")).toBe('obrien');
    expect(signInFrom('')).toBe('');
  });
});
