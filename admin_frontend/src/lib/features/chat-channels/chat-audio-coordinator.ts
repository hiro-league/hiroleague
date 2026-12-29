import { writable } from 'svelte/store';

/** Global message-audio speed on the chat channels Messages tab. */
export const CHAT_AUDIO_SPEEDS = [0.75, 1, 1.25, 1.5, 2] as const;

export const chatAudioPlaybackRate = writable<number>(1);

/** The one voice player that is open, wide with its slider, by its own id: a message can be on screen twice, on the
 * page and in the floating window. */
export const openVoicePlayer = writable<string | null>(null);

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
