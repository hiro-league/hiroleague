<script lang="ts">
  // The list's filters, in the page header's row under the title: quick filters on time (Today, This week,
  // This month, No date) and on importance, a search in the titles and prompts, and the sorting. Each group of quick
  // filters has All: picked while none of the others is, and a click on it clears the group. The others can be picked
  // together, and show what any of them holds.
  //
  // Built from: the UI kit's FilterBar, SearchInput and Segmented; shadcn-svelte's Toggle Group and Button.
  import { FilterX } from '@lucide/svelte';
  import * as ToggleGroup from '$kit/components/ui/toggle-group/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import FilterBar from '$kit/ui/filter-bar.svelte';
  import SearchInput from '$kit/ui/search-input.svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import { SORT_LABEL, WEIGHT_LABEL, WHEN_FILTER_LABEL, type SortBy, type Weight, type WhenFilter } from './reminders-model';
  import type { RemindersPage } from './reminders-page.svelte';

  let { c }: { c: RemindersPage } = $props();

  const ALL = 'all';
  const WHEN = Object.keys(WHEN_FILTER_LABEL) as WhenFilter[];
  const IMPORTANCE: Weight[] = ['strong', 'medium', 'weak'];
  const SORTS = (Object.keys(SORT_LABEL) as SortBy[]).map((value) => ({ value, label: SORT_LABEL[value] }));
  const ITEM = 'h-7 px-2.5 text-xs data-[state=on]:border-primary data-[state=on]:bg-primary/15 data-[state=on]:text-foreground';

  /** What the group's toggles leave: a click on All (or unpicking the last one) clears the group; any other drops All. */
  function picked(on: string[], next: string[]): string[] {
    if (on.length > 0 && next.includes(ALL)) return [];
    return next.filter((v) => v !== ALL);
  }
</script>

{#snippet toggles(label: string, ids: readonly string[], labels: Record<string, string>, on: string[], set: (v: string[]) => void)}
  <div class="flex items-center gap-2">
    <span class="text-xs font-semibold text-muted-foreground">{label}</span>
    <ToggleGroup.Root
      type="multiple"
      variant="outline"
      size="sm"
      spacing={1}
      class="max-md:flex-wrap"
      aria-label={label}
      bind:value={() => (on.length ? on : [ALL]), (next: string[]) => set(picked(on, next))}
    >
      <ToggleGroup.Item value={ALL} class={ITEM}>All</ToggleGroup.Item>
      {#each ids as id (id)}
        <ToggleGroup.Item value={id} class={ITEM}>{labels[id]}</ToggleGroup.Item>
      {/each}
    </ToggleGroup.Root>
  </div>
{/snippet}

<FilterBar class="items-center gap-x-5 gap-y-2">
  {@render toggles('When', WHEN, WHEN_FILTER_LABEL, c.filters.when, (v) => (c.filters.when = v as WhenFilter[]))}
  {@render toggles('Importance', IMPORTANCE, WEIGHT_LABEL, c.filters.importance, (v) => (c.filters.importance = v as Weight[]))}
  <SearchInput bind:value={c.filters.query} placeholder="Search reminders" class="w-44" />
  <div class="flex items-center gap-2">
    <span class="text-xs font-semibold text-muted-foreground">Sort</span>
    <Segmented label="Sort" options={SORTS} value={c.sortBy} onchange={(v: SortBy) => (c.sortBy = v)} />
  </div>
  {#if c.filtering}
    <Button size="sm" variant="ghost" onclick={c.clearFilters}><FilterX />Clear</Button>
  {/if}
</FilterBar>
