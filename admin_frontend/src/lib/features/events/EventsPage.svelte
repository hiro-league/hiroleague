<script lang="ts">
  // mockup: the Events page (Hiro Row 1 - Mind A), for watching Hiro's parts work and debugging them, laid on the
  // design's blocks. At the top, the parts in the order an event goes through them, with what each did that day. Then
  // four tabs: the events (each opens its journey: the gate's every rule and each part's in and out), what the gate
  // holds now, the scheduler's wake-ups, and the reminder agent's look rounds. Mock data: nothing is read from the
  // server.
  //
  // Built from: the UI kit's PageHeader, PageTabs, MockupBadge, SectionLabel, FilterBar, SearchInput and DetailSheet;
  // shadcn-svelte's Toggle Group; this folder's pieces.
  import * as ToggleGroup from '$kit/components/ui/toggle-group/index.js';
  import PageHeader from '$kit/ui/page-header.svelte';
  import PageTabs from '$kit/ui/page-tabs.svelte';
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import FilterBar from '$kit/ui/filter-bar.svelte';
  import SearchInput from '$kit/ui/search-input.svelte';
  import DetailSheet from '$kit/ui/detail-sheet.svelte';
  import { day, shortDate, weekday } from '$kit/format/time';
  import { ADMIN_PAGE_MAX_W } from '$lib/styling/admin-tokens';
  import { EventsPage, type EventsTab } from './events-page.svelte';
  import { KIND_LABEL, PART_NAME, VERDICT_LABEL, type EventKind, type Verdict } from './events-model';
  import PartsFlow from './PartsFlow.svelte';
  import EventsTable from './EventsTable.svelte';
  import EventJourney from './EventJourney.svelte';
  import GateAndScheduler from './GateAndScheduler.svelte';
  import LookRounds from './LookRounds.svelte';

  const c = new EventsPage();

  const pageTabs = $derived([
    { id: 'events' as const, label: 'Events', count: c.data.events.length },
    { id: 'held' as const, label: 'Held at the gate', count: c.held.length, countTone: 'warn' as const },
    { id: 'wakeups' as const, label: 'Wake-ups', count: c.data.wakeups.length },
    { id: 'looks' as const, label: 'Reminder looks', count: c.data.rounds.length }
  ]);

  const ALL = 'all';
  const ITEM = 'h-7 px-2.5 text-xs data-[state=on]:border-primary data-[state=on]:bg-primary/15 data-[state=on]:text-foreground';
  /** A click on All (or unpicking the last one) clears the group; any other drops All. */
  const picked = (on: string[], next: string[]) => (on.length > 0 && next.includes(ALL) ? [] : next.filter((v) => v !== ALL));
  const dayLine = `${day(c.data.day, c.now)} · ${weekday(c.data.day)}, ${shortDate(c.data.day, false, c.now)}`;
</script>

<svelte:head>
  <title>Events - Hiro Admin</title>
</svelte:head>

{#snippet toggles(label: string, labels: Record<string, string>, on: string[], set: (v: string[]) => void)}
  <div class="flex items-center gap-2">
    <span class="text-xs font-semibold text-muted-foreground">{label}</span>
    <ToggleGroup.Root
      type="multiple"
      variant="outline"
      size="sm"
      spacing={1}
      aria-label={label}
      bind:value={() => (on.length ? on : [ALL]), (next: string[]) => set(picked(on, next))}
    >
      <ToggleGroup.Item value={ALL} class={ITEM}>All</ToggleGroup.Item>
      {#each Object.keys(labels) as id (id)}
        <ToggleGroup.Item value={id} class={ITEM}>{labels[id]}</ToggleGroup.Item>
      {/each}
    </ToggleGroup.Root>
  </div>
{/snippet}

<section class={ADMIN_PAGE_MAX_W}>
  <PageHeader title="Events">
    {#snippet adornment()}<MockupBadge />{/snippet}
    {#snippet tabs()}
      <PageTabs tabs={pageTabs} value={c.tab} onchange={(id: EventsTab) => (c.tab = id)} label="Events page tabs" />
    {/snippet}
    {#if c.tab === 'events'}
      <FilterBar class="items-center gap-x-5 gap-y-2">
        {@render toggles('Kind', KIND_LABEL, c.filters.kinds, (v) => (c.filters.kinds = v as EventKind[]))}
        {@render toggles('Gate', VERDICT_LABEL, c.filters.verdicts, (v) => (c.filters.verdicts = v as Verdict[]))}
        <SearchInput bind:value={c.filters.query} placeholder="Search events" class="w-44" />
        {#if c.filters.part}
          <span class="text-xs text-muted-foreground">Worked on by <span class="font-medium text-foreground">{PART_NAME[c.filters.part]}</span></span>
        {/if}
      </FilterBar>
    {/if}
  </PageHeader>

  <div class="grid gap-2">
    <SectionLabel level={2}>{dayLine}</SectionLabel>
    <PartsFlow counts={c.counts} picked={c.filters.part} onpick={c.pickPart} />
  </div>

  {#if c.tab === 'events'}
    <EventsTable events={c.events} onopen={c.show} />
  {:else if c.tab === 'held' || c.tab === 'wakeups'}
    <GateAndScheduler show={c.tab} held={c.held} wakeups={c.data.wakeups} now={c.now} onopen={c.show} />
  {:else}
    <LookRounds rounds={c.data.rounds} now={c.now} />
  {/if}
</section>

<!-- As wide as the kit's widest editing panel: the gate's rules and each part's in and out need the room -->
<DetailSheet
  bind:open={() => c.open !== null, (v) => { if (!v) c.openId = null; }}
  class="data-[side=right]:sm:max-w-5xl"
  title={c.open?.about ?? ''}
  description={c.open ? KIND_LABEL[c.open.kind] : ''}
>
  {#if c.open}<EventJourney e={c.open} now={c.now} />{/if}
</DetailSheet>
