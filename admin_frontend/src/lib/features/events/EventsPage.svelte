<script lang="ts">
  // The Conversation journeys page, at /events (Hiro Row 1 - Mind A), for watching Hiro's parts work and debugging them, laid on the design's
  // blocks. At the header's right, the days (today by default; a span picked on the calendar, ‹ › stepping by its length, and
  // shortcuts); under it the parts in the order an event goes through them, with what each did those days (the span's totals).
  // Over more than one day, each list is grouped by day, the newest first. Then the tabs: the events (each opens its journey: the gate's every rule and each part's in
  // and out), what the gate holds now, and the reminder agent's look rounds (the scheduler's jobs are on Background work). Read from the
  // core's records (lib/api/mind-events.ts). The initiation system is in the same flow while its feature is on: its
  // parts in the strip, its messages among the events, and its wakes and memory extraction's runs as two more tabs.
  //
  // Built from: the UI kit's PageHeader, PageTabs, FilterBar, SearchInput, Segmented, ResourceView and DetailSheet;
  // shadcn-svelte's Toggle Group; the admin's DayRangePicker (shadcn-svelte's Range Calendar); this folder's pieces.
  import * as ToggleGroup from '$kit/components/ui/toggle-group/index.js';
  import Segmented from '$kit/ui/segmented.svelte';
  import DayRangePicker from '$lib/components/page/DayRangePicker.svelte';
  import PageHeader from '$kit/ui/page-header.svelte';
  import PageTabs from '$kit/ui/page-tabs.svelte';
  import FilterBar from '$kit/ui/filter-bar.svelte';
  import SearchInput from '$kit/ui/search-input.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import DetailSheet from '$kit/ui/detail-sheet.svelte';
  import { plural } from '$kit/format/number';
  import { ADMIN_PAGE_MAX_W } from '$lib/styling/admin-tokens';
  import { EventsPage, type EventsTab } from './events-page.svelte';
  import { KIND_LABEL, PART_NAME, SHORTCUTS, VERDICT_LABEL, type Shortcut, type Verdict } from './events-model';
  import DayGroups from './DayGroups.svelte';
  import PartsFlow from './PartsFlow.svelte';
  import EventsTable from './EventsTable.svelte';
  import EventJourney from './EventJourney.svelte';
  import HeldAtGate from './HeldAtGate.svelte';
  import LookRounds from './LookRounds.svelte';
  import { untrack } from 'svelte';
  import { onAddress } from '$lib/preferences/create-tab-preferences.svelte';
  import { who } from '$kit/state/who.svelte';
  import { shownTabWords } from '$lib/shell/page-tabs';
  import { isFeatureOn } from '$lib/shell/feature-switches.svelte';
  // The initiation system in the page's flow (Hiro Row 1 - Mind B): it follows the feature's switch
  import { InitiationView } from './initiation/initiation-view.svelte';
  import InitiationTab from './initiation/InitiationTab.svelte';
  import { START_KIND } from './initiation/initiation-model';

  const c = new EventsPage();
  onAddress(c.followAddress);
  const initiationOn = $derived(isFeatureOn('initiation'));
  const initiation = new InitiationView(() => c.days, c.steps, () => initiationOn);
  const MESSAGE = 'person_message';
  const onlyMessages = $derived(c.tab === 'events' && c.filters.kinds.length === 1 && c.filters.kinds[0] === MESSAGE);
  const pickMessages = () => {
    c.filters.kinds = onlyMessages ? [] : [MESSAGE];
    c.tab = 'events';
  };
  /** The Kind filter: a conversation Hiro starts is offered while the feature is on. */
  const kindLabels = $derived(Object.fromEntries(Object.entries(KIND_LABEL).filter(([kind]) => initiationOn || kind !== START_KIND)));
  const peopleLabels = $derived(Object.fromEntries(initiation.people.map((p) => [p, p])));
  /** A wake's message, as the event it became: the events tab, with its journey open. */
  const showEvent = (id: string) => {
    initiation.openId = null;
    c.tab = 'events';
    c.openId = id;
  };
  const FLOW_TAB = { trigger: 'wakes', initiation: 'wakes', extraction: 'runs' } as const;

  // The page's tabs, as the side menu has them (lib/shell/nav.ts: a feature switched off takes its tabs), with counts
  const counts = $derived<Record<EventsTab, number>>({
    events: c.allEvents.length,
    held: c.held.length,
    looks: c.rounds.length,
    wakes: initiation.dayWakes.length,
    runs: initiation.dayRuns.length
  });
  const pageTabs = $derived(
    shownTabWords<EventsTab>(who.me, '/events').map((t) => ({
      ...t,
      count: counts[t.id],
      ...(t.id === 'held' ? { countTone: 'warn' as const } : {})
    }))
  );
  // A feature switched off while one of its tabs shows: back to the events
  $effect(() => {
    if (!pageTabs.some((t) => t.id === c.tab)) untrack(() => (c.tab = 'events'));
  });

  const ALL = 'all';
  const ITEM = 'h-7 px-2.5 text-xs data-[state=on]:border-primary data-[state=on]:bg-primary/15 data-[state=on]:text-foreground';
  /** A click on All (or unpicking the last one) clears the group; any other drops All. */
  const picked = (on: string[], next: string[]) => (on.length > 0 && next.includes(ALL) ? [] : next.filter((v) => v !== ALL));
