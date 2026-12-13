<script lang="ts">
  // Hiro's parts in the order an event goes through them (the design's diagram, drawn flat): the scheduler and
  // the reminder system send, the event hub receives, the permission gate passes, holds or drops, then a conversation
  // turn or delivery. Under each, what it did that day. A click on a part shows the events it worked on; a second click
  // shows all again. The scheduler is a link to Background work, where its jobs are.
  //
  // Built from: Lucide's arrows. New: the flow (closest: the design's Diagram 1, and the Logs page's Graph runs, which
  // draw a turn's steps, not the parts around it).
  import { ArrowRight } from '@lucide/svelte';
  import { resolve } from '$app/paths';
  import { cn } from '$lib/utils';
  import { PART_NAME, type PartKey } from './events-model';

  interface Props {
    counts: Record<PartKey, string>;
    picked: PartKey | null;
    onpick: (part: PartKey) => void;
  }
  let { counts, picked, onpick }: Props = $props();
</script>

{#snippet part(key: PartKey)}
  {#if key === 'scheduler'}
    <a
      href={resolve('/background-work')}
      class="grid min-w-0 gap-0.5 rounded-lg border bg-card px-3 py-2 text-left transition-colors hover:bg-accent/40"
    >
      <span class="text-sm font-medium">{PART_NAME[key]}</span>
      <span class="text-xs text-primary">{counts[key]}</span>
    </a>
  {:else}
  <button
    type="button"
    class={cn(
      'grid min-w-0 gap-0.5 rounded-lg border bg-card px-3 py-2 text-left transition-colors hover:bg-accent/40',
      picked === key && 'border-primary bg-primary/10 ring-1 ring-primary/40'
    )}
    aria-pressed={picked === key}
    onclick={() => onpick(key)}
  >
    <span class="text-sm font-medium">{PART_NAME[key]}</span>
    <span class="text-xs text-muted-foreground tabular-nums">{counts[key]}</span>
  </button>
  {/if}
{/snippet}

{#snippet arrow()}
  <ArrowRight class="size-4 shrink-0 self-center text-muted-foreground" aria-hidden="true" />
{/snippet}

<div class="flex flex-wrap items-stretch gap-2" role="group" aria-label="Hiro's parts, in the order an event goes through them">
  <div class="grid gap-2">
    {@render part('scheduler')}
    {@render part('reminders')}
  </div>
  {@render arrow()}
  <div class="grid content-center">{@render part('hub')}</div>
  {@render arrow()}
  <div class="grid content-center">{@render part('gate')}</div>
  {@render arrow()}
  <div class="grid gap-2">
    {@render part('turn')}
    {@render part('delivery')}
  </div>
</div>
