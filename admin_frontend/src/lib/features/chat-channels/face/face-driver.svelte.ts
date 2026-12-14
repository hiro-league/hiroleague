// Drives Hiro's face from the chat page's own state (Hiro Row 1 - Body). What Hiro is doing comes from the composer,
// the send, the reply's arrival and the voice player (phase 2); a new message of Hiro's hands the face the feeling it
// carries, or neutral when it carries none, and shows its words under the face as subtitles, one sentence after the
// other, each word lit as it is said, for as long as Hiro speaks it (phase 3). The mouth follows the syllables of the
// words' sounds, which the core reads (any language), and, when the reply has a voice, the voice's loudness; the
// subtitles then last as long as the voice.
import { fromStore } from 'svelte/store';
import { untrack } from 'svelte';
import { historyMessageText } from '$lib/api/chat-channels';
import { getWordSounds } from '$lib/api/voice';
import { chatAudioActive, chatAudioPlaying } from '$lib/features/chat-channels/chat-audio-coordinator';
import type { ChatChannelsPageController } from '$lib/features/chat-channels/state/chat-channels-controller.svelte';
import { faceDoing, feelingOf, type FaceFeeling } from './face-doing';
import { speechTiming, wordsOf, type MouthBeat, type SpokenWord } from './mouth-track';
import { retimed, spokenMs, subtitlesOf, type Subtitle } from './subtitles';
import { listenTo } from './voice-level';

/** A reply with no words to show (a picture, a voice note) still speaks for a moment. */
const NO_WORDS_MS = 1_800;
/** A feeling holds at least this long, and a moment past the reply's last subtitle. */
const HOLD_SECONDS = 8;
const HOLD_PAST_SECONDS = 2;
/** A voice that starts this soon after its reply arrived is that reply's voice: its subtitles follow it. */
const VOICE_FOLLOWS_MS = 6_000;
/** The words' sounds come from the core; past this wait, the words are timed evenly instead. */
const SOUNDS_WAIT_MS = 1_500;