</script>

<svelte:head>
  <title>Conversation journeys - Hiro Core</title>
</svelte:head>

{#snippet toggles(label: string, labels: Record<string, string>, on: string[], set: (v: string[]) => void)}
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
      {#each Object.keys(labels) as id (id)}
        <ToggleGroup.Item value={id} class={ITEM}>{labels[id]}</ToggleGroup.Item>
      {/each}
    </ToggleGroup.Root>
  </div>
{/snippet}

<section class={ADMIN_PAGE_MAX_W}>
  <PageHeader title="Conversation journeys">
    {#snippet tabs()}
      <PageTabs tabs={pageTabs} value={c.tab} onchange={(id: EventsTab) => (c.tab = id)} label="Conversation journeys tabs" />
    {/snippet}
    <!-- The days are the whole page's: the flow's counts and every list follow them (what the gate holds is now's) -->
    {#snippet actions()}
      <DayRangePicker span={c.span} now={c.now} canLater={c.canLater} onpick={c.setSpan} onshift={c.shift} hint="Pick the first day, then the last (up to 31 days)." />
      <Segmented label="Days shown" options={SHORTCUTS} value={c.shortcut} onchange={(s: Shortcut) => c.pick(s)} />
    {/snippet}
  </PageHeader>

  <PartsFlow
    counts={c.counts}
    picked={c.filters.part}
    onpick={c.pickPart}
    messages={initiationOn
      ? { line: plural(c.allEvents.filter((e) => e.kind === MESSAGE).length, 'message'), picked: onlyMessages, onpick: pickMessages }
      : undefined}
    initiation={initiationOn ? { counts: initiation.counts, picked: (p) => FLOW_TAB[p] === c.tab, onpick: (p) => (c.tab = FLOW_TAB[p]) } : undefined}
  />

  <!-- The filters sit under the flow, over the list they filter, so the flow keeps its place from tab to tab -->
  {#if c.tab === 'events'}
    <FilterBar class="items-center gap-x-5 gap-y-2">
      {@render toggles('Kind', kindLabels, c.filters.kinds, (v) => (c.filters.kinds = v))}
      {@render toggles('Gate', VERDICT_LABEL, c.filters.verdicts, (v) => (c.filters.verdicts = v as Verdict[]))}
      <SearchInput bind:value={c.filters.query} placeholder="Search events" class="w-44" />
      {#if c.filters.part}
        <span class="text-xs text-muted-foreground">Worked on by <span class="font-medium text-foreground">{PART_NAME[c.filters.part]}</span></span>
      {/if}
    </FilterBar>
  {:else if c.tab === 'wakes' || c.tab === 'runs'}
    <FilterBar class="items-center gap-x-5 gap-y-2">
      {@render toggles('Person', peopleLabels, initiation.persons, (v) => (initiation.persons = v))}
    </FilterBar>
  {/if}

  {#if c.tab === 'events'}
    <ResourceView resource={c.eventsData} errorTitle="Could not read the events" loadingLabel="Reading the events…">
      {#snippet children(_data)}
        <DayGroups items={c.events} many={c.many} now={c.now}>
          {#snippet children(events)}<EventsTable {events} onopen={c.show} />{/snippet}
        </DayGroups>
      {/snippet}
    </ResourceView>
  {:else if c.tab === 'held'}
    <ResourceView resource={c.heldData} errorTitle="Could not read what the gate holds" loadingLabel="Reading what the gate holds…">
      {#snippet children(_data)}<HeldAtGate held={c.held} now={c.now} onopen={c.show} />{/snippet}
    </ResourceView>
  {:else if c.tab === 'wakes' || c.tab === 'runs'}
    <InitiationTab c={initiation} list={c.tab} many={c.many} onevent={showEvent} />
  {:else}
    <ResourceView
      resource={c.looksData}
      empty={() => c.rounds.length === 0}
      emptyMessage={c.many ? 'No look rounds these days' : 'No look rounds this day'}
      errorTitle="Could not read the look rounds"
      loadingLabel="Reading the look rounds…"
    >
      {#snippet children(_data)}
        <DayGroups items={c.rounds} many={c.many} now={c.now}>
          {#snippet children(rounds)}<LookRounds {rounds} now={c.now} />{/snippet}
        </DayGroups>
      {/snippet}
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
  {#if c.open}<EventJourney e={c.open} now={c.now} steps={c.steps} extras={initiationOn} />{/if}
</DetailSheet>
