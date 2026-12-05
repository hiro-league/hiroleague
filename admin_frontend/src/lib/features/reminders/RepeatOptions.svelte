<script lang="ts">
  // mockup: the options of a reminder's repeat, under its Repeat row: every so many hours, days, weeks, months or
  // years (with chosen weekdays, or a day or weekday of the month), or a count in a week; counted from the date or from
  // when you did it; when it ends; and skipping the next time.
  //
  // Built from: the UI kit's Segmented, PickSelect and DateField; shadcn-svelte's Input, Toggle Group and Button.
  import { Input } from '$kit/components/ui/input/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import * as ToggleGroup from '$kit/components/ui/toggle-group/index.js';
  import Segmented from '$kit/ui/segmented.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import DateField from '$kit/ui/date-field.svelte';
  import { NTH_LABEL, UNIT_LABEL, WEEKDAYS, dayText, type Repeat, type Unit } from './reminders-model';

  interface Props {
    /** The draft's repeat, edited in place. */
    repeat: Repeat;
    /** The reminder's date: the next time, which "skip" skips. */
    date: string;
    now: number;
  }
  let { repeat: r, date, now }: Props = $props();

  const UNITS = (Object.keys(UNIT_LABEL) as Unit[]).map((value) => ({ value, label: UNIT_LABEL[value] }));
  const NTHS = [1, 2, 3, 4, -1].map((n) => ({ value: String(n), label: NTH_LABEL[n][0].toUpperCase() + NTH_LABEL[n].slice(1) }));
  const DAYS = WEEKDAYS.map((label, i) => ({ value: String(i), label }));
  const num = (v: string | number, min: number) => Math.max(min, Math.round(Number(v)) || min);
</script>

{#snippet line(label: string)}
  <span class="w-24 shrink-0 text-xs text-muted-foreground">{label}</span>
{/snippet}

<Segmented
  label="Repeat by"
  size="sm"
  options={[
    { value: 'every', label: 'Every…' },
    { value: 'timesAWeek', label: 'Times a week' }
  ]}
  value={r.rhythm}
  onchange={(v) => (r.rhythm = v)}
/>

{#if r.rhythm === 'every'}
  <div class="flex flex-wrap items-center gap-2">
    {@render line('Every')}
    <Input type="number" min="1" class="h-8 w-16" value={r.every} onchange={(e) => (r.every = num(e.currentTarget.value, 1))} aria-label="Every how many" />
    <PickSelect value={r.unit} options={UNITS} onchange={(v) => (r.unit = v as Unit)} label="Unit" class="h-8 w-28 text-sm" />
  </div>

  {#if r.unit === 'weeks'}
    <div class="flex flex-wrap items-center gap-2">
      {@render line('On')}
      <ToggleGroup.Root
        type="multiple"
        variant="outline"
        size="sm"
        spacing={1}
        aria-label="Weekdays"
        bind:value={() => r.weekdays.map(String), (v: string[]) => (r.weekdays = v.map(Number).sort())}
      >
        {#each DAYS as d (d.value)}
          <ToggleGroup.Item value={d.value} class="h-7 min-w-10 px-2 text-xs data-[state=on]:border-primary data-[state=on]:bg-primary/15">{d.label}</ToggleGroup.Item>
        {/each}
      </ToggleGroup.Root>
    </div>
  {/if}

  {#if r.unit === 'months'}
    <div class="flex flex-wrap items-center gap-2">
      {@render line('On')}
      <Segmented
        label="On which day of the month"
        size="sm"
        options={[
          { value: 'day', label: 'A day' },
          { value: 'last', label: 'The last day' },
          { value: 'weekday', label: 'A weekday' }
        ]}
        value={r.monthOn}
        onchange={(v) => (r.monthOn = v)}
      />
      {#if r.monthOn === 'day'}
        <Input type="number" min="1" max="31" class="h-8 w-16" value={r.monthDay} onchange={(e) => (r.monthDay = Math.min(31, num(e.currentTarget.value, 1)))} aria-label="Day of the month" />
      {:else if r.monthOn === 'weekday'}
        <PickSelect value={String(r.nth)} options={NTHS} onchange={(v) => (r.nth = Number(v))} label="Which one" class="h-8 w-24 text-sm" />
        <PickSelect value={String(r.nthWeekday)} options={DAYS} onchange={(v) => (r.nthWeekday = Number(v))} label="Weekday" class="h-8 w-20 text-sm" />
      {/if}
    </div>
  {/if}
{:else}
  <div class="flex flex-wrap items-center gap-2">
    {@render line('Count')}
    <Input type="number" min="1" max="7" class="h-8 w-16" value={r.timesAWeek} onchange={(e) => (r.timesAWeek = Math.min(7, num(e.currentTarget.value, 1)))} aria-label="Times a week" />
    <span class="text-sm">times a week</span>
  </div>
{/if}

<div class="flex flex-wrap items-center gap-2">
  {@render line('Counted from')}
  <Segmented
    label="Counted from"
    size="sm"
    options={[
      { value: 'date', label: 'The date' },
      { value: 'done', label: 'When you did it' }
    ]}
    value={r.from}
    onchange={(v) => (r.from = v)}
  />
</div>

<div class="flex flex-wrap items-center gap-2">
  {@render line('Ends')}
  <Segmented
    label="Ends"
    size="sm"
    options={[
      { value: 'never', label: 'Never' },
      { value: 'date', label: 'On a date' },
      { value: 'count', label: 'After a count' }
    ]}
    value={r.ends}
    onchange={(v) => (r.ends = v)}
  />
  {#if r.ends === 'date'}
    <DateField value={r.endDate} onchange={(v) => (r.endDate = v)} />
  {:else if r.ends === 'count'}
    <Input type="number" min="1" class="h-8 w-16" value={r.endCount} onchange={(e) => (r.endCount = num(e.currentTarget.value, 1))} aria-label="How many times" />
    <span class="text-sm">times</span>
  {/if}
</div>

{#if date}
  <div class="flex flex-wrap items-center gap-2">
    {@render line('Skip')}
    {#if r.skip}
      <span class="text-sm">Skips {dayText(r.skip, now)}</span>
      <Button size="sm" variant="ghost" onclick={() => (r.skip = '')}>Undo</Button>
    {:else}
      <Button size="sm" variant="outline" onclick={() => (r.skip = date)}>Skip the next one, {dayText(date, now)}</Button>
    {/if}
  </div>
{/if}
