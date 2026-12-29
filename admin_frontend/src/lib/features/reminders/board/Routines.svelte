<script lang="ts">
  // The repeating reminders: when each comes next, and how it is going in one number, coloured by how much was done.
  // Built from: the kit's Panel.
  import { Flame } from '@lucide/svelte';
  import Panel from '$kit/ui/panel.svelte';
  import { clock, day } from '$kit/format/time';
  import { cn } from '$lib/utils';
  import { repeatText } from '../reminders-model';
  import ReminderIcon from './ReminderIcon.svelte';
  import type { RemindersBoard } from './board.svelte';
  import { scoreOf, streakOf, type ReminderTime, type Score } from './times';

  let { b }: { b: RemindersBoard } = $props();

  const SHOWN = 14;
  const colour = (s: Score) => (s.done / s.total >= 0.75 ? 'text-success' : s.done / s.total >= 0.4 ? 'text-primary' : 'text-warning');
  /** "Tomorrow, 1:00 PM"; further off, the day alone. */
  function when(t: ReminderTime): string {
    const name = day(t.at, b.now);
    return t.allDay || name.includes(',') ? name : `${name}, ${clock(t.at)}`;
  }
</script>

<Panel title="Routines" contentClass="grid grid-cols-1 gap-1 px-2">
  {#each b.routines as { reminder, next, times } (reminder.id)}
    {@const s = scoreOf(times.slice(-SHOWN))}
    {@const run = streakOf(times, b.today)}
    <!-- Two lines each, whatever the words: a long title is cut, and whole when pointed at -->
    <button type="button" class="flex h-14 items-center gap-3 rounded-lg px-2 text-left transition-colors hover:bg-accent/50" onclick={() => b.open(reminder)}>
      <ReminderIcon emoji={reminder.emoji} class="size-9 rounded-lg" />
      <span class="grid min-w-0 flex-1 grid-cols-1 gap-0.5">
        <span class="truncate text-sm font-medium" title={reminder.title}>{reminder.title}</span>
        <span class="truncate text-xs text-muted-foreground">
          {#if next}<span class="text-foreground">{when(next)}</span>{' · '}{/if}{repeatText(reminder.repeat!, b.now)}
        </span>
      </span>
      {#if s.total}
        <span class="flex shrink-0 items-center gap-2">
          {#if run > 1}
            <span class="flex items-center gap-0.5 text-xs font-semibold text-warning" title="{run} in a row"><Flame class="size-3.5" />{run}</span>
          {/if}
          <span class="text-xs text-muted-foreground tabular-nums" title="Done {s.done} of the last {s.total}"><b class={cn('text-xl font-bold', colour(s))}>{s.done}</b>/{s.total}</span>
        </span>
      {/if}
    </button>
  {/each}
</Panel>
