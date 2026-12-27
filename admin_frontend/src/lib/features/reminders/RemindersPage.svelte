<script lang="ts">
  // Your reminders: the day on top among its days; what comes; what was never answered; and beside them the routines and
  // all that is done. A reminder opens in the side panel.
  //
  // Built from: the UI kit's PageHeader, SearchInput, PickSelect, ResourceView and SectionLabel, shadcn-svelte's Toggle, and
  // the pieces in board/.
  import { ChevronsUp, Lightbulb, MapPin, User } from '@lucide/svelte';
  import { Toggle } from '$kit/components/ui/toggle/index.js';
  import EmptyState from '$kit/ui/empty-state.svelte';
  import PageHeader from '$kit/ui/page-header.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import SearchInput from '$kit/ui/search-input.svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import { ADMIN_PAGE_MAX_W } from '$lib/styling/admin-tokens';
  import { cn } from '$lib/utils';
  import ReminderPanel from './ReminderPanel.svelte';
  import { RemindersPage } from './reminders-page.svelte';
  import { RemindersBoard } from './board/board.svelte';
  import { ABOUT_COLOR } from './board/look';
  import type { Named, Naming } from './board/names';
  import ComingUp from './board/ComingUp.svelte';
  import DayCard from './board/DayCard.svelte';
  import DoneList from './board/DoneList.svelte';
  import Routines from './board/Routines.svelte';
  import UnansweredList from './board/UnansweredList.svelte';

  const c = new RemindersPage();
  const b = new RemindersBoard(c);

  const TOGGLE = 'data-[state=on]:border-primary data-[state=on]:bg-primary/15';
</script>

{#snippet named(of: Naming, any: string, list: Named[])}
  <PickSelect
    value={b[of]}
    options={[{ value: '', label: any }, ...list.map((n) => ({ value: n.key, label: `${n.name} (${n.count})` }))]}
    text={list.find((n) => n.key === b[of])?.name ?? any}
    label={of === 'person' ? 'Person' : 'Place'}
    onchange={(key) => (b[of] = key)}
    class={cn('h-8 max-w-48 text-sm font-medium', b[of] && 'border-primary bg-primary/15 dark:bg-primary/15')}
  >
    {#snippet mark()}
      {#if of === 'person'}<User class="size-4 shrink-0 {ABOUT_COLOR.person}" />{:else}<MapPin class="size-4 shrink-0 {ABOUT_COLOR.place}" />{/if}
    {/snippet}
  </PickSelect>
{/snippet}

<section class={ADMIN_PAGE_MAX_W}>
  <PageHeader title="Your reminders">
    <!-- Over the lists they filter, from the same left edge -->
    <div class="flex flex-wrap items-center gap-2">
      <SearchInput variant="inline" bind:value={b.query} placeholder="Search reminders" class="h-8 w-40 min-w-0 sm:w-64" />
      {@render named('person', 'Any person', b.people)}
      {@render named('place', 'Any place', b.places)}
      <Toggle variant="outline" bind:pressed={b.important} class={TOGGLE}><ChevronsUp class="text-warning" />Important</Toggle>
      <Toggle variant="outline" bind:pressed={b.hiros} title="Hiro's own reminders" class={TOGGLE}><Lightbulb class="text-primary" />Hiro's</Toggle>
    </div>
  </PageHeader>

  <ResourceView
    resource={c.list}
    empty={(d) => d.reminders.length === 0}
    emptyMessage="No reminders yet"
    errorTitle="Could not load your reminders"
    quiet
  >
    {#snippet children()}
      <div class="@container">
        {#if b.reminders.length === 0}
          <EmptyState message="No reminders match" />
        {:else}
          <div class="grid grid-cols-1 items-start gap-6 @min-[860px]:grid-cols-[minmax(0,1.9fr)_minmax(0,1fr)]">
            <div class="grid min-w-0 grid-cols-1 gap-6">
              <DayCard {b} />
              {#if b.coming.length || b.undated.length || b.paused.length}
                <div class="grid grid-cols-1 gap-2">
                  <SectionLabel level={2}>Coming up</SectionLabel>
                  <ComingUp {b} />
                </div>
              {/if}
              {#if b.unanswered.length}
                <div class="grid grid-cols-1 gap-2">
                  <SectionLabel level={2}>Did you do these? · {b.unansweredCount}</SectionLabel>
                  <UnansweredList {b} />
                </div>
              {/if}
            </div>
            <div class="grid min-w-0 grid-cols-1 gap-6">
              {#if b.routines.length}<Routines {b} />{/if}
              {#if b.closed.length}<DoneList {b} />{/if}
            </div>
          </div>
        {/if}
      </div>
    {/snippet}
  </ResourceView>
</section>

<ReminderPanel {c} />
