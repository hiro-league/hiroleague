import { describe, expect, it } from 'vitest';
import type { ChatHistoryMessage } from '$lib/api/chat-channels';
import { linkCard } from './link-card';

function message(metadata: Record<string, unknown> | null): ChatHistoryMessage {
  const words = { content_type: 'text' as const, body: 'See https://films.example/a' };
  return {
    id: 'reply:1',
    message_pk: 7,
    channel_id: 3,
    sender_type: 'agent',
    sender_id: 'server',
    created_at: '2026-12-23T00:00:00.000Z',
    content: metadata
      ? [words, { content_type: 'link_card', body: 'message_attachment:reply:1:1', metadata }]
      : [words]
  };
}

const card = { url: 'https://films.example/a', title: 'Arrival', line: 'A film.' };

describe('linkCard', () => {
  it("shows the core's own copy of the picture", () => {
    const shown = linkCard(message({ ...card, blob_id: 'sha256:1' }));
    expect(shown).toMatchObject(card);
    expect(shown?.picture).toMatch(/\/api\/chat-channels\/3\/messages\/by-external\/reply%3A1\/attachments\/1\/media$/);
  });

  it('has no picture when the page gave none, and an empty line', () => {
    expect(linkCard(message({ url: card.url, title: card.title }))).toEqual({
      url: card.url,
      title: card.title,
      line: '',
      picture: null
    });
  });

  it('is null with no card, no title, or a link that opens no page', () => {
    expect(linkCard(message(null))).toBeNull();
    expect(linkCard(message({ ...card, title: ' ' }))).toBeNull();
    expect(linkCard(message({ ...card, url: 'javascript:alert(1)' }))).toBeNull();
  });
});
