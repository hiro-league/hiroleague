<script lang="ts">
  // mockup (Hiro Row 1 - Body, phase 2): a place Hiro's face docks into (the chat window's top, the chat page's card).
  // It is always there while its chat is, so the face knows it can dock; it takes room only while the face is in it.
  import { cn } from '$lib/utils';
  import { faceDock, type FaceSpot } from './face-dock.svelte';

  type Props = {
    kind: FaceSpot;
    /** Its size while the face is in it. */
    class?: string;
  };

  let { kind, class: cls = '' }: Props = $props();
  let el = $state<HTMLDivElement | null>(null);
  const holds = $derived(!!el && faceDock.spot === el);
</script>

<div bind:this={el} {@attach faceDock.spotOf(kind)} class={cn('shrink-0', holds ? cls : 'hidden')} aria-hidden="true"></div>
