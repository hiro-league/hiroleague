import { errorMessage } from '$kit/api/client';
import { browser } from '$app/environment';
import { untrack } from 'svelte';
import { listChatMessages, type ChatHistoryMessage, type MessageEmojis } from '$lib/api/chat-channels';
import { createPoller } from '$lib/state/create-poller.svelte';
import {
  cursorFromMessages,
  mergeChatHistoryMessages,
  recentMessagePks,
  sortChatHistoryMessages,
  type ChatTailCursor
} from '$lib/features/chat-channels/state/chat-channel-message-merge';
import {
  LIVE_UPDATES_PAUSED_AFTER_FAILURES,
  RECENT_RESYNC_K,
  TAIL_LIMIT
} from '$lib/features/chat-channels/state/chat-channels-poll-config';
import {
  agentVoiceGeneratingId,
  answeredByEmoji,
  answersOneOf,
  awaitingCardPks,
  beingTranscribed,
  optimisticIsSuperseded,
  pollIntervalForStreak,
  tryingAgain,
  voicesStillPending,
  watchBroke
} from '$lib/features/chat-channels/state/chat-messages-live';

export type ChatMessagesEngine = ReturnType<typeof createChatMessagesEngine>;

type ChatMessagesEngineOptions = {
  /** Current selected channel id (owned by the parent controller). */
  getSelectedChannelId: () => string | null;
};

/**
 * Live-conversation engine: the message list plus its polling/backoff loop, tail
 * cursor, optimistic reconciliation, and agent typing/voice-pending indicators.
 *
 * Reactive (`$state`/`$derived`/`$effect`), so it must be created inside a
 * long-lived component's reactive context — the chat controller does this from
 * `AdminShell`. The selected channel stays owned by the controller and is read
 * back through `getSelectedChannelId`; the engine is leased on/off screen via
 * `setPageMessagesActive` / `setOverlayActive`.
 */
