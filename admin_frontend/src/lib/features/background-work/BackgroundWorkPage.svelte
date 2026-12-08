<script lang="ts">
  // The Background work page (Hiro Row 1 - Ground B, phase 10): the work Hiro does on its own, as jobs in the job
  // table. At the top, the journey every job follows, with how many jobs are at each stage (a click shows them; the
  // pointer on a job lights its path). Then the jobs, filtered by the feature that added them or by words; a job
  // opens in the side panel.
  //
  // mockup: the jobs are made up until the core's job table answers.
  //
  // Built from: the UI kit's PageHeader, MockupBadge, FilterBar, SearchInput, SectionLabel and DetailSheet;
  // shadcn-svelte's Toggle Group; this folder's pieces.
  import * as ToggleGroup from '$kit/components/ui/toggle-group/index.js';
  import PageHeader from '$kit/ui/page-header.svelte';
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
  import FilterBar from '$kit/ui/filter-bar.svelte';
  import SearchInput from '$kit/ui/search-input.svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import DetailSheet from '$kit/ui/detail-sheet.svelte';
  import { ADMIN_PAGE_MAX_W } from '$lib/styling/admin-tokens';
  import { BackgroundWorkPage } from './background-work-page.svelte';
  import { FEATURE_NAME, STAGE_NAME, STATE_NAME } from './jobs-model';
  import JobFlow from './JobFlow.svelte';
  import JobsTable from './JobsTable.svelte';
  import JobDetail from './JobDetail.svelte';

  const c = new BackgroundWorkPage();

  const ALL = 'all';
  const ITEM = 'h-7 px-2.5 text-xs data-[state=on]:border-primary data-[state=on]:bg-primary/15 data-[state=on]:text-foreground';
  /** A click on All (or unpicking the last one) clears the group; any other drops All. */
  const picked = (on: string[], next: string[]) => (on.length > 0 && next.includes(ALL) ? [] : next.filter((v) => v !== ALL));
</script>

<svelte:head>
  <title>Background work - Hiro Admin</title>
</svelte:head>

<section class={ADMIN_PAGE_MAX_W}>
  <PageHeader title="Background work">
    {#snippet adornment()}<MockupBadge />{/snippet}
    <FilterBar class="items-center gap-x-5 gap-y-2">
      <div class="flex items-center gap-2">
        <span class="text-xs font-semibold text-muted-foreground">Feature</span>
        <ToggleGroup.Root
          type="multiple"
          variant="outline"
          size="sm"
          spacing={1}
          aria-label="Feature"
          class="flex-wrap"
          bind:value={() => (c.filters.features.length ? c.filters.features : [ALL]), (next: string[]) => c.setFeatures(picked(c.filters.features, next))}
        >
          <ToggleGroup.Item value={ALL} class={ITEM}>All</ToggleGroup.Item>
          {#each Object.entries(FEATURE_NAME) as [id, name] (id)}
            <ToggleGroup.Item value={id} class={ITEM}>{name}</ToggleGroup.Item>
          {/each}
        </ToggleGroup.Root>
      </div>
      <SearchInput bind:value={c.filters.query} placeholder="Search jobs" class="w-44" />
      {#if c.filters.stage}
        <span class="text-xs text-muted-foreground">Went through <span class="font-medium text-foreground">{STAGE_NAME[c.filters.stage]}</span></span>
      {/if}
    </FilterBar>
  </PageHeader>

  <div class="grid gap-2">
    <SectionLabel level={2}>A job's journey</SectionLabel>
    <JobFlow counts={c.counts} picked={c.filters.stage} onpick={c.pickStage} lit={c.lit} />
  </div>

  <div class="grid gap-2">
    <SectionLabel level={2}>Jobs</SectionLabel>
    {#if c.jobs.length === 0}
      <p class="rounded-lg border border-dashed px-4 py-8 text-center text-sm text-muted-foreground">No jobs match</p>
    {:else}
      <JobsTable jobs={c.jobs} now={c.now} onopen={c.show} onhover={c.hover} />
    {/if}
  </div>
</section>

<DetailSheet
  bind:open={() => c.open !== null, (v) => { if (!v) c.openId = null; }}
  class="data-[side=right]:sm:max-w-2xl"
  title={c.open?.what ?? ''}
  description={c.open ? `${FEATURE_NAME[c.open.feature]} · ${STATE_NAME[c.open.state]}` : ''}
>
  {#if c.open}<JobDetail job={c.open} now={c.now} />{/if}
</DetailSheet>
