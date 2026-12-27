// The voice player and the words under Hiro's face together: the words are always the ones at the sound's own place.
// The mouth's beats are speech-timeline.test.ts's (effects don't run here).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const fetched = vi.hoisted(() => ({ blob: () => Promise.resolve(new Blob()) }));
vi.mock('$lib/api/voice', () => ({ getWordSounds: () => Promise.resolve({ sounds: [] }) }));
vi.mock('$lib/api/chat-channels', async (real) => ({
  ...(await real<object>()),
  fetchChatMessageAttachmentBlob: () => fetched.blob()
}));

import { chatAudioPlaybackRate } from '$lib/features/chat-channels/chat-audio-coordinator';
import { voicePlayer } from '$lib/features/chat-channels/voice-player.svelte';
import { createFaceWords } from './face-words.svelte';

/** The browser's audio, as far as the player uses it. */
class FakeAudio {
  static made: FakeAudio[] = [];
  static refuse = false;
  currentTime = 0;
  duration = 10;
  paused = true;
  playbackRate = 1;
  defaultPlaybackRate = 1;
  onplay?: () => void;
  onpause?: () => void;
  onended?: () => void;
  ontimeupdate?: () => void;
  constructor(readonly src: string) {
    FakeAudio.made.push(this);
  }
  play() {
    if (FakeAudio.refuse) return Promise.reject(new Error('refused'));
    if (this.currentTime >= this.duration) this.currentTime = 0;
    this.paused = false;
    this.onplay?.();
    return Promise.resolve();
  }
  pause() {
    if (this.paused) return;
    this.paused = true;
    this.onpause?.();
  }
  /** The sound runs on to a place. */
  to(seconds: number) {
    this.currentTime = seconds;
    this.ontimeupdate?.();
  }
  finish() {
    this.to(this.duration);
    this.pause();
    this.onended?.();
  }
}

const pieces = [
  { text: 'One two.', start_ms: 0, end_ms: 2000 },
  { text: 'Three four.', start_ms: 5000, end_ms: 7000 }
];
const voiceOf = (id: string) => ({
  channelId: 1,
  messageId: id,
  audio: { content_type: 'audio', body: `message_attachment:${id}:0` },
  hiro: true
});

let words: ReturnType<typeof createFaceWords>;
const el = () => FakeAudio.made.at(-1)!;
const lit = () => words.subtitle && `${words.subtitle.words.map((w) => w.text).join(' ')} [${words.word}]`;

beforeEach(async () => {
  FakeAudio.made = [];
  FakeAudio.refuse = false;
  fetched.blob = () => Promise.resolve(new Blob());
  vi.stubGlobal('Audio', FakeAudio);
  vi.stubGlobal('requestAnimationFrame', () => 0);
  vi.stubGlobal('cancelAnimationFrame', () => undefined);
  vi.stubGlobal('URL', { createObjectURL: () => 'blob:1', revokeObjectURL: vi.fn() });
  chatAudioPlaybackRate.set(1);
  words = createFaceWords(() => 80, () => {});
});
afterEach(() => {
  voicePlayer.stop();
  words.stop();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('words with a voice', () => {
  beforeEach(async () => {
    await voicePlayer.play(voiceOf('a'));
    await words.withVoice('One two. Three four.', pieces);
  });

  it('light at the place in the sound, and wait while it is paused', () => {
    el().to(0.1);
    expect(lit()).toBe('One two. [0]');
    el().to(5.1);
    expect(lit()).toBe('Three four. [0]');
    voicePlayer.pause();
    expect(lit()).toBe('Three four. [0]');
    voicePlayer.resume();
    expect(lit()).toBe('Three four. [0]');
    expect(FakeAudio.made).toHaveLength(1);
  });

  it('follow a jump, either way, playing or paused', () => {
    voicePlayer.seek(6.9);
    expect(lit()).toBe('Three four. [1]');
    voicePlayer.pause();
    voicePlayer.seek(0.1);
    expect(lit()).toBe('One two. [0]');
  });

  it('keep their place at another speed', () => {
    el().to(5);
    chatAudioPlaybackRate.set(2);
    expect(lit()).toBe('Three four. [0]');
    expect(el().playbackRate).toBe(2);
    expect(words.left).toBeCloseTo(2.5);
  });
});

describe('the one player', () => {
  it('plays one voice at a time: another one ends the first', async () => {
    await voicePlayer.play(voiceOf('a'));
    const first = el();
    await voicePlayer.play(voiceOf('b'));
    expect([first.paused, el().paused, voicePlayer.current?.messageId]).toEqual([true, false, 'b']);
  });

  it('is over at the end, and starts again from the beginning', async () => {
    await voicePlayer.play(voiceOf('a'));
    const before = voicePlayer.clip;
    el().finish();
    expect([voicePlayer.current, voicePlayer.ended, voicePlayer.at]).toEqual([null, true, 10]);
    voicePlayer.resume();
    expect([voicePlayer.playing, voicePlayer.at, voicePlayer.current === before]).toEqual([true, 0, false]);
  });

  it('goes back into a voice that is over', async () => {
    await voicePlayer.play(voiceOf('a'));
    el().finish();
    voicePlayer.seek(3);
    expect([voicePlayer.current?.messageId, voicePlayer.at, voicePlayer.playing]).toEqual(['a', 3, false]);
  });

  it('never starts one stopped, or replaced, while its sound was on its way', async () => {
    let land = (_: Blob) => {};
    fetched.blob = () => new Promise((done) => (land = done));
    const slow = voicePlayer.play(voiceOf('a'));
    expect(voicePlayer.loading).toBe('a');
    voicePlayer.stop();
    land(new Blob());
    expect(await slow).toBe(false);
    expect([voicePlayer.clip, voicePlayer.loading, FakeAudio.made.length]).toEqual([null, null, 0]);
  });

  it('says when a sound cannot be played, and holds nothing', async () => {
    FakeAudio.refuse = true;
    await expect(voicePlayer.play(voiceOf('a'))).rejects.toThrow('refused');
    expect([voicePlayer.clip, voicePlayer.loading]).toEqual([null, null]);
  });

  it("lets go of the page's own copy of a recording only when it is done with it", async () => {
    const own = voiceOf('a');
    await voicePlayer.play({ ...own, audio: { ...own.audio, metadata: { optimistic_audio_url: 'blob:own' } } });
    voicePlayer.release('blob:own');
    expect(URL.revokeObjectURL).not.toHaveBeenCalled();
    voicePlayer.stop();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:own');
  });
});

describe('words with no voice', () => {
  it('are read at a speaking pace, then over', async () => {
    vi.useFakeTimers();
    const begin = vi.fn();
    const over = vi.fn();
    await words.read('Hi there. Bye.', begin, over);
    expect(begin).toHaveBeenCalledOnce();
    vi.advanceTimersByTime(100);
    expect(lit()).toBe('Hi there. [0]');
    vi.advanceTimersByTime(1500);
    expect(lit()).toBe('Bye. [0]');
    vi.advanceTimersByTime(1500);
    expect([lit(), over.mock.calls.length]).toEqual([null, 1]);
  });

  it('do not start once stopped', async () => {
    const begin = vi.fn();
    const reading = words.read('Hi.', begin, () => {});
    words.stop();
    await reading;
    expect(begin).not.toHaveBeenCalled();
  });
});
