import {
  chatMessageAttachmentUrl,
  parseMessageAttachmentSlot,
  type ChatHistoryMessage
} from '$lib/api/chat-channels';

/** What a message's card shows. The picture is the core's own small copy; a page may give none. */
export type LinkCard = { url: string; title: string; line: string; picture: string | null };

const words = (value: unknown) => (typeof value === 'string' ? value.trim() : '');

/** The card kept with a message, as a piece of its content; null when it has none. */
export function linkCard(message: ChatHistoryMessage): LinkCard | null {
  const piece = message.content.find((c) => c.content_type === 'link_card');
  const url = words(piece?.metadata?.url);
  const title = words(piece?.metadata?.title);
  if (!piece || !title || !/^https?:\/\//i.test(url)) return null;
  const slot = piece.metadata?.blob_id ? parseMessageAttachmentSlot(piece.body) : null;
  return {
    url,
    title,
    line: words(piece.metadata?.line),
    picture: slot === null ? null : chatMessageAttachmentUrl(message.channel_id, message.id, slot)
  };
}
