<script lang="ts">
  // The upgrade's own steps (the core's, in order): each done, the one running, those to come; then where it ended,
  // in the core's words. Before it runs, what will happen.
  import StatusDot from '$kit/ui/status-dot.svelte';
  import type { UpgradeState } from '$lib/api/extensions';

  interface Props {
    state: UpgradeState | null;
    /** The step reached (-1: none). */
    reached: number;
    error: string;
    label: string;
    from: string;
    to: string;
    file: string;
  }
  let { state, reached, error, label, from, to, file }: Props = $props();

  const running = $derived(!!state?.running);
  const tone = $derived(state?.outcome === 'upgraded' ? 'text-success' : state?.outcome === 'stayed' ? 'text-warning' : 'text-destructive');
</script>

{#if !state}
  <p class="font-sans text-sm text-muted-foreground">
    {label} {from} → {to}, from {file}. Its data is copied and the new migrations tried on a copy first; when the new
    version doesn't answer, it goes back by itself.
  </p>
{:else}
  <div class="grid gap-3">
    <ol class="grid gap-2 font-sans text-sm">
      {#each state.steps as step, i (step)}
        {@const done = i < reached}
        <li class="flex items-center gap-2">
          <StatusDot tone={done ? 'ok' : running && i === reached ? 'info' : 'neutral'} pulse={running && i === reached} />
          <span class={done || (running && i === reached) ? '' : 'text-muted-foreground'}>{step.charAt(0).toUpperCase() + step.slice(1)}</span>
        </li>
      {/each}
    </ol>
    {#if !running}<p class="font-sans text-sm {tone}">{state.words}</p>{/if}
  </div>
{/if}
{#if error}<p class="font-sans text-sm text-destructive">{error}</p>{/if}
