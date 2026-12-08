<script lang="ts">
  // Hiro's parts in the order an event goes through them (the design's diagram, drawn flat): the scheduler and
  // the reminder system send, the event hub receives, the permission gate passes, holds or drops, then a conversation
  // turn or delivery. Under each, what it did that day. A click on a part shows the events it worked on (the scheduler
  // opens its wake-ups); a second click shows all again. The initiation system adds three (mockup): the time trigger
  // and the initiation turn, which send an event as the reminder system does, and memory extraction, which reads the
  // conversation's turns; each opens its tab.
  //
  // Built from: Lucide's arrows. New: the flow (closest: the design's Diagram 1, and the Logs page's Graph runs, which
  // draw a turn's steps, not the parts around it).
  import { ArrowRight } from '@lucide/svelte';
  import { cn } from '$lib/utils';
  import { PART_NAME, type PartKey } from './events-model';
  // mockup: the initiation system's parts (Hiro Row 1 - Mind B, phase 1)
  import { FLOW_PART_NAME, type FlowPart } from './initiation/one-flow-mock';

  interface Props {
    counts: Record<PartKey, string>;
    picked: PartKey | null;
    onpick: (part: PartKey) => void;
    /** mockup: the initiation system's three parts, each with its line and whether its tab shows; none while the
     *  feature is switched off. */
    /** mockup: the people's own messages, the hub's other sender; its line, and whether the events show only them. */
    messages?: { line: string; picked: boolean; onpick: () => void };
    initiation?: { counts: Record<FlowPart, string>; picked: (part: FlowPart) => boolean; onpick: (part: FlowPart) => void };
  }
  let { counts, picked, onpick, messages, initiation }: Props = $props();
</script>

{#snippet box(name: string, line: string, on: boolean, onclick: () => void)}
  <button
    type="button"
    class={cn(
      'grid min-w-0 gap-0.5 rounded-lg border bg-card px-3 py-2 text-left transition-colors hover:bg-accent/40',
      on && 'border-primary bg-primary/10 ring-1 ring-primary/40'
    )}
    aria-pressed={on}
    {onclick}
  >
    <span class="text-sm font-medium">{name}</span>
    <span class="text-xs text-muted-foreground tabular-nums">{line}</span>
  </button>
{/snippet}

{#snippet part(key: PartKey)}
  {@render box(PART_NAME[key], counts[key], picked === key, () => onpick(key))}
{/snippet}

{#snippet flowPart(key: FlowPart)}
  {#if initiation}
    {@const i = initiation}
    {@render box(FLOW_PART_NAME[key], i.counts[key], i.picked(key), () => i.onpick(key))}
  {/if}
{/snippet}

{#snippet arrow()}
  <ArrowRight class="size-4 shrink-0 self-center text-muted-foreground" aria-hidden="true" />
{/snippet}

<div class="flex flex-wrap items-stretch gap-2" role="group" aria-label="Hiro's parts, in the order an event goes through them">
  <div class="grid gap-2">
    {#if messages}{@render box('Your messages', messages.line, messages.picked, messages.onpick)}{/if}
    {@render part('scheduler')}
    {@render part('reminders')}
    {#if initiation}
      <div class="flex items-stretch gap-2">
        {@render flowPart('trigger')}
        {@render arrow()}
        {@render flowPart('initiation')}
      </div>
    {/if}
  </div>
  {@render arrow()}
  <div class="grid content-center">{@render part('hub')}</div>
  {@render arrow()}
  <div class="grid content-center">{@render part('gate')}</div>
  {@render arrow()}
  <div class="grid gap-2">
    {#if initiation}
      <div class="flex items-stretch gap-2">
        {@render part('turn')}
        {@render arrow()}
        {@render flowPart('extraction')}
      </div>
    {:else}
      {@render part('turn')}
    {/if}
    {@render part('delivery')}
  </div>
</div>
