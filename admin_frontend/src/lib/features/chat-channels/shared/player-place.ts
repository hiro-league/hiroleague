/** Where an open voice player lies: from its small button it grows away from the message, and stays inside the
 * message's row when there is no room that way. Pure, tested in player-place.test.ts. */

type Span = { left: number; right: number };

/** The open player's left edge, counted from the small button's own. `grows`: the side the message isn't on. */
export function playerShift(button: Span, row: Span, width: number, grows: 'left' | 'right'): number {
  const wanted = grows === 'left' ? button.right - width : button.left;
  return Math.max(row.left, Math.min(wanted, row.right - width)) - button.left;
}
