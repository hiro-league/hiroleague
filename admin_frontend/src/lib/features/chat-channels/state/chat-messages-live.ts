import type { ChatHistoryMessage } from '$lib/api/chat-channels';
import { AWAITING_CARD_K, BACKOFF_STEPS_MS, POLL_INTERVAL_MS, WATCH_BREAK_MS } from './chat-channels-poll-config';

/**
 * Pure decision helpers for the live-message engine — backoff intervals, agent
 * typing/voice resolution, and optimistic-message reconciliation.
 *
 * Kept side-effect-free (no `$state`, no timers, no DOM) so the branchy logic that
 * drives polling is unit-testable; the stateful `chat-messages-engine.svelte.ts`
 * composes these with reactive state.
 */

/** Poll cadence for a given consecutive-error streak: base interval, then escalating backoff steps. */
export function pollIntervalForStreak(
  streak: number,
  baseMs: number = POLL_INTERVAL_MS,
  steps: readonly number[] = BACKOFF_STEPS_MS
): number {
  if (streak <= 0) return baseMs;
  const idx = Math.min(streak - 1, steps.length - 1);
  return steps[idx] ?? baseMs;
}

/**
 * True when the chat went unread for too long between two reads that worked (ms; null = never read): what the new one
 * brings may have arrived at any time since, so it isn't news.
 */
export function watchBroke(lastReadAt: number | null, now: number): boolean {
  return lastReadAt === null || now - lastReadAt > WATCH_BREAK_MS;
}

export function messageHasAudio(message: ChatHistoryMessage): boolean {
  return message.content.some((item) => item.content_type === 'audio');
}

export function messageHasText(message: ChatHistoryMessage): boolean {
  return message.content.some((item) => item.content_type === 'text' && item.body.trim() !== '');
}

/** The messages whose link's card is still being made (the core says until when it may come), the newest first. */
export function awaitingCardPks(messages: ChatHistoryMessage[], now: number): number[] {
  return messages
    .filter((m) => m.message_pk > 0 && Date.parse(String(m.metadata?.link_card_until ?? '')) > now)
    .map((m) => m.message_pk)
    .reverse()
    .slice(0, AWAITING_CARD_K);
}

/** The message a reply of Hiro's answers, as the core names it on the reply's row; null for anything else (a person's
 *  message, or one Hiro sent by itself). */
export function answeredBy(message: ChatHistoryMessage): string | null {
  const to = message.sender_type === 'user' ? null : message.metadata?.in_reply_to;
  return typeof to === 'string' && to ? to : null;
}

/** True when this is Hiro's reply to one of these messages. */
export function answersOneOf(message: ChatHistoryMessage, ids: ReadonlySet<string>): boolean {
  const to = answeredBy(message);
  return to !== null && ids.has(to);
}

/** True when this is the message waited for and Hiro answered it with an emoji alone: its turn is over, and no reply
 *  comes. An emoji that comes before the reply doesn't end the turn, so the reply is still waited for. */
export function answeredByEmoji(message: ChatHistoryMessage, awaiting: string | null): boolean {
  return message.id === awaiting && !!message.metadata?.emojis?.hiro && message.metadata.agent?.status === 'completed';
}

/** True while Hiro asks again for this message's reply, after an answer came back empty or a model failed: the core
 *  keeps the turn's step on the row of the message it answers. */
export function tryingAgain(messages: ChatHistoryMessage[], awaiting: string | null): boolean {
  const asked = awaiting === null ? undefined : messages.findLast((m) => m.id === awaiting);
  return asked?.metadata?.agent?.current_step === 'trying_again';
}

/** The sent messages (`pending`) whose reply's voice hasn't come yet, once these arrived; the same set when none did. */
export function voicesStillPending(
  pending: ReadonlySet<string>,
  incoming: ChatHistoryMessage[]
): ReadonlySet<string> {
  const landed = incoming.filter((m) => messageHasAudio(m) && answersOneOf(m, pending)).map(answeredBy);
  return landed.length ? new Set([...pending].filter((id) => !landed.includes(id))) : pending;
}

/** The message's turn is over, as the core keeps it on the row: nothing more comes for it. */
const turnOver = (message: ChatHistoryMessage) =>
  ['completed', 'failed'].includes(message.metadata?.agent?.status ?? '');

/**
 * Id of the reply whose voice is being made: the newest reply to a message still waiting for one that has text but no
 * audio yet (so the UI can show a "synthesizing voice" affordance on it). Null when nothing is pending/matches, or when
 * the reply goes with no voice, or the turn ended with none (it couldn't be made).
 */
export function agentVoiceGeneratingId(
  messages: ChatHistoryMessage[],
  pending: ReadonlySet<string>
): string | null {
  const reply = messages.findLast((m) => answersOneOf(m, pending) && messageHasText(m) && !messageHasAudio(m));
  return reply && reply.metadata?.agent?.speaks !== false && !turnOver(reply) ? reply.id : null;
}

/**
 * True while a person's voice message is being written down: it has no words yet and its turn is at its first step. The
 * core says so on the row, whichever channel it came by; `awaiting` (the one this page just sent) covers the moment
 * before it does.
 */
export function beingTranscribed(message: ChatHistoryMessage, awaiting: string | null): boolean {
  if (message.sender_type !== 'user' || !messageHasAudio(message) || messageHasText(message)) return false;
  if (turnOver(message)) return false;
  const agent = message.metadata?.agent;
  if ((agent?.current_step ?? 'received') !== 'received') return false;
  return agent?.status === 'processing' || message.id === awaiting;
}

/**
 * True when an optimistic (negative-pk) row is already superseded by a persisted
 * copy (same external id, positive pk) — so it should not be re-added on a late echo.
 */
export function optimisticIsSuperseded(
  messages: ChatHistoryMessage[],
  candidate: ChatHistoryMessage
): boolean {
  return (
    candidate.message_pk < 0 &&
    messages.some((existing) => existing.id === candidate.id && existing.message_pk > 0)
  );
}
