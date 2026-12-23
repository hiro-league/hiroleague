<script lang="ts">
  // The card of a message's first link: the page's picture, its title and a line about it, under the words. The whole
  // card opens the page (Hiro Harness - What Hiro has in mind, phase 7).
  import type { LinkCard } from './link-card';

  let { card }: { card: LinkCard } = $props();
</script>

<a
  href={card.url}
  target="_blank"
  rel="noopener noreferrer"
  class="block w-[22rem] max-w-full overflow-hidden rounded-lg border bg-card text-card-foreground transition-colors hover:border-primary/50 focus-visible:outline-2 focus-visible:outline-ring"
>
  {#if card.picture}
    <img src={card.picture} alt="" class="aspect-[1.91] w-full bg-muted object-cover" />
  {/if}
  <!-- Each in the direction it is written in -->
  <div class="grid gap-0.5 px-3 py-2 font-sans">
    <p class="line-clamp-2 text-sm font-medium break-words" dir="auto">{card.title}</p>
    {#if card.line}
      <p class="line-clamp-2 text-xs break-words text-muted-foreground" dir="auto">{card.line}</p>
    {/if}
  </div>
</a>
