import { describe, expect, it } from 'vitest';
import { messageParts } from './message-links';

const links = (text: string) => messageParts(text).flatMap((p) => (p.href ? [p.href] : []));

describe('messageParts', () => {
  it('leaves words with no link whole', () => {
    expect(messageParts('Dinner at seven?')).toEqual([{ text: 'Dinner at seven?' }]);
    expect(messageParts('')).toEqual([]);
  });

  it('cuts the words at each link, and keeps every word', () => {
    const text = 'One: https://a.example/x\nTwo: https://b.example/y, or neither.';
    expect(links(text)).toEqual(['https://a.example/x', 'https://b.example/y']);
    expect(messageParts(text).map((p) => p.text).join('')).toBe(text);
  });

  it('leaves out what only ends the sentence', () => {
    expect(links('Look (https://a.example/x).')).toEqual(['https://a.example/x']);
    expect(links('هل رأيت https://a.example/x؟')).toEqual(['https://a.example/x']);
  });

  it('keeps a bracket that belongs to the address', () => {
    expect(links('https://en.wikipedia.org/wiki/Arrival_(film).')).toEqual([
      'https://en.wikipedia.org/wiki/Arrival_(film)'
    ]);
  });

  it('opens web addresses only', () => {
    expect(links('javascript:alert(1) file:///c:/x https://')).toEqual([]);
  });
});
