import { describe, expect, it } from 'vitest';
import { EMOJI_WAY_OPTIONS, personReplyOptions } from './reply-ways';

describe('personReplyOptions', () => {
  it("offers the house's way first, named when it is known, then each way", () => {
    expect(personReplyOptions()[0]).toEqual({ value: '', label: 'As the house' });
    expect(personReplyOptions('random')[0].label).toBe('As the house: Text or voice, at random');
    expect(personReplyOptions().map((o) => o.value)).toEqual(['', 'same', 'text', 'voice', 'both', 'random']);
  });
});

describe('EMOJI_WAY_OPTIONS', () => {
  it('offers the three', () => {
    expect(EMOJI_WAY_OPTIONS.map((o) => o.label)).toEqual(['Silent', 'One laugh', 'As written']);
  });
});
