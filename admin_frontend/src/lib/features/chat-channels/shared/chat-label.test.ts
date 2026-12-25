import { expect, it } from 'vitest';
import { chatLabel } from './chat-label';

it('names the person before the chat, since each person has a General', () => {
  expect(chatLabel({ id: 1, name: 'General', person_name: 'Sam' })).toBe('Sam · General');
});

it('keeps the number of a chat whose person is not known', () => {
  expect(chatLabel({ id: 4, name: 'General', person_name: '' })).toBe('General (id 4)');
  expect(chatLabel({ id: 4, name: 'General' })).toBe('General (id 4)');
});
