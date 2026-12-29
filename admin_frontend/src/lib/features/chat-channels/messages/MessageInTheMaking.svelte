<script lang="ts">
  // Beside a message, a turning mark while its other half is being made: its voice (Hiro's), or its words (a voice
  // message of a person's, being written down).
  // Built from: shadcn's Spinner, in the shape of the voice message's play button.
  import { Captions, Volume2 } from '@lucide/svelte';
  import { Spinner } from '$kit/components/ui/spinner/index.js';

  type Props = { making: 'voice' | 'words' };
  let { making }: Props = $props();
  const label = $derived(making === 'voice' ? 'Making the voice message' : 'Transcribing the voice message');
</script>

<span
  class="flex h-7 shrink-0 items-center gap-1.5 self-center rounded-full border px-2 text-muted-foreground"
  role="status"
  aria-label={label}
  title={label}
>
  <Spinner role="presentation" aria-label={undefined} class="size-3.5" />
  {#if making === 'voice'}<Volume2 size={14} />{:else}<Captions size={14} />{/if}
</span>
