// What Hiro's face speaks, acts or reacts to by itself in the chat. Michel's rule: only the reply to a message sent from
// this open page. A reply to a message sent elsewhere (WhatsApp, the phone, another browser) and a message Hiro sends by
// itself land in the list without a word, even with the page open; their play button plays them. And only while the chat
// is watched without a break: a history that loads, or a reply that came while the chat was closed, the browser tab
// hidden or the server out of reach, was there already.
//
// Fix: the face took any reply newer than the last one it had seen as new. A voice reply received on WhatsApp played out
// loud by itself when the chat page was opened later.
import type { ChatHistoryMessage } from '$lib/api/chat-channels';
import { answersOneOf } from '$lib/features/chat-channels/state/chat-messages-live';

/** What the face has already seen. */
export type Seen = {
  channel: string | null;
  /** The stretch of watching it was seen in (the chat engine's `watch`); null when the chat wasn't watched. */
  watch: number | null;
  /** The newest reply to a message of this page then. */
  replyId: string | null;
  /** The person's message whose reaction was shown, or was there already. */
  reactedId: string | null;
};

export type ChatNow = {
  channel: string | null;
  watch: number | null;
  /** The messages this open page sent itself. */
  sentHere: ReadonlySet<string>;
  messages: ChatHistoryMessage[];
};

export type JustArrived = {
  seen: Seen;
  /** Not the same stretch of watching: everything there now counts as seen. */
  startOver: boolean;
  /** Hiro's reply to a message of this page, just arrived. */
  reply: ChatHistoryMessage | null;
  /** This page's newest message, whose reaction just landed while its reply hasn't come. */
  reaction: ChatHistoryMessage | null;
};

export const NOTHING_SEEN: Seen = { channel: null, watch: null, replyId: null, reactedId: null };

export function justArrived(seen: Seen, now: ChatNow): JustArrived {
  const { channel, watch, sentHere, messages } = now;
  const newest = messages.findLast((m) => answersOneOf(m, sentHere));
  const ask = messages.findLast((m) => m.sender_type === 'user' && sentHere.has(m.id));
  const waiting = ask && !messages.some((m) => answersOneOf(m, new Set([ask.id])));
  const reacted = waiting && ask.metadata?.reaction ? ask : null;

  if (watch === null || watch !== seen.watch || channel !== seen.channel) {
    return {
      seen: { channel, watch, replyId: newest?.id ?? null, reactedId: reacted?.id ?? null },
      startOver: true,
      reply: null,
      reaction: null
    };
  }
  const reply = newest && newest.id !== seen.replyId ? newest : null;
  const reaction = reacted && reacted.id !== seen.reactedId ? reacted : null;
  return {
    seen: {
      channel,
      watch,
      replyId: reply?.id ?? seen.replyId,
      reactedId: reaction?.id ?? seen.reactedId
    },
    startOver: false,
    reply,
    reaction
  };
}
