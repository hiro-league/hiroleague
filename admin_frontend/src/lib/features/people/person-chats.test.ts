import { expect, it } from 'vitest';
import { chatsOf } from './person-chats';

const chats = [
  { id: 3, person_id: 'p-mia' },
  { id: 2, person_id: 'p-sam' },
  { id: 1, person_id: 'p-mia' },
  { id: 9, person_id: '' }
];

it('gives a person their own chats, in the order they came', () => {
  expect(chatsOf({ person_id: 'p-mia' }, chats).map((c) => c.id)).toEqual([3, 1]);
  expect(chatsOf({ person_id: 'p-lea' }, chats)).toEqual([]);
});
