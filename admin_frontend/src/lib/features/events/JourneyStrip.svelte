<script lang="ts">
  // The strip at the top of a side panel on the Events page: the panel's blocks in order, as the page's own flow
  // draws Hiro's parts. A click jumps to a block, and opens it when it is collapsed. It stays in view while the panel
  // scrolls.
  //
  // Built from: Lucide's arrow. New: the strip (closest: this page's PartsFlow, which filters the page instead).
  import { ArrowRight } from '@lucide/svelte';
  import { cn } from '$lib/utils';
  import { blockId } from './panel-steps.svelte';

  interface Props {
    steps: { id: string; label: string; reached?: boolean }[];
    /** Before the jump: open the block when it is collapsed. */
    onjump: (id: string) => void;
  }
  let { steps, onjump }: Props = $props();

  function jump(id: string) {
    onjump(id);
    document.getElementById(blockId(id))?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
</script>

<nav class="sticky top-0 z-10 -mx-4 flex flex-wrap items-center gap-1.5 border-b bg-popover px-4 py-2" aria-label="The blocks of this panel">
  {#each steps as s, i (s.id)}
    {#if i > 0}<ArrowRight class="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />{/if}
    <button
      type="button"
      class={cn(
        'rounded-md border bg-card px-2 py-1 text-xs font-medium transition-colors hover:border-primary/60 hover:bg-primary/10',
        s.reached === false && 'border-dashed text-muted-foreground'
      )}
      disabled={s.reached === false}
      onclick={() => jump(s.id)}>{s.label}</button
    >
  {/each}
</nav>
