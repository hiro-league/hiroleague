// What just arrived in the chat, for Hiro's face to speak, act or react to: only what came while the chat was being
// watched without a break. Everything else (a history that loaded, and what came while the chat was closed, the browser
// tab hidden or the server out of reach) was there already, and stays quiet.
//
// Fix: the face took any reply newer than the last one it had seen as new. A voice reply received on WhatsApp played out
// loud by itself when the chat page was opened later.
import type { ChatHistoryMessage } from '$lib/api/chat-channels';

/** What the face has already seen. */
export type Seen = {
  channel: string | null;
  /** The stretch of watching it was seen in (the chat engine's `watch`); null when the chat wasn't watched. */
  watch: number | null;
  /** Hiro's newest message then. */
  replyId: string | null;
  /** The person's message whose reaction was shown, or was there already. */
  reactedId: string | null;
};

export type ChatNow = {
  channel: string | null;
  watch: number | null;
  messages: ChatHistoryMessage[];
};

export type JustArrived = {
  seen: Seen;
  /** Not the same stretch of watching: everything there now counts as seen. */
  startOver: boolean;
  /** Hiro's message that just arrived. */
  reply: ChatHistoryMessage | null;
  /** The person's newest message, whose reaction just landed while no reply has come after it. */
  reaction: ChatHistoryMessage | null;
};

export const NOTHING_SEEN: Seen = { channel: null, watch: null, replyId: null, reactedId: null };

export function justArrived(seen: Seen, now: ChatNow): JustArrived {
  const { channel, watch, messages } = now;
  const newest = messages.findLast((m) => m.sender_type !== 'user');
  const last = messages.at(-1);
  const reacted = last?.sender_type === 'user' && last.metadata?.reaction ? last : null;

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
