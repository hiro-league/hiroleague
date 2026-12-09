<script lang="ts">
  // A job's journey, drawn flat (the design's "A job's life"): added, waiting, running, then done, tried again (back
  // to waiting), failed or skipped. Under each stage on the page, how many jobs are there; a click on a stage shows
  // those jobs, a second click all again. A job's own path is lit: the job the pointer is on in the list, or the one
  // open in the side panel (where the flow is drawn small, with no counts).
  //
  // Built from: Lucide's arrows. New: the flow (closest: the Events page's parts flow, which draws Hiro's parts in
  // the order an event goes through them, not the stages of one piece of work).
  import { ArrowRight, CornerDownLeft } from '@lucide/svelte';
  import { cn } from '$lib/utils';
  import { STAGE_NAME, type Stage } from './jobs-model';

  interface Props {
    /** How many jobs are at each stage; none in the side panel. */
    counts?: Record<Stage, number>;
    picked?: Stage | null;
    onpick?: (stage: Stage) => void;
    /** A job's path: its stages lit, the others dimmed. */
    lit?: Set<Stage> | null;
    small?: boolean;
  }
  let { counts, picked = null, onpick, lit = null, small = false }: Props = $props();

  const TONE: Partial<Record<Stage, string>> = {
    done: 'text-success',
    again: 'text-warning',
    failed: 'text-destructive',
    skipped: 'text-muted-foreground'
  };
</script>

{#snippet stage(key: Stage)}
  {@const on = lit === null || lit.has(key)}
  <button
    type="button"
    disabled={!onpick}
    class={cn(
      'grid min-w-0 gap-0.5 rounded-lg border bg-card text-left transition-all',
      small ? 'px-2 py-1' : 'px-3 py-2',
      onpick && 'hover:bg-accent/40',
      picked === key && 'border-primary bg-primary/10 ring-1 ring-primary/40',
      lit !== null && on && 'border-primary/70 ring-1 ring-primary/50',
      !on && 'opacity-35'
    )}
    aria-pressed={onpick ? picked === key : undefined}
    onclick={() => onpick?.(key)}
  >
    <span class={cn('font-medium', small ? 'text-xs' : 'text-sm', TONE[key])}>{STAGE_NAME[key]}</span>
    {#if counts}<span class="text-xs text-muted-foreground tabular-nums">{counts[key]}</span>{/if}
  </button>
{/snippet}

{#snippet arrow()}
  <ArrowRight class="size-4 shrink-0 self-center text-muted-foreground" aria-hidden="true" />
{/snippet}

<div class="flex flex-wrap items-stretch gap-2" role="group" aria-label="A job's journey, stage by stage">
  <div class="grid content-center">{@render stage('added')}</div>
  {@render arrow()}
  <div class="grid content-center">{@render stage('waiting')}</div>
  {@render arrow()}
  <div class="grid content-center">{@render stage('running')}</div>
  {@render arrow()}
  <div class="grid gap-1.5">
    {@render stage('done')}
    <div class="flex items-center gap-1.5">
      {@render stage('again')}
      <span class="flex items-center gap-1 text-[11px] text-muted-foreground">
        <CornerDownLeft class="size-3" aria-hidden="true" />back to Waiting
      </span>
    </div>
    {@render stage('failed')}
    {@render stage('skipped')}
  </div>
</div>
