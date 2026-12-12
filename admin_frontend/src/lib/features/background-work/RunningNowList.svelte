<script lang="ts">
  // What a core runs now (Ground B phase 12): Hiro's answers and the apps' asks, each with who asked, what it is, its
  // name and since when. A stop waits for these, or cuts them. Shown on Background work and in the Restart dialog.
  //
  // Built from: the UI kit's StatusDot and its time format.
  import StatusDot from '$kit/ui/status-dot.svelte';
  import { dateTime } from '$kit/format/time';
  import type { RunningData } from '$lib/api/jobs';

  interface Props {
    running: RunningData[];
    /** The words shown when nothing runs. */
    empty?: string;
  }

  let { running, empty = 'Nothing running now' }: Props = $props();

  const who = (r: RunningData) => (r.who === 'core' ? 'HiroLeague' : r.who);
</script>

{#if running.length === 0}
  <p class="text-sm text-muted-foreground">{empty}</p>
{:else}
  <ul class="grid gap-1.5">
    {#each running as r (r.id)}
      <li class="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm">
        <StatusDot tone="info" pulse label="Running" />
        <span class="font-medium">{who(r)}</span>
        <span class="text-muted-foreground">{r.what}</span>
        {#if r.name}<span class="truncate">“{r.name}”</span>{/if}
        <span class="text-xs text-muted-foreground">since {dateTime(r.since)}</span>
      </li>
    {/each}
  </ul>
{/if}
