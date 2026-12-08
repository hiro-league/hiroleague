<script lang="ts" module>
  import type { PartKey } from './events-model';
  import type { FlowPart } from './initiation/one-flow-mock';
</script>

<script lang="ts">
  // Hiro's parts in the order an event goes through them (the design's diagram, drawn flat): the scheduler and
  // the reminder system send, the event hub receives, the permission gate passes, holds or drops, then a conversation
  // turn or delivery. Under each, what it did that day. A click on a part shows the events it worked on (the scheduler
  // opens its wake-ups); a second click shows all again. The initiation system adds three (mockup): the time trigger
  // and the initiation turn, which send an event as the reminder system does, and memory extraction, which reads the
  // conversation's turns; each opens its tab. A side panel draws the same flow smaller, with its row's path lit and
  // each lit box's jumps to the panel's blocks.
  //
  // Built from: Lucide's arrows. New: the flow (closest: the design's Diagram 1, and the Logs page's Graph runs, which
  // draw a turn's steps, not the parts around it).
  import { ArrowRight } from '@lucide/svelte';
  import { cn } from '$lib/utils';
  import { PART_NAME } from './events-model';
  // mockup: the initiation system's parts (Hiro Row 1 - Mind B, phase 1)
  import { FLOW_PART_NAME } from './initiation/one-flow-mock';

  /** A box of the flow: one of Hiro's parts, one of the initiation system's, or the people's own messages. */
  export type FlowBox = PartKey | FlowPart | 'messages';
  /** One row's path through the flow: for each box it went through, the blocks of its panel the box jumps to. */
  export type FlowPath = Partial<Record<FlowBox, { id: string; label: string }[]>>;

  interface Props {
    /** The page's flow: what each part did that day, the part picked, and the pick. */
    counts?: Record<PartKey, string>;
    picked?: PartKey | null;
    onpick?: (part: PartKey) => void;
    /** mockup: the people's own messages, the hub's other sender; its line, and whether the events show only them. */
    messages?: { line: string; picked: boolean; onpick: () => void };
    /** mockup: the initiation system's three parts, each with its line and whether its tab shows; none while the
     *  feature is switched off. */
    initiation?: { counts: Record<FlowPart, string>; picked: (part: FlowPart) => boolean; onpick: (part: FlowPart) => void };
    /** A side panel's flow instead: the same boxes, smaller, with one row's path lit and each lit box's jumps to the
     *  panel's blocks. The boxes off the path are dimmed. */
    path?: FlowPath;
    onjump?: (id: string) => void;
    /** With `path`: whether the people's messages and the initiation system's parts are drawn. */
    extras?: boolean;
  }
  let { counts, picked = null, onpick, messages, initiation, path, onjump, extras = false }: Props = $props();

  const NAME: Record<FlowBox, string> = { ...PART_NAME, ...FLOW_PART_NAME, messages: 'Your messages' };
  const showMessages = $derived(path ? extras : !!messages);
  const showInitiation = $derived(path ? extras : !!initiation);
</script>

{#snippet box(key: FlowBox, line: string, on: boolean, onclick: () => void)}
  {#if path}
    {@const jumps = path[key]}
    <div
      class={cn(
        'grid min-w-0 content-start gap-0.5 rounded-md border bg-card px-2 py-1',
        jumps ? 'border-primary bg-primary/10 ring-1 ring-primary/40' : 'opacity-45'
      )}
    >
      <span class="text-xs font-medium">{NAME[key]}</span>
      {#if jumps}
        <span class="flex flex-wrap gap-x-2">
          {#each jumps as j (j.id)}
            <button type="button" class="text-[11px] text-primary underline-offset-2 hover:underline" onclick={() => onjump?.(j.id)}>{j.label}</button>
          {/each}
        </span>
      {/if}
    </div>
  {:else}
    <button
      type="button"
      class={cn(
        'grid min-w-0 gap-0.5 rounded-lg border bg-card px-3 py-2 text-left transition-colors hover:bg-accent/40',
        on && 'border-primary bg-primary/10 ring-1 ring-primary/40'
      )}
      aria-pressed={on}
      {onclick}
    >
      <span class="text-sm font-medium">{NAME[key]}</span>
      <span class="text-xs text-muted-foreground tabular-nums">{line}</span>
    </button>
  {/if}
{/snippet}

{#snippet part(key: PartKey)}
  {@render box(key, counts?.[key] ?? '', picked === key, () => onpick?.(key))}
{/snippet}

{#snippet flowPart(key: FlowPart)}
  {@render box(key, initiation?.counts[key] ?? '', initiation?.picked(key) ?? false, () => initiation?.onpick(key))}
{/snippet}

{#snippet arrow()}
  <ArrowRight class={cn('shrink-0 self-center text-muted-foreground', path ? 'size-3' : 'size-4')} aria-hidden="true" />
{/snippet}

<div class={cn('flex flex-wrap items-stretch', path ? 'gap-1.5' : 'gap-2')} role="group" aria-label="Hiro's parts, in the order an event goes through them">
  <div class={cn('grid', path ? 'gap-1.5' : 'gap-2')}>
    {#if showMessages}{@render box('messages', messages?.line ?? '', messages?.picked ?? false, () => messages?.onpick())}{/if}
    {@render part('scheduler')}
    {@render part('reminders')}
    {#if showInitiation}
      <div class={cn('flex items-stretch', path ? 'gap-1.5' : 'gap-2')}>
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
  <div class={cn('grid', path ? 'gap-1.5' : 'gap-2')}>
    {#if showInitiation}
      <div class={cn('flex items-stretch', path ? 'gap-1.5' : 'gap-2')}>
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
