<script lang="ts">
  // The Events page (Hiro Row 1 - Mind A), for watching Hiro's parts work and debugging them, laid on the design's
  // blocks. At the top, the day (with ‹ › and Today) and the parts in the order an event goes through them, with what
  // each did that day. Then four tabs: the events (each opens its journey: the gate's every rule and each part's in
  // and out), what the gate holds now, the scheduler's wake-ups, and the reminder agent's look rounds. Read from the
  // core's records (lib/api/mind-events.ts).
  //
  // Built from: the UI kit's PageHeader, PageTabs, SectionLabel, FilterBar, SearchInput, ResourceView and DetailSheet;
  // shadcn-svelte's Toggle Group and Button; Lucide's chevrons; this folder's pieces.
  import { ChevronLeft, ChevronRight } from '@lucide/svelte';
  import * as ToggleGroup from '$kit/components/ui/toggle-group/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import PageHeader from '$kit/ui/page-header.svelte';
  import PageTabs from '$kit/ui/page-tabs.svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import FilterBar from '$kit/ui/filter-bar.svelte';
  import SearchInput from '$kit/ui/search-input.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import DetailSheet from '$kit/ui/detail-sheet.svelte';
  import { day, dayOf, shortDate, weekday } from '$kit/format/time';
  import { ADMIN_PAGE_MAX_W } from '$lib/styling/admin-tokens';
  import { EventsPage, type EventsTab } from './events-page.svelte';
  import { KIND_LABEL, PART_NAME, VERDICT_LABEL, type Verdict } from './events-model';
  import PartsFlow from './PartsFlow.svelte';
  import EventsTable from './EventsTable.svelte';
  import EventJourney from './EventJourney.svelte';
  import GateAndScheduler from './GateAndScheduler.svelte';
  import LookRounds from './LookRounds.svelte';
  import { isFeatureOn } from '$lib/shell/feature-switches.svelte';
  // mockup: the Initiation tab (Hiro Row 1 - Mind B, phase 1), on mock data; it follows the mock `initiation` switch
  import { initiationMock } from '$lib/shell/initiation-mock.svelte';
  import { InitiationView } from './initiation/initiation-view.svelte';
  import InitiationTab from './initiation/InitiationTab.svelte';

  const initiation = new InitiationView();

  const c = new EventsPage();

  const pageTabs = $derived([
    { id: 'events' as const, label: 'Events', count: c.allEvents.length },
    { id: 'held' as const, label: 'Held at the gate', count: c.held.length, countTone: 'warn' as const },
    { id: 'wakeups' as const, label: 'Wake-ups', count: c.wakeups.length },
    // The reminder agent's tab follows the reminders feature: switched off, it hides
    ...(isFeatureOn('reminders') ? [{ id: 'looks' as const, label: 'Reminder looks', count: c.rounds.length }] : []),
    // mockup
    ...(initiationMock.on ? [{ id: 'initiation' as const, label: 'Initiation', count: initiation.allWakes.length }] : [])
  ]);

  const ALL = 'all';
  const ITEM = 'h-7 px-2.5 text-xs data-[state=on]:border-primary data-[state=on]:bg-primary/15 data-[state=on]:text-foreground';
  /** A click on All (or unpicking the last one) clears the group; any other drops All. */
  const picked = (on: string[], next: string[]) => (on.length > 0 && next.includes(ALL) ? [] : next.filter((v) => v !== ALL));
  const dayLine = $derived.by(() => {
    const d = dayOf(c.day);
    return `${day(d, c.now)} · ${weekday(d)}, ${shortDate(d, false, c.now)}`;
  });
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
    {#snippet tabs()}
      <PageTabs tabs={pageTabs} value={c.tab} onchange={(id: EventsTab) => (c.tab = id)} label="Events page tabs" />
    {/snippet}
    {#if c.tab === 'events'}
      <FilterBar class="items-center gap-x-5 gap-y-2">
        {@render toggles('Kind', KIND_LABEL, c.filters.kinds, (v) => (c.filters.kinds = v))}
        {@render toggles('Gate', VERDICT_LABEL, c.filters.verdicts, (v) => (c.filters.verdicts = v as Verdict[]))}
        <SearchInput bind:value={c.filters.query} placeholder="Search events" class="w-44" />
        {#if c.filters.part}
          <span class="text-xs text-muted-foreground">Worked on by <span class="font-medium text-foreground">{PART_NAME[c.filters.part]}</span></span>
        {/if}
      </FilterBar>
    {/if}
  </PageHeader>

  <div class="grid gap-2">
    <SectionLabel level={2}>
      {dayLine}
      {#snippet actions()}
        <Button variant="outline" size="icon-sm" onclick={() => c.moveDay(-1)} title="The day before" aria-label="The day before"><ChevronLeft /></Button>
        <Button variant="outline" size="sm" disabled={c.day === c.today} onclick={c.toToday}>Today</Button>
        <Button variant="outline" size="icon-sm" disabled={c.day >= c.today} onclick={() => c.moveDay(1)} title="The day after" aria-label="The day after"><ChevronRight /></Button>
      {/snippet}
    </SectionLabel>
    <PartsFlow counts={c.counts} picked={c.filters.part} onpick={c.pickPart} />
  </div>

  {#if c.tab === 'events'}
    <ResourceView resource={c.eventsData} errorTitle="Could not read the events" loadingLabel="Reading the events…">
      {#snippet children(_data)}<EventsTable events={c.events} onopen={c.show} />{/snippet}
    </ResourceView>
  {:else if c.tab === 'held'}
    <ResourceView resource={c.heldData} errorTitle="Could not read what the gate holds" loadingLabel="Reading what the gate holds…">
      {#snippet children(_data)}<GateAndScheduler show="held" held={c.held} wakeups={[]} now={c.now} onopen={c.show} />{/snippet}
    </ResourceView>
  {:else if c.tab === 'wakeups'}
    <ResourceView
      resource={c.wakeupsData}
      empty={(d) => d.wake_ups.length === 0}
      emptyMessage="No wake-ups this day"
      errorTitle="Could not read the wake-ups"
      loadingLabel="Reading the wake-ups…"
    >
      {#snippet children(_data)}<GateAndScheduler show="wakeups" held={[]} wakeups={c.wakeups} now={c.now} onopen={c.show} />{/snippet}
    </ResourceView>
  {:else if c.tab === 'initiation'}
    <InitiationTab c={initiation} />
  {:else}
    <ResourceView
      resource={c.looksData}
      empty={(d) => d.rounds.length === 0}
      emptyMessage="No look rounds this day"
      errorTitle="Could not read the look rounds"
      loadingLabel="Reading the look rounds…"
    >
      {#snippet children(_data)}<LookRounds rounds={c.rounds} now={c.now} />{/snippet}
    </ResourceView>
  {/if}
</section>

<!-- As wide as the kit's widest editing panel: the gate's rules and each part's in and out need the room -->
<DetailSheet
  bind:open={() => c.open !== null, (v) => { if (!v) c.openId = null; }}
  class="data-[side=right]:sm:max-w-5xl"
  title={c.open?.about ?? ''}
  description={c.open?.kindLabel ?? ''}
>
  {#if c.open}<EventJourney e={c.open} now={c.now} />{/if}
</DetailSheet>
