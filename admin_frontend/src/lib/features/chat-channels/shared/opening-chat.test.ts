import { expect, it } from 'vitest';
import { someoneElses, openingChat } from './opening-chat';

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

it("a chat is someone else's only for a person who has their own", () => {
  const joe = { id: 9, mine: false };
  const own = { id: 1, mine: true };
  expect(someoneElses(joe, [joe, own])).toBe(true);
  expect(someoneElses(own, [joe, own])).toBe(false);
  expect(someoneElses(joe, [joe])).toBe(false);
  expect(someoneElses(null, [joe, own])).toBe(false);
});
