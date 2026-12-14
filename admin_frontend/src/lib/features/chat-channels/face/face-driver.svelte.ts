// Drives Hiro's face from the chat page's own state (Hiro Row 1 - Body). What Hiro is doing comes from the composer,
// the send, the reply's arrival and the voice player (phase 2); a new message of Hiro's hands the face the feeling it
// carries, or neutral when it carries none (phase 3).
import { fromStore } from 'svelte/store';
import { untrack } from 'svelte';
import { historyMessageText } from '$lib/api/chat-channels';
import { chatAudioPlaying } from '$lib/features/chat-channels/chat-audio-coordinator';
import type { ChatChannelsPageController } from '$lib/features/chat-channels/state/chat-channels-controller.svelte';
import { faceDoing, feelingOf, readingMs, type FaceFeeling } from './face-doing';

export function createFaceDriver(ctrl: ChatChannelsPageController, onFeeling: (f: FaceFeeling) => void) {
  const voice = fromStore(chatAudioPlaying);
  let reading = $state(false);
  let readingTimer: ReturnType<typeof setTimeout> | undefined;
  let channel: string | null = null;
  let primed = false;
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
      }
      if (loading) return;
      if (!primed) {
        primed = true;
        lastReplyId = newest?.id ?? null;
        return;
      }
      if (!newest || newest.id === lastReplyId) return;
      lastReplyId = newest.id;
      onFeeling(feelingOf(newest.metadata));
      reading = true;
      clearTimeout(readingTimer);
      readingTimer = setTimeout(() => (reading = false), readingMs(historyMessageText(newest)));
    });
  });

  $effect(() => () => clearTimeout(readingTimer));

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
    }
  };
}
