// The admin's one voice player: the bubble's small player, Hiro's window and the top bar's stop all show and control
// the same sound, so two never play at once and none of them can show it wrongly. The place in the sound is the sound's
// own (`at`); nothing beside it keeps time.
import { fetchChatMessageAttachmentBlob, parseMessageAttachmentSlot, type ChatMessageContentItem } from '$lib/api/chat-channels';
import { chatAudioPlaybackRate } from './chat-audio-coordinator';

/** The voice asked for: the message it is the voice of, and its sound. */
export type VoiceAsked = {
  channelId: number;
  messageId: string;
  audio: ChatMessageContentItem;
  /** Hiro's own: its face says it. */
  hiro: boolean;
};

/** A voice in the player, a new object each time one starts from its beginning. */
export type VoiceClip = VoiceAsked & { el: HTMLAudioElement };

let asked = $state.raw<VoiceAsked | null>(null);
let clip = $state.raw<VoiceClip | null>(null);
let playing = $state(false);
let ended = $state(false);
let at = $state(0);
let length = $state(0);
let rate = $state(1);
let jumps = $state(0);

// The sound's file, let go with its clip unless the page still holds it (one just recorded here)
let held: { url: string; owned: boolean } | null = null;
let frame = 0;

chatAudioPlaybackRate.subscribe((r) => {
  rate = r;
  if (clip) clip.el.playbackRate = r;
});

/** The length the browser found, or the one kept with the message: a recording made in the browser doesn't know its own. */
function measure(el: HTMLAudioElement, audio: ChatMessageContentItem) {
  const known = Number.isFinite(el.duration) && el.duration > 0;
  length = known ? el.duration : (Number(audio.metadata?.duration_ms) || 0) / 1000;
}

function follow() {
  cancelAnimationFrame(frame);
  if (!clip || !playing) return;
  at = clip.el.currentTime;
  frame = requestAnimationFrame(follow);
}

function letGo() {
  cancelAnimationFrame(frame);
  clip?.el.pause();
  if (held?.owned) URL.revokeObjectURL(held.url);
  held = null;
  clip = null;
  playing = ended = false;
  at = length = 0;
}

function listen(el: HTMLAudioElement, voice: VoiceAsked) {
  const mine = () => clip?.el === el;
  el.ondurationchange = () => mine() && measure(el, voice.audio);
  // Not only our own buttons pause it: the keyboard's media keys do too
  el.onplay = () => {
    if (!mine()) return;
    playing = true;
    follow();
  };
  el.onpause = () => {
    if (!mine()) return;
    playing = false;
    at = el.currentTime;
  };
  el.onended = () => {
    if (!mine()) return;
    playing = false;
    ended = true;
    at = length;
  };
  // A page in the background gets no frames: the place still moves, a few times a second
  el.ontimeupdate = () => {
    if (mine() && !ended) at = el.currentTime;
  };
}

export const voicePlayer = {
  /** The voice in the player, playing, paused or over. */
  get clip() {
    return clip;
  },
  /** The voice being said: playing or paused, not over. */
  get current() {
    return ended ? null : clip;
  },
  /** The last voice asked for, its sound here or still on its way; a new object at each start. */
  get asked() {
    return asked;
  },
  /** The message whose sound is on its way. */
  get loading() {
    return asked && !clip ? asked.messageId : null;
  },
  get playing() {
    return playing;
  },
  /** It played to its end. */
  get ended() {
    return ended;
  },
  /** Seconds into the sound, at its normal speed. */
  get at() {
    return at;
  },
  get length() {
    return length;
  },
  get rate() {
    return rate;
  },
  /** Counts the jumps to another place in it. */
  get jumps() {
    return jumps;
  },

  /** Starts a message's voice from its beginning, in place of the one there. False when another one, or a stop, came
   *  before it began; throws when its sound can't be had or played. */
  async play(voice: VoiceAsked): Promise<boolean> {
    letGo();
    const mine = { ...voice };
    asked = mine;
    const own = voice.audio.metadata?.optimistic_audio_url;
    let sound: { url: string; owned: boolean } | null = null;
    try {
      if (typeof own === 'string' && own) sound = { url: own, owned: false };
      else {
        const slot = parseMessageAttachmentSlot(voice.audio.body) ?? 0;
        const blob = await fetchChatMessageAttachmentBlob(voice.channelId, voice.messageId, slot);
        if (asked !== mine) return false;
        sound = { url: URL.createObjectURL(blob), owned: true };
      }
      const el = new Audio(sound.url);
      el.defaultPlaybackRate = el.playbackRate = rate;
      await el.play();
      if (asked !== mine) {
        el.pause();
        if (sound.owned) URL.revokeObjectURL(sound.url);
        return false;
      }
      held = sound;
      clip = { ...mine, el };
      el.playbackRate = rate; // changed while the sound was on its way
      measure(el, voice.audio);
      listen(el, mine);
      playing = !el.paused;
      follow();
      return true;
    } catch (e) {
      if (sound?.owned) URL.revokeObjectURL(sound.url);
      if (asked !== mine) return false;
      asked = null;
      throw e;
    }
  },

  pause() {
    clip?.el.pause();
  },

  /** Goes on from where it was paused; one that is over starts again. */
  resume() {
    if (!clip) return;
    if (ended) {
      asked = clip = { ...clip };
      ended = false;
      at = 0;
    }
    clip.el.play().catch((e: unknown) => {
      // A pause right after the press is no problem
      if (!(e instanceof DOMException && e.name === 'AbortError')) console.warn("The voice didn't go on", e);
    });
  },

  /** Jumps to a place in it (seconds). */
  seek(seconds: number) {
    if (!clip) return;
    clip.el.currentTime = seconds;
    at = seconds;
    ended = false;
    jumps++;
  },

  /** Ends it, wherever it is, or keeps one on its way from starting. */
  stop() {
    asked = null;
    letGo();
  },

  /** The page is done with its own copy of a recording: let go now, or when the player is done with it. */
  release(url: string) {
    if (held?.url === url) held.owned = true;
    else URL.revokeObjectURL(url);
  }
};
