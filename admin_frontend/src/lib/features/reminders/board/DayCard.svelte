<script lang="ts">
  // The top of the page: the picked day with how much of it is done, the days around it as Coming up draws them, and the
  // day's reminders to tick. Any day can be opened, so what was missed on Tuesday is answered on Tuesday.
  //
  // Built from: shadcn-svelte's Card, Toggle Group (the days), Badge, Checkbox and Button.
  import { Check, Undo2 } from '@lucide/svelte';
  import { fade, scale, slide } from 'svelte/transition';
  import { flip } from 'svelte/animate';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import * as Card from '$kit/components/ui/card/index.js';
  import * as ToggleGroup from '$kit/components/ui/toggle-group/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import { clock, day, dayOf } from '$kit/format/time';
  import { cn } from '$lib/utils';
  import CalendarTile from './CalendarTile.svelte';
  import DoneLine from './DoneLine.svelte';
  import ReminderIcon from './ReminderIcon.svelte';
  import Tags from './Tags.svelte';
  import TickBox from './TickBox.svelte';
  import type { RemindersBoard } from './board.svelte';
  import { dayTitle, scoreOf } from './times';

  let { b }: { b: RemindersBoard } = $props();

  /** Past this many, the rest wait behind a button. */
  const SHOWN = 6;
  /** The day whose whole list was opened. */
  let whole = $state('');

  const title = $derived(dayTitle(b.day, b.now));
  const score = $derived(scoreOf(b.dayTimes));
  const allDone = $derived(score.total > 0 && score.done === score.total);
  const ahead = $derived(b.day > b.today);
  const shown = $derived(whole === b.day ? b.dayTimes : b.dayTimes.slice(0, SHOWN));
  const hidden = $derived(b.dayTimes.length - shown.length);
</script>

<Card.Root class="@container gap-0 py-0">
  <!-- The picked day, then the days around it as pages of a calendar. With little room the days go under. -->
  <div class="grid grid-cols-1 items-center gap-x-6 gap-y-4 p-4 @min-[720px]:grid-cols-[16rem_minmax(0,1fr)]">
    <div class="min-w-0">
      <div class="flex items-center justify-between gap-4">
        <div class="min-w-0">
          <h2 class="flex items-center gap-2 text-2xl leading-tight font-bold">
            <span class="truncate">{title.name}</span>
            {#if b.day === b.today}<Badge class="shrink-0">Today</Badge>{/if}
          </h2>
          <p class="truncate text-sm text-muted-foreground">{title.date}</p>
        </div>
        <!-- The way back, at the far side of the date so it isn't read as a word about it -->
        {#if b.day !== b.today}
          <Button variant="outline" size="sm" class="shrink-0" title="Back to today" onclick={b.backToToday}><Undo2 class="text-primary" />Today</Button>
        {/if}
      </div>
      <p class="mt-2 flex h-5 items-center gap-2.5 text-sm font-medium tabular-nums">
        {#if ahead && score.total}
          {score.total} to come
        {:else if score.total}
          <DoneLine {score} class="h-1.5 min-w-0 flex-1" />
          <span class={cn('flex shrink-0 items-center gap-1', allDone && 'text-success')}>
            {#if allDone}<span in:scale={{ start: 0.4, duration: 300 }}><Check class="size-4 stroke-3" /></span>{/if}{score.done} of {score.total} done
          </span>
        {/if}
      </p>
    </div>

    <ToggleGroup.Root
      type="single"
      class="flex w-full min-w-0 gap-2"
      aria-label="Day"
      bind:value={() => b.day, (next: string) => (b.day = next || b.day)}
    >
      {#each b.days as ymd, i (ymd)}
        {@const s = scoreOf(b.on(ymd))}
        {@const date = dayOf(ymd)}
        {@const what = ymd > b.today ? `${s.total} to come` : `${s.done} of ${s.total} done`}
        <!-- The days glide along as another is picked -->
        <div class={cn('min-w-0 flex-1', (i === 0 || i === 6) && 'hidden @min-[480px]:block')} animate:flip={{ duration: 250 }} in:fade={{ duration: 250 }}>
          <ToggleGroup.Item
            value={ymd}
            class="group h-auto w-full min-w-0 rounded-lg! p-0! hover:bg-accent/60 data-[state=on]:bg-primary/10 data-[state=on]:text-foreground"
            aria-label="{day(date, b.now)}: {what}"
            title={what}
          >
            <CalendarTile
              {date}
              today={ymd === b.today}
              class={cn('w-full group-data-[state=on]:border-primary group-data-[state=on]:ring-1 group-data-[state=on]:ring-primary', !s.total && 'text-muted-foreground')}
            >
              <!-- A day still to come has nothing to be done yet, so no line that looks like a day left undone -->
              <span class="block h-2 px-2">{#if ymd <= b.today && s.total}<DoneLine score={s} />{/if}</span>
            </CalendarTile>
          </ToggleGroup.Item>
        </div>
      {/each}
    </ToggleGroup.Root>
  </div>

  <div class="grid gap-2 px-4 pb-4">
    <!-- Another day comes in whole: only a change within the day moves -->
    {#key b.day}
      <ul class="grid grid-cols-1 gap-2 @min-[560px]:grid-cols-2">
        {#each shown as t (t.key)}
          <li
            animate:flip={{ duration: 250 }}
            in:slide={{ duration: 200 }}
            class={cn('flex items-center rounded-lg border transition-colors', t.state === 'done' && 'border-success/30 bg-success/10')}
          >
            <button type="button" class="flex min-w-0 flex-1 items-center gap-2.5 rounded-lg p-2 text-left transition-colors hover:bg-accent/50" onclick={() => b.open(t.reminder)}>
              <ReminderIcon emoji={t.reminder.emoji} class="size-8 rounded-lg" />
              <span class="grid min-w-0 flex-1">
                <span class={cn('truncate text-sm font-medium', t.state === 'missed' && 'text-muted-foreground line-through')} title={t.reminder.title}>{t.reminder.title}</span>
                <span class="flex min-w-0 items-center gap-2 overflow-hidden text-xs whitespace-nowrap text-muted-foreground">
                  <span class="shrink-0">{t.allDay ? 'Any time' : clock(t.at)}{t.state === 'missed' ? ' · Missed' : ''}</span>
                  <Tags r={t.reminder} now={b.now} />
                </span>
              </span>
            </button>
            {#if !ahead}<span class="flex shrink-0 px-2"><TickBox time={t} onmark={() => b.mark(t, 'done')} /></span>{/if}
          </li>
        {:else}
          <li class="py-3 text-center text-sm text-muted-foreground @min-[560px]:col-span-2">Nothing on this day</li>
        {/each}
      </ul>
    {/key}
    {#if b.dayTimes.length > SHOWN}
      <Button variant="ghost" size="sm" class="justify-self-center" onclick={() => (whole = hidden ? b.day : '')}>{hidden ? `${hidden} more` : 'Show less'}</Button>
    {/if}
  </div>
</Card.Root>
