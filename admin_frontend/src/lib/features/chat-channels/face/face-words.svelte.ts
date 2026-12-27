// The words under Hiro's face and the mouth's beats for them, while a message is said. With a voice they follow the
// sound's own place (voice-player.svelte.ts), so a pause, a jump, another speed or a window made small keeps them right;
// with none, a reading clock runs through them at a speaking pace.
import { untrack } from 'svelte';
import { getWordSounds } from '$lib/api/voice';
import { voicePlayer } from '$lib/features/chat-channels/voice-player.svelte';
import type { MouthBeat } from './mouth-track';
import { beatsFrom, lineAt, timelineOf, wordAt, wordsSaid, type SpokenPiece } from './speech-timeline';

/** What is said: the message's words, and its voice's pieces when they are known. */
type Said = { n: number; text: string; pieces: SpokenPiece[] | null; voice: boolean; sounds: string[] };

/** A reply with no words to show (a picture) still speaks for a moment. */
const NO_WORDS_SECONDS = 1.8;
/** The words' sounds come from the core; past this wait, the words are timed evenly instead. */
const SOUNDS_WAIT_MS = 1_500;
/** How often the reading clock moves. Not by the page's frames: a page in the background gets none. */
const READ_EVERY_MS = 50;

/** Each word's sounds, from the core in one call; none (even timing) when it can't answer in time. */
async function soundsOf(words: string[]): Promise<string[]> {
  if (!words.length) return [];
  try {
    return (await getWordSounds(words, AbortSignal.timeout(SOUNDS_WAIT_MS))).sounds;
  } catch (e) {
    // The core logs why; here the mouth just opens once a word.
    console.warn("Hiro's face: no sounds for this reply's words; the mouth opens once a word", e);
    return [];
  }
}

/** @param chars how many letters one subtitle may hold, for the face's size now.
 *  @param mouth the mouth's beats from now on; null when nothing is said. */
export function createFaceWords(chars: () => number, mouth: (beats: MouthBeat[] | null) => void) {
  let said = $state.raw<Said | null>(null);
  let readAt = $state(0);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let count = 0;

  const timeline = $derived(
    said && timelineOf(said, chars(), said.sounds, said.voice && voicePlayer.length ? voicePlayer.length : null)
  );
  const end = $derived(timeline?.lines.length ? timeline.end : NO_WORDS_SECONDS);
  const at = $derived(said?.voice ? voicePlayer.at : readAt);
  const line = $derived(timeline && lineAt(timeline, at));
  const word = $derived(line ? wordAt(line, at) : -1);
  const rate = $derived(said?.voice ? voicePlayer.rate : 1);
  const going = $derived(!!said && (!said.voice || voicePlayer.playing));

  // The mouth is handed a subtitle's beats once, and again when the sound's place no longer runs on from there
  $effect(() => {
    void voicePlayer.jumps;
    mouth(line && going ? beatsFrom(line, untrack(() => at), rate) : null);
  });

  function stop() {
    clearTimeout(timer);
    count++; // one whose sounds are still on their way doesn't start
    said = null;
  }

  function read(from: number, over: () => void) {
    readAt = (performance.now() - from) / 1000;
    if (readAt < end) {
      timer = setTimeout(() => read(from, over), READ_EVERY_MS);
      return;
    }
    stop();
    over();
  }

  return {
    stop,
    /** The words of the voice in the player, at its own place. Their sounds join them when they come. */
    async withVoice(text: string, pieces: SpokenPiece[] | null) {
      stop();
      const n = ++count;
      said = { n, text, pieces, voice: true, sounds: [] };
      const sounds = await soundsOf(wordsSaid(text, pieces));
      if (said?.n === n) said = { ...said, sounds };
    },
    /** The words alone, at a speaking pace, once their sounds are here: `begin` as they start, `over` as they end. */
    async read(text: string, begin: () => void, over: () => void) {
      stop();
      const n = ++count;
      const sounds = await soundsOf(wordsSaid(text, null));
      if (n !== count) return;
      readAt = 0;
      said = { n, text, pieces: null, voice: false, sounds };
      begin();
      read(performance.now(), over);
    },
    /** Real seconds until the last word is over. */
    get left() {
      return said ? Math.max(0, end - at) / rate : 0;
    },
    /** The subtitle up now, numbered so the same words twice still show as a new one, or null. */
    get subtitle() {
      return line && said ? { n: `${said.n}.${line.n}`, words: line.words } : null;
    },
    /** Which of its words is being said now (-1 before the first). */
    get word() {
      return word;
    }
  };
}
