<script lang="ts">
  // The Your reminders page (Hiro Row 1 - Mind A). The person's reminders as a calm list, one line each with its
  // date beside it, grouped the way Things groups them (Today, Upcoming, No date, Paused, Done and dropped), with the
  // filters and sorting on a sticky line above. A reminder opens in a wide side panel.
  //
  // Built from: the UI kit's PageHeader (the filters in its row under the title), ResourceView, SectionLabel and EmptyState, and this folder's pieces.
  import PageHeader from '$kit/ui/page-header.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import EmptyState from '$kit/ui/empty-state.svelte';
  import { slide } from 'svelte/transition';
  import { ADMIN_PAGE_MAX_W } from '$lib/styling/admin-tokens';
  import { RemindersPage } from './reminders-page.svelte';
  import RemindersFilterBar from './RemindersFilterBar.svelte';
  import ReminderLine from './ReminderLine.svelte';
  import ReminderPanel from './ReminderPanel.svelte';

  const c = new RemindersPage();
</script>

<svelte:head>
  <title>Your reminders - Hiro Admin</title>
</svelte:head>

<section class={ADMIN_PAGE_MAX_W}>
  <!-- The filters are the header's row under the title, so they stick with it and take no room of their own -->
  <PageHeader title="Your reminders">
    <RemindersFilterBar {c} />
  </PageHeader>

  <ResourceView
    resource={c.list}
    empty={(d) => d.reminders.length === 0}
    emptyMessage="No reminders yet"
    errorTitle="Could not load your reminders"
  >
    {#snippet children()}
      <div class="grid max-w-5xl gap-6">
        {#each c.sections as section (section.key)}
          <div class="grid gap-2">
            <SectionLabel level={2}>{section.title} · {section.reminders.length}</SectionLabel>
            <ul class="divide-y overflow-hidden rounded-lg border bg-card">
              {#each section.reminders as reminder (reminder.id)}
                <li transition:slide={{ duration: 250 }}>
                  <ReminderLine {reminder} section={section.key} now={c.now} onopen={c.open} ondone={c.setDone} settling={!!c.settling[reminder.id]} />
                </li>
              {/each}
            </ul>
          </div>
        {:else}
          <EmptyState message="No reminders match these filters" />
        {/each}
      </div>
    {/snippet}
  </ResourceView>
</section>

<ReminderPanel {c} />