export function createChatMessagesEngine(opts: ChatMessagesEngineOptions) {
  const { getSelectedChannelId } = opts;

  let messages = $state<ChatHistoryMessage[]>([]);
  let messagesLoading = $state(false);
  let messagesError = $state<string | null>(null);
  let tailCursor = $state<ChatTailCursor | null>(null);
  let syncing = $state(false);
  let pollErrorStreak = $state(0);
  // The messages this open page sent itself: Hiro's face speaks only the replies to these (face/just-arrived.ts).
  let sentHere = $state.raw<ReadonlySet<string>>(new Set());
  // The last one sent, until its reply arrives; and those whose reply's voice hasn't come yet. Matched by the message a
  // reply names: a reply to WhatsApp can land while the page waits for its own.
  let awaitingReplyTo = $state<string | null>(null);
  let voicePending = $state.raw<ReadonlySet<string>>(new Set());

  let documentVisible = $state(true);
  let messagesSectionMounted = $state(false);
  // Polling is leased by whichever surface is on screen (page Messages tab and/or
  // global overlay); eligibility is OR-ed so a persisted tab pref does not keep
  // polling alive in the background once you navigate away.
  let pageMessagesActive = $state(false);
  let overlayActive = $state(false);

  // Which unbroken stretch of watching the chat this is, or null while it isn't watched: no surface shows it, the
  // browser tab is hidden, or what arrived meanwhile is still being read. Hiro's face speaks only what arrives within
  // one stretch (face/just-arrived.ts).
  let watch = $state<number | null>(null);
  let watches = 0;
  let lastReadAt: number | null = null;

  let pollDisposer: (() => void) | null = null;
  let pollTickInFlight = false;
  let optimisticMessagePk = -1;

  const liveUpdatesEligible = $derived(
    (pageMessagesActive || overlayActive) &&
      getSelectedChannelId() !== null &&
      documentVisible &&
      messagesSectionMounted
  );

  const liveUpdatesPaused = $derived(pollErrorStreak >= LIVE_UPDATES_PAUSED_AFTER_FAILURES);

  const agentVoiceGeneratingMessageId = $derived.by(() =>
    agentVoiceGeneratingId(messages, voicePending)
  );

  $effect(() => {
    if (!browser) return;
    if (liveUpdatesEligible) {
      untrack(startPolling);
      return () =>
        untrack(() => {
          watch = null;
          stopPolling();
        });
    }
    untrack(stopPolling);
  });

  function currentPollIntervalMs() {
    return pollIntervalForStreak(pollErrorStreak);
  }

  function buildMessagesPoller() {
    return createPoller(() => pollMessagesOnce(), {
      intervalMs: currentPollIntervalMs(),
      pauseWhenHidden: true,
      immediate: true
    });
  }

  function startPolling() {
    if (!browser || pollDisposer !== null) return;
    pollDisposer = buildMessagesPoller().start();
  }

  function stopPolling() {
    if (pollDisposer !== null) {
      pollDisposer();
      pollDisposer = null;
    }
    syncing = false;
  }

  function restartPollingTimer() {
    if (!browser || !liveUpdatesEligible) return;
    stopPolling();
    pollDisposer = buildMessagesPoller().start();
  }

  function resetPollErrors() {
    const hadBackoff = pollErrorStreak > 0;
    pollErrorStreak = 0;
    if (hadBackoff) restartPollingTimer();
  }

  /** A read of the chat came back, before its messages are shown: after a break they aren't news. */
  function noteRead() {
    const now = Date.now();
    if (watchBroke(lastReadAt, now)) watch = null;
    lastReadAt = now;
  }

  /** Everything that was there is shown: what arrives from now on is news. */
  function caughtUp() {
    if (watch === null && !messagesLoading) watch = ++watches;
  }

  function updateTailCursor() {
    tailCursor = cursorFromMessages(messages);
  }

  /** The replies and voices that came are no longer waited for. */
  function settle(incoming: ChatHistoryMessage[]) {
    const waited = awaitingReplyTo;
    if (waited !== null && incoming.some((m) => answersOneOf(m, new Set([waited])))) awaitingReplyTo = null;
    voicePending = voicesStillPending(voicePending, incoming);
    // Answered with an emoji alone: neither a reply nor its voice comes
    if (waited !== null && incoming.some((m) => answeredByEmoji(m, waited))) {
      awaitingReplyTo = null;
      voicePending = new Set([...voicePending].filter((id) => id !== waited));
    }
  }

  function applyIncoming(incoming: ChatHistoryMessage[]) {
    settle(incoming);
    messages = mergeChatHistoryMessages(messages, incoming);
    updateTailCursor();
  }

  async function pollMessagesOnce() {
    if (pollTickInFlight || !liveUpdatesEligible || messagesLoading) return;
    const rawChannelId = getSelectedChannelId();
    const channelId = rawChannelId ? Number(rawChannelId) : NaN;
    if (!Number.isFinite(channelId)) return;

    if (tailCursor === null) {
      updateTailCursor();
      if (tailCursor === null) {
        // No message to read on from: the chat is empty, or couldn't be read. It is read whole until there is one, or
        // the first words from a phone (and the chat itself, once the server is back) would never show.
        pollTickInFlight = true;
        syncing = true;
        try {
          const payload = await listChatMessages(channelId);
          if (getSelectedChannelId() !== rawChannelId || !liveUpdatesEligible) return;
          messagesError = null;
          noteRead();
          applyIncoming(payload);
          caughtUp();
          resetPollErrors();
        } catch {
          pollErrorStreak += 1;
          restartPollingTimer();
        } finally {
          if (getSelectedChannelId() === rawChannelId) {
            syncing = false;
          }
          pollTickInFlight = false;
        }
        return;
      }
    }

    pollTickInFlight = true;
    syncing = true;
    try {
      const cursor = tailCursor;
      const tailPayload = await listChatMessages(channelId, {
        after: cursor.created_at,
        afterId: cursor.external_id,
        limit: TAIL_LIMIT
      });
      if (getSelectedChannelId() !== rawChannelId || !liveUpdatesEligible) return;
      noteRead();
      if (tailPayload.length > 0) {
        applyIncoming(tailPayload);
      }

      if (!liveUpdatesEligible) return;
      // The recent ones, the one waiting for its answer (an emoji alone lands on it), and those whose link's card is still
      // being made
      const recent = recentMessagePks(messages, RECENT_RESYNC_K);
      const waiting = recentMessagePks(messages.filter((m) => m.id === awaitingReplyTo), 1);
      const messagePks = [...new Set([...recent, ...waiting, ...awaitingCardPks(messages, Date.now())])];
      if (messagePks.length > 0) {
        const resyncPayload = await listChatMessages(channelId, { messagePks });
        if (getSelectedChannelId() !== rawChannelId || !liveUpdatesEligible) return;
        noteRead();
        if (resyncPayload.length > 0) {
          settle(resyncPayload);
          messages = mergeChatHistoryMessages(messages, resyncPayload);
          updateTailCursor();
        }
      }
      // A full page means more is waiting from before: the next poll reads on first
      if (tailPayload.length < TAIL_LIMIT) caughtUp();
      resetPollErrors();
    } catch {
      pollErrorStreak += 1;
      restartPollingTimer();
    } finally {
      if (getSelectedChannelId() === rawChannelId) {
        syncing = false;
      }
      pollTickInFlight = false;
    }
  }

  function handleVisibilityChange() {
    documentVisible = document.visibilityState === 'visible';
  }

  /** Reset the conversation view (channel switch): drop messages/cursor/agent indicators. */
  function resetConversation() {
    watch = null;
    messages = [];
    tailCursor = null;
    awaitingReplyTo = null;
    voicePending = new Set();
  }

  /** Reset + clear any load error (no channel selected / nothing to show). */
  function clearConversation() {
    resetConversation();
    messagesError = null;
  }

  /** Full (re)load of a channel's history — replaces the message list and tail cursor. */
  async function loadConversation(channelId: number) {
    messagesLoading = true;
    messagesError = null;
    watch = null;
    messages = [];
    tailCursor = null;
    try {
      const payload = await listChatMessages(channelId);
      settle(payload);
      messages = sortChatHistoryMessages(payload);
      updateTailCursor();
      // A loaded history is never news, so it always starts a new stretch, even over another load's
      lastReadAt = Date.now();
      watch = liveUpdatesEligible ? ++watches : null;
      resetPollErrors();
    } catch (err) {
      messagesError = errorMessage(err);
    } finally {
      messagesLoading = false;
    }
  }

  /** Next monotonically-decreasing placeholder pk for an optimistic (unsent) row. */
  function nextOptimisticPk(): number {
    return optimisticMessagePk--;
  }

  function addOptimisticMessage(message: ChatHistoryMessage) {
    if (optimisticIsSuperseded(messages, message)) return;
    messages = mergeChatHistoryMessages(messages, [message]);
  }

  /** A message's emojis as the core has just answered them. */
  function setEmojis(id: string, emojis: MessageEmojis) {
    messages = messages.map((m) => (m.id === id ? { ...m, metadata: { ...m.metadata, emojis } } : m));
  }

  /** The face test's made-up reply (Hiro Row 1 - Body; the dev admin only) arrives as a polled one would. */
  function addLocalReply(message: ChatHistoryMessage) {
    applyIncoming([message]);
  }

  /** After a send from this page: its reply is this page's to speak, the typing indicator shows until it comes, and
   *  (when Hiro has a voice) so does its voice being made, unless the reply goes with none. */
  function markAgentReplyPending(sentId: string, canSpeak: boolean) {
    sentHere = new Set([...sentHere, sentId]);
    awaitingReplyTo = sentId;
    // An earlier one already answered isn't waited for any longer
    const unanswered = [...voicePending].filter((id) => !messages.some((m) => answersOneOf(m, new Set([id]))));
    voicePending = new Set(canSpeak ? [...unanswered, sentId] : unanswered);
    settle(messages);
  }

  /** One-time runtime boot: document-visibility tracking + mark the section mounted. */
  function startRuntime() {
    messagesSectionMounted = true;
    if (browser) {
      documentVisible = document.visibilityState === 'visible';
      document.addEventListener('visibilitychange', handleVisibilityChange);
    }
  }

  function dispose() {
    messagesSectionMounted = false;
    if (browser) {
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    }
    stopPolling();
  }

  function setPageMessagesActive(active: boolean) {
    pageMessagesActive = active;
  }

  function setOverlayActive(active: boolean) {
    overlayActive = active;
  }

  return {
    /** The chat shows somewhere: its page or the floating window. */
    get onScreen(): boolean {
      return pageMessagesActive || overlayActive;
    },
    startRuntime,
    dispose,
    setPageMessagesActive,
    setOverlayActive,

    loadConversation,
    resetConversation,
    clearConversation,
    resetPollErrors,

    nextOptimisticPk,
    addOptimisticMessage,
    setEmojis,
    addLocalReply,
    markAgentReplyPending,

    get messages(): ChatHistoryMessage[] {
      return messages;
    },
    get messagesLoading(): boolean {
      return messagesLoading;
    },
    /** The unbroken stretch of watching the chat now, or null while it isn't watched (or its history is loading). */
    get watch(): number | null {
      return messagesLoading ? null : watch;
    },
    /** The messages this open page sent itself. */
    get sentHere(): ReadonlySet<string> {
      return sentHere;
    },
    get messagesError(): string | null {
      return messagesError;
    },
    get syncing(): boolean {
      return syncing;
    },
    get agentTyping(): boolean {
      return awaitingReplyTo !== null;
    },
    /** Hiro is asking again for the awaited reply (an answer came back empty, or a model failed). */
    get agentTryingAgain(): boolean {
      return tryingAgain(messages, awaitingReplyTo);
    },
    get agentVoiceGeneratingMessageId(): string | null {
      return agentVoiceGeneratingMessageId;
    },
    /** This voice message of a person's is being written down now. */
    beingTranscribed(message: ChatHistoryMessage): boolean {
      return beingTranscribed(message, awaitingReplyTo);
    },
    get liveUpdatesPaused(): boolean {
      return liveUpdatesPaused;
    }
  };
}
