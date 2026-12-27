<script lang="ts">
  // What came round before today and nobody said what became of it: one short line a reminder, with how many. It is
  // answered in one press, or opened to pick the days one by one; a line goes once all of it is answered.
  //
  // Built from: shadcn-svelte's Badge, Button and Toggle (a day). It opens as the kit's Section does.
  import { Check, ChevronDown, X } from '@lucide/svelte';
  import { slide } from 'svelte/transition';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Toggle } from '$kit/components/ui/toggle/index.js';
  import { dateTime, day, shortDate, weekday } from '$kit/format/time';
  import { cn } from '$lib/utils';
  import CalendarTile from './CalendarTile.svelte';
  import ReminderIcon from './ReminderIcon.svelte';
  import type { RemindersBoard } from './board.svelte';

  let { b }: { b: RemindersBoard } = $props();
  const uid = $props.id();
  /** The latest days shown when a line opens; the ones before them wait behind a button. */
  const LATEST = 14;
  let opened = $state<Record<string, boolean>>({});
  let whole = $state<Record<string, boolean>>({});
</script>

<ul class="divide-y rounded-xl border bg-card">
  {#each b.unanswered as line (line.reminder.id)}
    {@const id = line.reminder.id}
    {@const single = line.times.length === 1}
    {@const left = line.times.filter((t) => t.state === 'unmarked').length}
    <li transition:slide={{ duration: 300 }} class="p-2.5">
      <div class="flex flex-wrap items-center gap-x-3 gap-y-2">
        <button type="button" class="flex min-w-48 flex-1 items-center gap-3 rounded-lg text-left transition-colors hover:bg-accent/50" onclick={() => b.open(line.reminder)}>
          <ReminderIcon emoji={line.reminder.emoji} class="size-8 rounded-lg" />
          <span class="min-w-0 truncate text-sm font-medium" title={line.reminder.title}>{line.reminder.title}</span>
        </button>
        {#if single}
          <span class="text-xs text-muted-foreground">{line.times[0].allDay ? day(line.times[0].at, b.now) : dateTime(line.times[0].at, { now: b.now })}</span>
        {:else}
          <Button variant="ghost" size="sm" aria-expanded={!!opened[id]} aria-controls="{uid}-{id}" title="Pick the days" onclick={() => (opened[id] = !opened[id])}>
            {#if left}<Badge variant="outline" class="border-warning/50 text-warning tabular-nums">{left}</Badge>days{:else}<Check class="text-success" />{/if}
            <ChevronDown class={cn('transition-transform', opened[id] && 'rotate-180')} />
          </Button>
        {/if}
        <span class="flex gap-1.5">
          <Button size="sm" variant="outline" disabled={left === 0} onclick={() => b.markRest(line.times, 'done')}>
            <Check class="text-success" />{single ? 'Done' : 'All done'}
          </Button>
          <Button size="sm" variant="ghost" disabled={left === 0} onclick={() => b.markRest(line.times, 'missed')}>
            <X />{single ? 'Missed' : left === line.times.length ? 'All missed' : 'Missed the rest'}
          </Button>
        </span>
      </div>
      <div id="{uid}-{id}" hidden={!opened[id]}>
        {#if opened[id]}
          {@const earlier = whole[id] ? 0 : Math.max(0, line.times.length - LATEST)}
          <div transition:slide={{ duration: 200 }} class="flex flex-wrap items-center gap-2 pt-3 sm:pl-11">
            {#if earlier}
              <Button variant="outline" class="h-auto w-12 flex-col gap-0 self-stretch px-0 text-xs" title="Show the earlier days" onclick={() => (whole[id] = true)}>
                <b class="text-base leading-tight">{earlier}</b>earlier
              </Button>
            {/if}
            {#each line.times.slice(earlier) as t (t.key)}
              <Toggle
                bind:pressed={() => t.state === 'done', () => b.mark(t, 'done')}
                class="h-auto min-w-0 rounded-lg p-0 hover:bg-accent/60 data-[state=on]:bg-transparent"
                aria-label="Done on {weekday(t.at)}, {shortDate(t.at, false, b.now)}"
                title={dateTime(t.at, { now: b.now })}
              >
                <CalendarTile date={new Date(t.at)} small mark={t.state === 'done' || t.state === 'missed' ? t.state : null} />
              </Toggle>
            {/each}
          </div>
        {/if}
      </div>
    </li>
  {/each}
</ul>
