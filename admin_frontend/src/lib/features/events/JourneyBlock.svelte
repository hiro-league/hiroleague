<script lang="ts">
  // One block of a side panel on the Events page (a part an event went through, a block of a wake, a part of a run):
  // its number, its name and what is said beside it, then what it holds. A click anywhere on its head collapses it. A
  // block never reached is dashed and holds nothing.
  //
  // Built from: Lucide's chevron. New: the block (closest: the kit's Section, which has no number and no "not
  // reached").
  import type { Snippet } from 'svelte';
  import { ChevronDown } from '@lucide/svelte';
  import { cn } from '$lib/utils';
  import { blockId, bodyId } from './panel-steps.svelte';

  interface Props {
    /** Its own id in the panel: what the strip jumps to. */
    id: string;
    n?: number;
    title: string;
    reached?: boolean;
    closed: boolean;
    ontoggle: () => void;
    /** Beside the name: a time, how long it took. */
    meta?: Snippet;
    children: Snippet;
  }
  let { id, n, title, reached = true, closed, ontoggle, meta, children }: Props = $props();
</script>

{#snippet head()}
  {#if n !== undefined}
    <span
      class={cn(
        'grid size-5 shrink-0 place-items-center rounded-full text-[11px] font-semibold tabular-nums',
        reached ? 'bg-primary text-primary-foreground' : 'border border-dashed'
      )}>{n}</span
    >
  {/if}
  <span class="font-medium">{title}</span>
  {#if meta}{@render meta()}{/if}
{/snippet}

<li id={blockId(id)} class={cn('grid scroll-mt-52 gap-2 rounded-md border px-3 py-2.5', !reached && 'border-dashed text-muted-foreground')}>
  {#if reached}
    <button
      type="button"
      class="-mx-1.5 -my-1 flex flex-wrap items-center gap-x-3 gap-y-1 rounded px-1.5 py-1 text-left text-sm transition-colors hover:bg-foreground/[0.03]"
      aria-expanded={!closed}
      aria-controls={bodyId(id)}
      onclick={ontoggle}
    >
      {@render head()}
      <ChevronDown class={cn('ml-auto size-4 text-muted-foreground transition-transform', closed && '-rotate-90')} aria-hidden="true" />
    </button>
    <div id={bodyId(id)} class="grid gap-2" hidden={closed}>{@render children()}</div>
  {:else}
    <div class="flex items-center gap-3 text-sm">
      {@render head()}
      <span class="text-xs">Not reached</span>
    </div>
  {/if}
</li>
