import { expect, it } from 'vitest';
import { addHintWord } from './voice-hints';

it('adds a word once, on one line', () => {
  expect(addHintWord([], '  living \n room ')).toEqual(['living room']);
  expect(addHintWord(['Frigate'], 'frigate')).toEqual(['Frigate']);
  expect(addHintWord(['Frigate'], '   ')).toEqual(['Frigate']);
  expect(addHintWord(['Frigate'], 'Kitchen')).toEqual(['Frigate', 'Kitchen']);
});
