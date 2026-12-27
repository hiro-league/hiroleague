<script lang="ts">
  // What comes after today, by its day, each day with its page from a calendar; then what has no date, and what is paused.
  import { clock, day, dayOf } from '$kit/format/time';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import { repeatText, type Reminder } from '../reminders-model';
  import CalendarTile from './CalendarTile.svelte';
  import ReminderIcon from './ReminderIcon.svelte';
  import Tags from './Tags.svelte';
  import type { RemindersBoard } from './board.svelte';

  let { b }: { b: RemindersBoard } = $props();
</script>

{#snippet line(r: Reminder, when: string)}
  <button type="button" class="flex w-full items-center gap-3 rounded-lg p-1.5 text-left transition-colors hover:bg-accent/50" onclick={() => b.open(r)}>
    <ReminderIcon emoji={r.emoji} class="size-9 rounded-lg" />
    <span class="grid min-w-0 flex-1 gap-0.5">
      <span class="truncate text-sm font-medium" title={r.title}>{r.title}</span>
      <span class="flex min-w-0 items-center gap-2 overflow-hidden text-xs whitespace-nowrap text-muted-foreground">
        <span class="truncate">{[when, r.repeat ? repeatText(r.repeat, b.now) : ''].filter(Boolean).join(' · ')}</span>
        <Tags {r} now={b.now} repeat={false} />
      </span>
    </span>
  </button>
{/snippet}

<div class="grid grid-cols-1 gap-2">
  {#each b.coming as d (d.ymd)}
    {@const date = dayOf(d.ymd)}
    <div class="flex gap-3 rounded-xl border bg-card p-2.5">
      <span class="self-start" title={day(date, b.now)}><CalendarTile {date} /></span>
      <div class="grid min-w-0 flex-1 content-center">
        {#each d.times as t (t.key)}{@render line(t.reminder, t.allDay ? '' : clock(t.at))}{/each}
      </div>
    </div>
  {/each}
  {#each [{ title: 'No date', list: b.undated }, { title: 'Paused', list: b.paused }].filter((g) => g.list.length) as group (group.title)}
    <SectionLabel level={3} class="mt-2">{group.title}</SectionLabel>
    <div class="grid rounded-xl border bg-card p-2.5">
      {#each group.list as r (r.id)}{@render line(r, '')}{/each}
    </div>
  {/each}
</div>
