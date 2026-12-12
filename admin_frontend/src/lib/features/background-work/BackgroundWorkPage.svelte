<script lang="ts">
  // The Background work page (Hiro Row 1 - Ground B, phase 10): the work Hiro does on its own, as jobs in the core's
  // job table. At the top, the journey every job follows, with how many jobs stand at each stage (a click shows them;
  // the pointer on a job lights its path). Then what runs now (Hiro's answers, the apps' asks: phase 12). Then the jobs, filtered by the feature that added them or by words, read
  // again every few seconds; a job opens in the side panel.
  //
  // Built from: the UI kit's PageHeader, FilterBar, SearchInput, SectionLabel, ResourceView, EmptyState and
  // DetailSheet; shadcn-svelte's Toggle Group; this folder's pieces.
  import * as ToggleGroup from '$kit/components/ui/toggle-group/index.js';
  import PageHeader from '$kit/ui/page-header.svelte';
  import FilterBar from '$kit/ui/filter-bar.svelte';
  import SearchInput from '$kit/ui/search-input.svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import EmptyState from '$kit/ui/empty-state.svelte';
  import DetailSheet from '$kit/ui/detail-sheet.svelte';
  import { ADMIN_PAGE_MAX_W } from '$lib/styling/admin-tokens';
  import { BackgroundWorkPage } from './background-work-page.svelte';
  import { STAGE_NAME, STATE_NAME } from './jobs-model';
  import JobFlow from './JobFlow.svelte';
  import JobsTable from './JobsTable.svelte';
  import JobDetail from './JobDetail.svelte';
  import RunningNowList from './RunningNowList.svelte';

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
    <FilterBar class="items-center gap-x-5 gap-y-2">
      {#if c.features.length > 1}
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
            {#each c.features as name (name)}
              <ToggleGroup.Item value={name} class={ITEM}>{name}</ToggleGroup.Item>
            {/each}
          </ToggleGroup.Root>
        </div>
      {/if}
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

  {#if c.data.data}
    <div class="grid gap-2">
      <SectionLabel level={2}>Running now</SectionLabel>
      <RunningNowList running={c.running} />
    </div>
  {/if}

  <div class="grid gap-2">
    <SectionLabel level={2}>Jobs</SectionLabel>
    <ResourceView
      resource={c.data}
      empty={(d) => d.jobs.length === 0}
      emptyMessage="No background work in the last week"
      errorTitle="Could not read the jobs"
      loadingLabel="Reading the jobs…"
    >
      {#snippet children(_data)}
        {#if c.jobs.length === 0}
          <EmptyState message="No jobs match" />
        {:else}
          <JobsTable jobs={c.jobs} now={c.now} onopen={c.show} onhover={c.hover} />
        {/if}
      {/snippet}
    </ResourceView>
  </div>
</section>

<DetailSheet
  bind:open={() => c.open !== null, (v) => { if (!v) c.openId = null; }}
  class="data-[side=right]:sm:max-w-2xl"
  title={c.open?.what ?? ''}
  description={c.open ? `${c.open.feature} · ${STATE_NAME[c.open.state]}` : ''}
>
  {#if c.open}
    {#key c.open.id}
      <JobDetail
        job={c.open}
        now={c.now}
        result={c.acting.result(c.open.id)}
        busy={c.acting.busy(c.open.id)}
        onrunagain={c.runAgain}
        onclear={c.clear}
      />
    {/key}
  {/if}
</DetailSheet>
