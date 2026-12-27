<script lang="ts">
  // The top bar's stop for a voice that plays with no control of its own in sight: Hiro's face is small, or the voice
  // is a person's. On every page, since the voice goes on when its message leaves the page.
  // Built from: shadcn's Button.
  import { onMount } from 'svelte';
  import { Square } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { voicePlayer } from '$lib/features/chat-channels/voice-player.svelte';
  import { faceDock } from './face-dock.svelte';

  /** Hiro's face is on the page, small or not. */
  let { faceShown }: { faceShown: boolean } = $props();

  const faceStops = $derived(faceShown && !!voicePlayer.current?.hiro && faceDock.spotKind !== 'small');

  // Nobody left to stop it once the bar goes (signed out)
  onMount(() => () => voicePlayer.stop());
</script>

{#if voicePlayer.playing && !faceStops}
  <Button variant="outline" size="icon-lg" title="Stop the voice" aria-label="Stop the voice" onclick={() => voicePlayer.stop()}>
    <Square fill="currentColor" />
  </Button>
{/if}
