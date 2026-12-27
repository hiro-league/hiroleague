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
// - Any clip of Hiro's played (from the chat, or by the face): the face says that clip's message, timed to the clip,
//   and stops when the clip stops. A clip of a person's own never makes Hiro speak.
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
import { fromStore, get } from 'svelte/store';
import { untrack } from 'svelte';
import {
  fetchChatMessageAttachmentBlob,
  historyMessageFirstAudio,
  historyMessageText,
  parseMessageAttachmentSlot,
  type ChatHistoryMessage
} from '$lib/api/chat-channels';
import { getWordSounds } from '$lib/api/voice';
import {
  chatAudioActive,
  chatAudioPlaybackRate,
  pauseChatAudio,
  releaseChatAudioPlayback,
  takeoverChatAudioPlayback
} from '$lib/features/chat-channels/chat-audio-coordinator';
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
import { justArrived, NOTHING_SEEN } from './just-arrived';
import { speechTiming, wordsOf, type MouthBeat, type SpokenWord } from './mouth-track';
import { retimed, spokenMs, subtitlesOf, type Subtitle } from './subtitles';
import { listenTo } from './voice-level';

/** A reply with no words to show (a picture) still speaks for a moment. */
const NO_WORDS_MS = 1_800;
/** A feeling holds at least this long, and a moment past the reply's last subtitle. */
const HOLD_SECONDS = 8;
const HOLD_PAST_SECONDS = 2;
/** A reaction holds this long while Hiro thinks, then fades slowly toward the calm rest. */
const REACTION_HOLD_SECONDS = 3;
/** A message shown again starts a moment after the press, once the face has come out and has its size; the reaction shows
 *  this long before the words, or as long as its action lasts. */
const REPLAY_START_MS = 300;
const REPLAY_REACTION_SECONDS = 2.5;
/** The words' sounds come from the core; past this wait, the words are timed evenly instead. */
const SOUNDS_WAIT_MS = 1_500;
/** A voice being made that hasn't landed by then isn't coming: the words are said without it. */
const VOICE_WAIT_MS = 90_000;
/** How long the face waits to learn a clip's length before timing the words at a speaking pace. */
const CLIP_LENGTH_WAIT_MS = 3_000;

/** Each subtitle's words' sounds, from the core in one call; none (even timing) when it can't answer in time. */
async function soundsOf(subs: Subtitle[]): Promise<string[][]> {
  const perSub = subs.map((s) => wordsOf(s.text));
  if (!perSub.some((w) => w.length)) return perSub.map(() => []);
  try {
    const { sounds } = await getWordSounds(perSub.flat(), AbortSignal.timeout(SOUNDS_WAIT_MS));
    let at = 0;
    return perSub.map((words) => sounds.slice(at, (at += words.length)));
  } catch (e) {
    // The core logs why; here the mouth just opens once a word.
    console.warn("Hiro's face: no sounds for this reply's words; the mouth opens once a word", e);
    return perSub.map(() => []);
  }
}

