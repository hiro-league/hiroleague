import { writable } from 'svelte/store';

/** Global message-audio speed on the chat channels Messages tab. */
export const CHAT_AUDIO_SPEEDS = [0.75, 1, 1.25, 1.5, 2] as const;

export const chatAudioPlaybackRate = writable<number>(1);

/** The one voice player that is open, wide with its slider, by its own id: a message can be on screen twice, on the
 * page and in the floating window. */
export const openVoicePlayer = writable<string | null>(null);

let activeAudio: HTMLAudioElement | null = null;

/** A message's voice is playing: Hiro's face speaks while it does (Hiro Row 1 - Body). */
export const chatAudioPlaying = writable<boolean>(false);

/** A clip playing, and the message it is the voice of (null when not known). */
export type ActiveChatClip = { el: HTMLAudioElement; messageId: string | null };

/** The clip playing now, or null: Hiro's face says its message (its words, its feeling) and moves its mouth with it. */
export const chatAudioActive = writable<ActiveChatClip | null>(null);

/** Pause any other chat clip; call from `play` on each `<audio>`, with the message it is the voice of. */
export function takeoverChatAudioPlayback(el: HTMLAudioElement, messageId: string | null = null) {
  if (activeAudio && activeAudio !== el) {
    try {
      activeAudio.pause();
    } catch {
      /* ignore */
    }
  }
  activeAudio = el;
  chatAudioPlaying.set(true);
  chatAudioActive.set({ el, messageId });
}

export function releaseChatAudioPlayback(el: HTMLAudioElement) {
  if (activeAudio === el) {
    activeAudio = null;
    chatAudioPlaying.set(false);
    chatAudioActive.set(null);
  }
}

/** Stops the clip playing, whichever it is. */
export function pauseChatAudio() {
  activeAudio?.pause();
}

export function cycleChatAudioSpeed() {
  chatAudioPlaybackRate.update((r) => {
    const idx = CHAT_AUDIO_SPEEDS.findIndex((s) => Math.abs(s - r) < 0.001);
    const i = idx >= 0 ? idx : 1;
    return CHAT_AUDIO_SPEEDS[(i + 1) % CHAT_AUDIO_SPEEDS.length];
  });
}

export function formatChatAudioSpeedLabel(rate: number): string {
  const exact = CHAT_AUDIO_SPEEDS.find((s) => Math.abs(s - rate) < 0.001);
  if (exact !== undefined) {
    return exact === 1 ? '1×' : `${exact}×`;
  }
  return `${rate}×`;
}
