import { describe, expect, it } from 'vitest';
import { playerShift } from './player-place';

const row = { left: 0, right: 1000 };

describe('where an open voice player lies', () => {
  it('grows away from the message when there is room', () => {
    // the person's message is at the right: its button is on the message's left, and the player ends where it does
    expect(playerShift({ left: 500, right: 570 }, row, 280, 'left')).toBe(-210);
    // Hiro's message is at the left: the player starts where the button does
    expect(playerShift({ left: 600, right: 670 }, row, 280, 'right')).toBe(0);
  });

  it('stays inside the row when there is not', () => {
    expect(playerShift({ left: 40, right: 110 }, row, 280, 'left')).toBe(-40);
    expect(playerShift({ left: 900, right: 970 }, row, 280, 'right')).toBe(-180);
  });

  it('starts at the row when the row is narrower than the player', () => {
    expect(playerShift({ left: 30, right: 100 }, { left: 0, right: 250 }, 280, 'right')).toBe(-30);
  });
});
