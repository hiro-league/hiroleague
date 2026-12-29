// Drives Hiro's face from the chat page's own state (Hiro Row 1 - Body). What Hiro is doing comes from the composer,
// the send, the reply's arrival and the voice player (phase 2). Phase 3: the face says a message of Hiro's whenever
// Hiro speaks it, the same way every time: its feeling, its words under the face as subtitles (a sentence at a time,
// each word lit as it is said), and the mouth following the words' sounds (read by the core, any language) and, with a
// voice, the voice's loudness.
//
// - Only the reply to a message sent from this open page is new (just-arrived.ts), and only while the chat is being
//   watched. Every other message (a reply on WhatsApp or the phone, one Hiro sends by itself, one that came while the
//   chat was closed) lands in the list without a word; its play button plays it.
// - A new reply that has its voice: the face plays the voice, and says the reply with it.
// - A new reply whose voice is still being made: Hiro still thinks; when the voice lands the face plays it, and if it
//   never comes, the face says the words at a speaking pace.
// - A new reply with no voice: the face says it at a speaking pace.
// - Any voice of Hiro's in the player (from the chat, or by the face): the face says its message at the sound's own
//   place, waits while it is paused, and stops when it stops. A person's own voice never makes Hiro speak.
//
// Phase 10: Hiro first reacts to the person's message. The reaction lands on their message while Hiro thinks: the face
// moves into it, plays its action, and fades slowly toward the calm rest. The reply's own feeling takes over when the
// reply's words arrive, not its voice; a reply that carries none leaves the reaction fading.
//
// Any message of Hiro's can be shown again (face-replay.svelte.ts): the reaction to the message it answers first, then
// the message as it was when it was new, from what the core kept on both.
//
// A reply whose feeling a model picks is sent before the pick, so it can land a moment after the words: the face stays
// as it is until then, and the feeling, the strip's sign and the action join the words already being said.
import { untrack } from 'svelte';
import {
  historyMessageFirstAudio,
  historyMessageText,
  type ChatHistoryMessage
} from '$lib/api/chat-channels';
import { voicePlayer } from '$lib/features/chat-channels/voice-player.svelte';
import type { ChatChannelsPageController } from '$lib/features/chat-channels/state/chat-channels-controller.svelte';
import { STRIP_SIGNS } from '$lib/features/hiro-face/body/strip-signs.js';
import { ACTIONS } from '$lib/features/hiro-face/body/actions.js';
import { FEELINGS } from '$lib/features/hiro-face/body/feelings.js';
import {
  expressionSettled,
  faceDoing,
  feelingIn,
  feelingOf,
  actionOf,
  lateWhen,
  stripSignOf,
  type FaceFeeling,
  type FaceAction,
  type StripSign
} from './face-doing';
import { faceReplay, reactionBefore } from './face-replay.svelte';
import { createFaceWords } from './face-words.svelte';
import { justArrived, NOTHING_SEEN } from './just-arrived';
import type { MouthBeat } from './mouth-track';
import { piecesOf } from './speech-timeline';
import { listenTo } from './voice-level';

/** A feeling holds at least this long, and a moment past the reply's last subtitle. */
const HOLD_SECONDS = 8;
const HOLD_PAST_SECONDS = 2;
/** A reaction holds this long while Hiro thinks, then fades slowly toward the calm rest. */
const REACTION_HOLD_SECONDS = 3;
/** A message shown again starts a moment after the press, once the face has come out and has its size; the reaction shows
 *  this long before the words, or as long as its action lasts. */