/** A clip's length as heard (its playback speed counted), or null when it can't be read soon. */
function clipMs(el: HTMLAudioElement): Promise<number | null> {
  const now = () =>
    Number.isFinite(el.duration) && el.duration > 0 ? (el.duration * 1000) / (el.playbackRate || 1) : null;
  const known = now();
  if (known !== null) return Promise.resolve(known);
  return new Promise((done) => {
    const timer = setTimeout(() => done(now()), CLIP_LENGTH_WAIT_MS);
    el.addEventListener(
      'loadedmetadata',
      () => {
        clearTimeout(timer);
        done(now());
      },
      { once: true }
    );
  });
}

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
  const clip = fromStore(chatAudioActive);
  // Hiro's words are being said: at a speaking pace, or with a voice.
  let reading = $state(false);
  // One of Hiro's clips is playing.
  let hiroVoice = $state(false);
  // A new reply's voice is being made: Hiro still thinks until it lands.
  let voiceComing = $state<ChatHistoryMessage | null>(null);
  // The subtitle up now, its words, numbered so the same words twice still show as a new one; and the word being said.
  let subtitle = $state<(Subtitle & { n: number; words: SpokenWord[] }) | null>(null);
  let word = $state(-1);
  let readingTimer: ReturnType<typeof setTimeout> | undefined;
  let voiceTimer: ReturnType<typeof setTimeout> | undefined;
  let wordTimers: ReturnType<typeof setTimeout>[] = [];
  let shown = 0;
  // Each saying is numbered: one that a newer one replaced (or a stopped clip ended) stops where it is.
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
  // The message whose words are about to be said (their sounds are on the way), and when the ones being said end.
  let starting: string | null = null;
  let wordsEndAt = 0;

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

  function clearWords() {
    for (const t of wordTimers) clearTimeout(t);
    wordTimers = [];
    word = -1;
  }

  function stop() {
    clearTimeout(readingTimer);
    clearWords();
    starting = null;
    reading = false;
    subtitle = null;
    out.say(null);
  }

  // Each subtitle in turn, the mouth following its words and each word lit as it is said; Hiro speaks until the last
  // one goes.
  function play(subs: Subtitle[], sounds: string[][], i: number) {
    clearWords();
    if (i >= subs.length) {
      const then = afterWords;
      afterWords = null;
      stop();
      then?.();
      return;
    }
    const { beats, words } = speechTiming(subs[i].text, subs[i].ms / 1000, sounds[i]);
    subtitle = { ...subs[i], n: ++shown, words };
    out.say(beats);
    wordTimers = words.map((w, k) => setTimeout(() => (word = k), w.at * 1000));
    readingTimer = setTimeout(() => play(subs, sounds, i + 1), subs[i].ms);
  }

  /** An action after the words: Hiro is still "speaking" (lit) while it acts, then rests. */
  function actAfter(h: FaceAction) {
    reading = true;
    const seconds = out.act(h, false);
    readingTimer = setTimeout(stop, seconds * 1000);
  }

  /** Says a message of Hiro's: its feeling and its words, timed to its clip when one plays, else at a speaking pace. */
  async function sayMessage(message: ChatHistoryMessage, voice: HTMLAudioElement | null) {
    const mine = ++saying;
    stop();
    reading = true;
    voiceLoading = false;
    starting = message.id;
    const subs = subtitlesOf(historyMessageText(message), subtitleChars());
    const [sounds, voiceMs] = await Promise.all([soundsOf(subs), voice ? clipMs(voice) : Promise.resolve(null)]);
    if (mine !== saying) return;
    starting = null;
    const timed = voiceMs && subs.length ? retimed(subs, voiceMs) : subs;
    const ms = timed.length ? spokenMs(timed) : (voiceMs ?? NO_WORDS_MS);
    const during = takeAction(message, 'during');
    const after = takeAction(message, 'after');
    // An action after the words holds the feeling a little longer, as it plays over it.
    const extra = after ? 3 : 0;
    const { metadata } = latest(message);
    const felt = feelingToShow(latest(message));
    wordsEndAt = performance.now() + ms;
    if (felt) out.feeling(felt, Math.max(HOLD_SECONDS, ms / 1000 + HOLD_PAST_SECONDS + extra));
    const sign = stripSignOf(metadata, STRIP_SIGNS);
    if (sign) out.strip(sign);
    if (during) out.act(during, true);
    afterWords = after ? () => actAfter(after) : null;
    if (timed.length) play(timed, sounds, 0);
    else
      readingTimer = setTimeout(() => {
        const then = afterWords;
        afterWords = null;
        stop();
        then?.();
      }, ms);
  }

  /** Plays a message's voice; the clip, once playing, makes the face say the message. */
  async function playVoiceOf(message: ChatHistoryMessage) {
    if (before(message, () => void playVoiceOf(message))) return;
    const item = historyMessageFirstAudio(message);
    if (!item) return void sayMessage(message, null);
    // Fix: a voice whose file came after something newer was said (or after a stop) played over it
    const mine = ++saying;
    voiceLoading = true;
    const optimistic = item.metadata?.optimistic_audio_url;
    let url: string;
    let owned = false;
    try {
      if (typeof optimistic === 'string' && optimistic) url = optimistic;
      else {
        const slot = parseMessageAttachmentSlot(item.body) ?? 0;
        url = URL.createObjectURL(await fetchChatMessageAttachmentBlob(message.channel_id, message.id, slot));
        owned = true;
      }
    } catch (e) {
      if (mine !== saying) return;
      console.warn("Hiro's face: the reply's voice didn't load; its words are said without it", e);
      return void sayMessage(message, null);
    }
    if (mine !== saying) {
      if (owned) URL.revokeObjectURL(url);
      return;
    }
    const el = new Audio(url);
    el.playbackRate = get(chatAudioPlaybackRate);
    el.onplay = () => takeoverChatAudioPlayback(el, message.id);
    el.onpause = () => releaseChatAudioPlayback(el);
    el.onended = () => {
      releaseChatAudioPlayback(el);
      if (owned) URL.revokeObjectURL(url);
    };
    el.play().catch((e: unknown) => {
      if (mine !== saying) return; // stopped before it began
      console.warn("Hiro's face: the browser didn't let the voice play; its words are said without it", e);
      void sayMessage(message, null);
    });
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

  /** Stops whatever is being said or shown, and rests. */
  function hush() {
    endReplay();
    stopWaitingForVoice();
    clearTimeout(actionTimer);
    pending = null;
    afterWords = null;
    voiceLoading = false;
    saying++;
    stop();
    pauseChatAudio();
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
      hush();
      out.feeling(feelingOf(undefined, FEELINGS), 0);
    });
  });

  // Over once nothing of it is left: neither the reaction, nor the words, nor the voice
  $effect(() => {
    if (faceReplay.playing && !recalling && !reading && !voiceLoading && !hiroVoice && !voiceComing) endReplay();
  });

  /** The new reply's feeling landed after its words: it joins them where they are now. */
  function feltLate(message: ChatHistoryMessage) {
    awaited = null;
    const toCome = voiceComing?.id === message.id || starting === message.id;
    const words = toCome ? 'to come' : reading ? 'being said' : 'over';
    const left = reading && !toCome ? (wordsEndAt - performance.now()) / 1000 + HOLD_PAST_SECONDS : 0;
    const felt = feelingToShow(message);
    if (felt) out.feeling(felt, Math.max(HOLD_SECONDS, left));
    const h = actionOf(message.metadata, ACTIONS);
    if (toCome) {
      // Said with its words, as if it had come with them; a voice still being made leaves room for an action before it
      if (h) pending = { id: message.id, h: starting === message.id && h.when === 'before' ? { ...h, when: 'during' } : h };
      return;
    }
    const sign = stripSignOf(message.metadata, STRIP_SIGNS);
    if (sign) out.strip(sign);
    if (!h) return;
    const when = lateWhen(h.when, words);
    if (when === 'during') out.act(h, true);
    else if (when === 'after') afterWords = () => actAfter(h);
    else actAfter(h);
  }

  /** A new reply said with no voice: its action first when it comes before the words. */
  function sayNew(message: ChatHistoryMessage) {
    if (!before(message, () => void sayMessage(message, null))) void sayMessage(message, null);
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
        if (otherChannel) {
          endReplay();
          saying++;
          stop();
        }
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

  // One of Hiro's clips playing, from anywhere: the face says its message, timed to it, the mouth opening with its
  // loudness; when the clip stops, the words stop with it.
  $effect(() => {
    const active = clip.current;
    if (!active?.messageId) return;
    // Another clip played takes over from a message being shown again
    untrack(() => {
      if (recalling || faceReplay.playing !== active.messageId) endReplay();
    });
    const message = untrack(() => ctrl.messages.find((m) => m.id === active.messageId));
    if (!message || message.sender_type === 'user') return;
    stopWaitingForVoice();
    hiroVoice = true;
    const ear = listenTo(active.el);
    out.voice(ear.level);
    void sayMessage(message, active.el);
    return () => {
      ear.stop();
      out.voice(null);
      hiroVoice = false;
      saying++;
      stop();
    };
  });

  $effect(() => () => {
    clearTimeout(actionTimer);
    clearTimeout(readingTimer);
    clearTimeout(voiceTimer);
    endReplay();
    clearWords();
  });

  const doing = $derived(
    faceDoing({
      drafting: ctrl.draftMessage.trim().length > 0,
      recording: ctrl.recordingStartedAt !== null,
      agentTyping: ctrl.agentTyping || voiceComing !== null || recalling,
      voicePlaying: hiroVoice,
      reading
    })
  );

  return {
    get doing() {
      return doing;
    },
    /** The reply's words showing under the face now, or null. */
    get subtitle() {
      return subtitle;
    },
    /** Which of the subtitle's words is being said now (-1 before the first). */
    get word() {
      return word;
    }
  };
}
