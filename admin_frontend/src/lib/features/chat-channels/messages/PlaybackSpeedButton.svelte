<script lang="ts">
  // The speed of every voice message: a click moves to the next one. In an open player and in the options panel.
  // Built from: shadcn's Button.
  import { Button } from '$kit/components/ui/button/index.js';
  import {
    chatAudioPlaybackRate,
    cycleChatAudioSpeed,
    formatChatAudioSpeedLabel
  } from '$lib/features/chat-channels/chat-audio-coordinator';
  import { cn } from '$lib/utils';

  let { class: cls = '' }: { class?: string } = $props();
</script>

<Button
  variant="outline"
  size="sm"
  class={cn('min-w-12 px-1.5 text-xs tabular-nums', cls)}
  aria-label="Playback speed"
  title="Playback speed, for every voice message"
  onclick={cycleChatAudioSpeed}
>
  {formatChatAudioSpeedLabel($chatAudioPlaybackRate)}
</Button>
