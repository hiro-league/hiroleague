<script lang="ts">
  // The emojis given to a message, on its bubble's lower edge: mostly under it, so they never cover its words.
  import type { MessageEmojis } from '$lib/api/chat-channels';
  import { cn } from '$lib/utils';

  type Props = { emojis: MessageEmojis; person: string; class?: string };
  let { emojis, person, class: cls = '' }: Props = $props();

  const given = $derived(
    [
      { by: person, emoji: emojis.person },
      { by: 'Hiro', emoji: emojis.hiro }
    ].filter((g) => g.emoji)
  );
</script>

{#if given.length}
  <div
    class={cn(
      'absolute -bottom-5 flex items-center gap-1 rounded-full border bg-popover px-1.5 text-popover-foreground shadow-sm',
      cls
    )}
  >
    {#each given as g (g.by)}
      <span role="img" class="text-sm leading-6" aria-label="{g.by}: {g.emoji}" title="{g.by}: {g.emoji}">{g.emoji}</span>
    {/each}
  </div>
{/if}