const REPLAY_START_MS = 300;
const REPLAY_REACTION_SECONDS = 2.5;
/** A voice being made that hasn't landed by then isn't coming: the words are said without it. */
const VOICE_WAIT_MS = 90_000;
/** What the driver hands the face. */
export type FaceOut = {
  /** A reply's feeling, and how long it holds before it fades to rest. */
  feeling: (f: FaceFeeling, holdSeconds: number) => void;
  /** The strip's sign that goes with the message being said, as it starts. */
  strip: (sign: StripSign) => void;
  /** The mouth's beats for the subtitle up now; null when none. */
  say: (beats: MouthBeat[] | null) => void;
  /** How loud the voice is now; null when there is no voice. */
  voice: (level: (() => number | null) | null) => void;
  /** An action (a laugh, turning off), played over the face; `during` over words being said. Returns its length (s). */
  act: (h: FaceAction, during: boolean) => number;
};

/** @param subtitleChars how many letters one subtitle may hold, for the face's size now. */
export function createFaceDriver(ctrl: ChatChannelsPageController, out: FaceOut, subtitleChars: () => number) {
  const words = createFaceWords(subtitleChars, out.say);
  // Hiro's words are being said with no voice (or it acts before or after its words).
  let reading = $state(false);
  // The voice of Hiro's the face says, playing or paused; null for a person's own.
  const voice = $derived(voicePlayer.current?.hiro ? voicePlayer.current : null);
  // A new reply's voice is being made: Hiro still thinks until it lands.
  let voiceComing = $state<ChatHistoryMessage | null>(null);
  let readingTimer: ReturnType<typeof setTimeout> | undefined;
  let voiceTimer: ReturnType<typeof setTimeout> | undefined;
  // Each saying is numbered: one that a newer one replaced, or a stop ended, goes no further.
  let saying = 0;
  // A new reply's action, until it is played: only a reply that just arrived acts, never one played again.
  let pending: { id: string; h: FaceAction } | null = null;
  // Played when the words being said end: an action that comes after them.
  let afterWords: (() => void) | null = null;
  let actionTimer: ReturnType<typeof setTimeout> | undefined;
  // The face showed a reaction to the person's message, and the reply to it hasn't arrived yet.
  let reacting = false;
  // A new reply that followed a reaction and carries no feeling of its own: saying it leaves the reaction fading.
  let quietReply: string | null = null;
  // The new reply whose feeling hasn't landed yet (it is picked after the words are sent).
  let awaited: string | null = null;
  // A message shown again: the reaction before its words is up; and a voice's file is on its way.
  let recalling = $state(false);
  let voiceLoading = $state(false);
  let replayTimer: ReturnType<typeof setTimeout> | undefined;
  // The message whose words are about to be said (their sounds are on the way).
  let starting: string | null = null;
  // The feeling of the message being said, shown again when a paused voice goes on.
  let feltNow: FaceFeeling | null = null;
  // The voice the face itself asked the player for.
  let askedHere: unknown = null;

  /** The message as the list holds it now: its feeling may have landed since it was handed on. */
  const latest = (message: ChatHistoryMessage) => ctrl.messages.find((m) => m.id === message.id) ?? message;

  /** The feeling to show while a message of Hiro's is said: its own; else at rest, unless it follows a reaction. */
  function feelingToShow(message: ChatHistoryMessage): FaceFeeling | null {
    const waits = message.id === quietReply || message.id === awaited;
    return feelingIn(message.metadata, FEELINGS) ?? (waits ? null : feelingOf(undefined, FEELINGS));
  }

  /** The new reply's action, taken once, when it plays at this point (`when`). */
  function takeAction(message: ChatHistoryMessage, when: FaceAction['when']): FaceAction | null {
    if (!pending || pending.id !== message.id || pending.h.when !== when) return null;
    const { h } = pending;
    pending = null;
    return h;
  }

  /** An action that comes before the words: the reply's feeling moves in, Hiro acts (laughs), then `go` says the words. */
  function before(message: ChatHistoryMessage, go: () => void): boolean {
    const h = takeAction(message, 'before');
    if (!h) return false;
    const mine = ++saying;
    stop();
    reading = true;
    const seconds = out.act(h, false);
    const felt = feelingToShow(message);
    if (felt) out.feeling(felt, HOLD_SECONDS + seconds);
    actionTimer = setTimeout(() => {
      if (mine === saying) go();
    }, seconds * 1000);
    return true;
  }

  function stop() {
    clearTimeout(readingTimer);
    starting = null;
    feltNow = null;
    reading = false;
    words.stop();
  }

  /** The words are over: an action that comes after them, else rest. */
  function wordsOver() {
    const then = afterWords;
    afterWords = null;
    stop();
    then?.();
  }

  /** An action after the words: Hiro is still "speaking" (lit) while it acts, then rests. */
  function actAfter(h: FaceAction) {
    reading = true;
    const seconds = out.act(h, false);
    readingTimer = setTimeout(stop, seconds * 1000);
  }

  /** A message's words begin: its feeling, the strip's sign, and its action. */
  function begin(message: ChatHistoryMessage) {
    starting = null;
    const during = takeAction(message, 'during');
    const after = takeAction(message, 'after');
    feltNow = feelingToShow(latest(message));
    // An action after the words holds the feeling a little longer, as it plays over it.
    if (feltNow) out.feeling(feltNow, Math.max(HOLD_SECONDS, words.left + HOLD_PAST_SECONDS + (after ? 3 : 0)));
    const sign = stripSignOf(latest(message).metadata, STRIP_SIGNS);
    if (sign) out.strip(sign);
    if (during) out.act(during, true);
    afterWords = after ? () => actAfter(after) : null;
  }

  /** Says a message of Hiro's with no voice, at a speaking pace. */
  function sayMessage(message: ChatHistoryMessage) {
    saying++;
    stop();
    reading = true;
    starting = message.id;
    void words.read(historyMessageText(message), () => begin(message), wordsOver);
  }

  /** Plays a message's voice; once it plays, the face says the message with it. */
  async function playVoiceOf(message: ChatHistoryMessage) {
    if (before(message, () => void playVoiceOf(message))) return;
    const audio = historyMessageFirstAudio(message);
    if (!audio) return sayMessage(message);
    // Fix: a voice whose file came after something newer was said (or after a stop) played over it
    const mine = ++saying;
    voiceLoading = true;
    try {
      const started = voicePlayer.play({ channelId: message.channel_id, messageId: message.id, audio, hiro: true });
      askedHere = voicePlayer.asked;
      const plays = await started;
      if (!plays && mine === saying) stop(); // stopped before it began
    } catch (e) {
      if (mine !== saying) return;
      console.warn("Hiro's face: the reply's voice didn't play; its words are said without it", e);
      sayMessage(message);
    } finally {
      if (mine === saying || !voicePlayer.loading) voiceLoading = false;
    }
  }

  function stopWaitingForVoice() {
    clearTimeout(voiceTimer);
    voiceComing = null;
  }

  /** A new reply: played with its voice, waited for while its voice is made, or said at a speaking pace. `again`: an
   *  older one, shown again. */
  function newReply(message: ChatHistoryMessage, again = false) {
    if (!again) endReplay();
    stopWaitingForVoice();
    // Fix: a reply with no voice was said over an older one's voice still playing
    voicePlayer.stop();
    afterWords = null;
    const h = actionOf(message.metadata, ACTIONS);
    pending = h ? { id: message.id, h } : null;
    // The reply's own feeling rises as its words arrive, even while its voice is still being made (phase 10)
    const felt = feelingIn(message.metadata, FEELINGS);
    if (felt) out.feeling(felt, HOLD_SECONDS);
    awaited = again || expressionSettled(message.metadata) ? null : message.id;
    quietReply = reacting && !felt ? message.id : null;
    reacting = false;
    if (historyMessageFirstAudio(message)) return void playVoiceOf(message);
    if (ctrl.agentVoiceGeneratingMessageId === message.id) {
      saying++;
      stop();
      voiceComing = message;
      voiceTimer = setTimeout(() => {
        console.warn("Hiro's face: the reply's voice didn't come; its words are said without it");
        stopWaitingForVoice();
        sayNew(message);
      }, VOICE_WAIT_MS);
      return;
    }
    sayNew(message);
  }

  function endReplay() {
    clearTimeout(replayTimer);
    recalling = false;
    faceReplay.playing = null;
  }

  /** Ends whatever is being said or shown, but the voice in the player. */
  function dropOwn() {
    endReplay();
    stopWaitingForVoice();
    clearTimeout(actionTimer);
    pending = null;
    afterWords = null;
    voiceLoading = false;
    saying++;
    stop();
  }

  /** Stops whatever is being said or shown, its voice too. */
  function hush() {
    dropOwn();
    voicePlayer.stop();
  }

  /** The stop beside the words: as it was before anything was said. */
  function quiet() {
    hush();
    out.feeling(feelingOf(undefined, FEELINGS), 0);
  }

  /** Shows a message of Hiro's again: the reaction to the one it answers, then the message as when it was new. */
  function replay(id: string) {
    const message = ctrl.messages.find((m) => m.id === id);
    hush();
    if (!message) return;
    faceReplay.playing = id;
    recalling = true;
    replayTimer = setTimeout(() => {
      const { feeling, action } = reactionBefore(message, ctrl.messages, FEELINGS, ACTIONS);
      reacting = !!(feeling || action);
      if (feeling) out.feeling(feeling, REACTION_HOLD_SECONDS);
      const seconds = action ? out.act(action, false) : 0;
      replayTimer = setTimeout(
        () => {
          newReply(latest(message), true);
          recalling = false;
        },
        reacting ? Math.max(REPLAY_REACTION_SECONDS, seconds) * 1000 : 0
      );
    }, REPLAY_START_MS);
  }

  $effect(() => {
    const { asked } = faceReplay;
    if (!asked) return;
    untrack(() => {
      faceReplay.taken();
      if (asked.id) return replay(asked.id);
      quiet();
    });
  });

  // Over once nothing of it is left: neither the reaction, nor the words, nor the voice
  $effect(() => {
    if (faceReplay.playing && !recalling && !reading && !voiceLoading && !voice && !voiceComing) endReplay();
  });

  /** The new reply's feeling landed after its words: it joins them where they are now. */
  function feltLate(message: ChatHistoryMessage) {
    awaited = null;
    const soon = starting === message.id || voicePlayer.loading === message.id;
    const toCome = soon || voiceComing?.id === message.id;
    const now = reading || voice;
    const spoken = toCome ? 'to come' : now ? 'being said' : 'over';
    const left = now && !toCome ? words.left + HOLD_PAST_SECONDS : 0;
    const felt = feelingToShow(message);
    if (now && !toCome) feltNow = felt ?? feltNow;
    if (felt) out.feeling(felt, Math.max(HOLD_SECONDS, left));
    const h = actionOf(message.metadata, ACTIONS);
    if (toCome) {
      // Said with its words, as if it had come with them; a voice still being made leaves room for an action before it
      if (h) pending = { id: message.id, h: soon && h.when === 'before' ? { ...h, when: 'during' } : h };
      return;
    }
    const sign = stripSignOf(message.metadata, STRIP_SIGNS);
    if (sign) out.strip(sign);
    if (!h) return;
    const when = lateWhen(h.when, spoken);
    if (when === 'during') out.act(h, true);
    else if (when === 'after') afterWords = () => actAfter(h);
    else actAfter(h);
  }

  /** A new reply said with no voice: its action first when it comes before the words. */
  function sayNew(message: ChatHistoryMessage) {
    if (!before(message, () => sayMessage(message))) sayMessage(message);
  }

  let seen = NOTHING_SEEN;

  // The reply to a message sent from this page speaks, and Hiro's reaction to that message shows while it thinks
  // (phase 10); nothing else does (just-arrived.ts).
  $effect(() => {
    const now = {
      channel: ctrl.selectedChannelId,
      watch: ctrl.messagesWatch,
      sentHere: ctrl.messagesSentHere,
      messages: ctrl.messages
    };
    untrack(() => {
      const otherChannel = now.channel !== seen.channel;
      const watched = seen !== NOTHING_SEEN;
      const { seen: next, startOver, reply, reaction } = justArrived(seen, now);
      seen = next;
      if (startOver) {
        reacting = false;
        awaited = null;
        // A voice still being made would land unwatched: it isn't played later, nor the reply's action acted
        if (voiceComing) {
          stopWaitingForVoice();
          pending = null;
        }
        if (otherChannel && watched) hush();
        return;
      }
      if (reply) newReply(reply);
      const settled = awaited && now.messages.find((m) => m.id === awaited && expressionSettled(m.metadata));
      if (settled) feltLate(settled);
      if (reaction) {
        reacting = true;
        const felt = feelingIn(reaction.metadata, FEELINGS, 'reaction');
        if (felt) out.feeling(felt, REACTION_HOLD_SECONDS);
        const h = actionOf(reaction.metadata, ACTIONS, 'reaction');
        if (h) out.act(h, false);
      }
    });
  });

  // A reply's voice being made: when it lands on the message the face plays it; when it stops being made without
  // landing (it failed), the words are said without it.
  $effect(() => {
    const messages = ctrl.messages;
    const making = ctrl.agentVoiceGeneratingMessageId;
    untrack(() => {
      const waiting = voiceComing;
      if (!waiting) return;
      const now = messages.find((m) => m.id === waiting.id) ?? waiting;
      if (historyMessageFirstAudio(now)) {
        stopWaitingForVoice();
        void playVoiceOf(now);
      } else if (making !== waiting.id) {
        stopWaitingForVoice();
        sayNew(now);
      }
    });
  });

  // A voice asked for elsewhere (a message's own player) takes the place of what the face was doing by itself
  $effect(() => {
    const { asked } = voicePlayer;
    untrack(() => {
      if (asked && asked !== askedHere) dropOwn();
    });
  });

  // One of Hiro's voices in the player, from anywhere: the face says its message, the mouth opening with its loudness;
  // the words go when it stops or is over, and wait while it is paused.
  $effect(() => {
    const clip = voice;
    if (!clip) return;
    const message = untrack(() => ctrl.messages.find((m) => m.id === clip.messageId));
    if (!message) return;
    const mine = ++saying;
    const ear = listenTo(clip.el);
    out.voice(ear.level);
    untrack(() => {
      stop();
      void words.withVoice(historyMessageText(message), piecesOf(clip.audio.metadata));
      begin(message);
    });
    return () => {
      ear.stop();
      out.voice(null);
      if (mine !== saying) return; // something newer is being said already
      untrack(() => {
        if (voicePlayer.ended) return wordsOver();
        afterWords = null;
        stop();
      });
    };
  });

  // A voice that goes on after a pause: its feeling had faded meanwhile
  let wasPaused = false;
  $effect(() => {
    const paused = !!voice && !voicePlayer.playing;
    untrack(() => {
      if (wasPaused && voice && !paused && feltNow) {
        out.feeling(feltNow, Math.max(HOLD_SECONDS, words.left + HOLD_PAST_SECONDS));
      }
      wasPaused = paused;
    });
  });

  $effect(() => () => {
    clearTimeout(actionTimer);
    clearTimeout(readingTimer);
    clearTimeout(voiceTimer);
    endReplay();
    voicePlayer.stop();
    words.stop();
  });

  const doing = $derived(
    faceDoing({
      drafting: ctrl.draftMessage.trim().length > 0,
      recording: ctrl.recordingStartedAt !== null,
      agentTyping: ctrl.agentTyping || voiceComing !== null || recalling,
      voicePlaying: !!voice && voicePlayer.playing,
      reading
    })
  );

  return {
    get doing() {
      return doing;
    },
    /** The words under the face now, and which of them is being said. */
    words,
    /** Something is being said, with a voice or without: it can be stopped. */
    get saying() {
      return reading || recalling || voiceLoading || !!voice;
    },
    stop: quiet
  };
}
