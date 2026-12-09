<script lang="ts" generics="T extends { at: number }">
  // A list of the Conversation journeys page in groups of one day, the newest day first, each under its day's name;
  // one day shown is the list alone. The list itself is the caller's, drawn once per day.
  //
  // Built from: the UI kit's SectionLabel.
  import type { Snippet } from 'svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import { day } from '$kit/format/time';
  import { byDay } from './events-model';

  interface Props {
    items: T[];
    /** More than one day shown: group by day. */
    many: boolean;
    now: number;
    children: Snippet<[T[]]>;
  }
  let { items, many, now, children }: Props = $props();

  const groups = $derived(many ? byDay(items) : []);
</script>

{#if groups.length}
  <div class="grid gap-5">
    {#each groups as g (g.key)}
      <section class="grid gap-2">
        <SectionLabel level={3}>{day(g.start, now)}</SectionLabel>
        {@render children(g.items)}
      </section>
    {/each}
  </div>
{:else}
  {@render children(items)}
{/if}
