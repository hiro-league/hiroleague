/** A message quoted by another: whose it is and its first words. Pure, tested in message-quote.test.ts. */
import { historyMessageFirstAudio, historyMessageText, type ChatHistoryMessage, type ReplyTo } from '$lib/api/chat-channels';
import { messageBlocks, type Block, type Inline } from './message-blocks';

/** As many letters as the core keeps of the quoted words. */
const LENGTH = 200;

const inlineWords = (parts: readonly Inline[]): string =>
  parts.map((p) => ('children' in p ? inlineWords(p.children) : p.kind === 'break' ? ' ' : p.text)).join('');

const blockWords = (b: Block): string => {
  switch (b.kind) {
    case 'text':
      return b.lines.map((l) => inlineWords(l.inline)).join(' ');
    case 'list':
      return b.items.flatMap((i) => i.blocks.map(blockWords)).join(' ');
    case 'quote':
      return b.blocks.map(blockWords).join(' ');
    case 'code':
      return b.text;
    case 'rule':
      return '';
  }
};

/** The words on one line; Hiro's without markdown's marks, a person's as typed. */
export function quoteWords(text: string, by: ReplyTo['by']): string {
  const words = messageBlocks(text, by === 'hiro').map(blockWords).join(' ').replace(/\s+/g, ' ').trim();
  const letters = [...words];
  return letters.length > LENGTH ? `${letters.slice(0, LENGTH).join('').trimEnd()}…` : words;
}

/** This message as another one quotes it. */
export function quoteOf(message: ChatHistoryMessage): ReplyTo {
  const by = message.sender_type === 'user' ? 'person' : 'hiro';
  const words = quoteWords(historyMessageText(message), by);
  return { id: message.id, by, words: words || (historyMessageFirstAudio(message) ? 'Voice message' : '') };
}

/** What a message replies to, as the core keeps it on the row; null when it quotes nothing. */
export function quotedBy(message: ChatHistoryMessage): ReplyTo | null {
  const to = message.metadata?.reply_to;
  if (!to || typeof to !== 'object' || typeof to.id !== 'string' || !to.id) return null;
  const by = to.by === 'hiro' ? 'hiro' : 'person';
  return { id: to.id, by, words: quoteWords(String(to.words ?? ''), by) || 'Voice message' };
}
