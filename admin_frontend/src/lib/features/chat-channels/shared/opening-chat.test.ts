import { expect, it } from 'vitest';
import { openingChat } from './opening-chat';

it("opens the person's own chat, though someone else's was used last", () => {
  expect(openingChat([{ id: 9, mine: false }, { id: 1, mine: true }])?.id).toBe(1);
});

it('opens the last used of their own when they have several', () => {
  expect(openingChat([{ id: 9, mine: false }, { id: 4, mine: true }, { id: 1, mine: true }])?.id).toBe(4);
});

it('opens the last used one for someone with no chat of their own, and nothing with no chats', () => {
  expect(openingChat([{ id: 9, mine: false }, { id: 1, mine: false }])?.id).toBe(9);
  expect(openingChat([])).toBeNull();
});