/** Each subtitle's words' sounds, from the core in one call; none (even timing) when it can't answer in time. */
async function soundsOf(subs: Subtitle[]): Promise<string[][]> {
  const perSub = subs.map((s) => wordsOf(s.text));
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

/** What the driver hands the face. */
export type FaceOut = {
  /** A reply's feeling, and how long it holds before it fades to rest. */
  feeling: (f: FaceFeeling, holdSeconds: number) => void;
  /** The mouth's beats for the subtitle up now; null when none. */
  say: (beats: MouthBeat[] | null) => void;
  /** How loud the voice is now; null when there is no voice. */
  voice: (level: (() => number | null) | null) => void;
};

/** @param subtitleChars how many letters one subtitle may hold, for the face's size now. */
export function createFaceDriver(ctrl: ChatChannelsPageController, out: FaceOut, subtitleChars: () => number) {
  const voice = fromStore(chatAudioPlaying);
  const clip = fromStore(chatAudioActive);
  let reading = $state(false);
  // The subtitle up now, its words, numbered so the same words twice still show as a new one; and the word being said.
  let subtitle = $state<(Subtitle & { n: number; words: SpokenWord[] }) | null>(null);
  let word = $state(-1);
  let readingTimer: ReturnType<typeof setTimeout> | undefined;
  let wordTimers: ReturnType<typeof setTimeout>[] = [];
  let shown = 0;
  // The reply being spoken: its subtitles, their words' sounds (once here), its feeling, when it arrived, and how long
  // its voice lasts when it has one.
  type Reply = { subs: Subtitle[]; sounds: string[][] | null; feeling: FaceFeeling; at: number; voiceMs: number | null };
  let reply: Reply | null = null;

  // Its words, timed by the voice when it has one, else at a speaking pace.
  function say(r: Reply) {
    if (r.sounds) speak(r.voiceMs ? retimed(r.subs, r.voiceMs) : r.subs, r.sounds, r.feeling);
  }

  function clearWords() {
    for (const t of wordTimers) clearTimeout(t);
    wordTimers = [];
    word = -1;
  }

  function stop() {
    clearTimeout(readingTimer);
    clearWords();
    reading = false;
    subtitle = null;
    out.say(null);
  }

  // Each subtitle in turn, the mouth following its words and each word lit as it is said; Hiro speaks until the last
  // one goes.
  function play(subs: Subtitle[], sounds: string[][], i: number) {
    clearWords();
    if (i >= subs.length) return stop();
    const { beats, words } = speechTiming(subs[i].text, subs[i].ms / 1000, sounds[i]);
    subtitle = { ...subs[i], n: ++shown, words };
    out.say(beats);
    wordTimers = words.map((w, k) => setTimeout(() => (word = k), w.at * 1000));
    readingTimer = setTimeout(() => play(subs, sounds, i + 1), subs[i].ms);
  }

  function speak(subs: Subtitle[], sounds: string[][], feeling: FaceFeeling) {
    const ms = subs.length ? spokenMs(subs) : NO_WORDS_MS;
    out.feeling(feeling, Math.max(HOLD_SECONDS, ms / 1000 + HOLD_PAST_SECONDS));
    clearTimeout(readingTimer);
    reading = true;
    if (subs.length) play(subs, sounds, 0);
    else readingTimer = setTimeout(stop, ms);
  }

  let channel: string | null = null;
  let primed = false;
  // The channel's history has started loading: before that, its empty list isn't its history yet.
  let loadStarted = false;
  let lastReplyId: string | null = null;

  // A reply that arrives while the page is open speaks; the replies already there when a channel opens don't.
  $effect(() => {
    const ch = ctrl.selectedChannelId;
    const loading = ctrl.messagesLoading;
    const newest = ctrl.messages.findLast((m) => m.sender_type !== 'user');
    untrack(() => {
      if (ch !== channel) {
        channel = ch;
        primed = false;
        loadStarted = false;
        reply = null;
        stop();
      }
      if (loading) {
        loadStarted = true;
        return;
      }
      // Fix: the page opens with an empty list before its history loads; taking that as the start made the history's
      // newest reply speak as if it had just arrived.
      if (!primed && !loadStarted && !newest) return;
      if (!primed) {
        primed = true;
        lastReplyId = newest?.id ?? null;
        return;
      }
      if (!newest || newest.id === lastReplyId) return;
      lastReplyId = newest.id;
      const subs = subtitlesOf(historyMessageText(newest), subtitleChars());
      const ours: Reply = { subs, sounds: null, feeling: feelingOf(newest.metadata), at: Date.now(), voiceMs: null };
      reply = ours;
      // Hiro is speaking from now; the words start once their sounds are here (a moment), unless a newer reply or
      // another channel came meanwhile.
      stop();
      reading = true;
      void soundsOf(subs).then((sounds) => {
        if (reply !== ours) return;
        ours.sounds = sounds;
        say(ours);
      });
    });
  });

  // A voice playing: the mouth opens with its loudness. When it is the new reply's voice, the reply's subtitles start
  // again with it and last as long as it does.
  $effect(() => {
    const el = clip.current;
    if (!el) return;
    const ear = listenTo(el);
    out.voice(ear.level);
    const ours = untrack(() => reply && reading && Date.now() - reply.at < VOICE_FOLLOWS_MS && reply.subs.length);
    const follow = () => {
      if (!reply || !Number.isFinite(el.duration) || el.duration <= 0) return;
      reply.voiceMs = (el.duration * 1000) / (el.playbackRate || 1);
      // Before its words' sounds are here, they start with the voice's timing when they come.
      say(reply);
    };
    if (ours) {
      if (Number.isFinite(el.duration)) follow();
      else el.addEventListener('loadedmetadata', follow, { once: true });
    }
    return () => {
      el.removeEventListener('loadedmetadata', follow);
      ear.stop();
      out.voice(null);
    };
  });

  $effect(() => () => {
    clearTimeout(readingTimer);
    clearWords();
  });

  const doing = $derived(
    faceDoing({
      drafting: ctrl.draftMessage.trim().length > 0,
      recording: ctrl.recordingStartedAt !== null,
      agentTyping: ctrl.agentTyping,
      voicePlaying: voice.current,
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
