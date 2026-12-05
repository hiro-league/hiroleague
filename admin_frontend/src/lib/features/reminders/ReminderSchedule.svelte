<script lang="ts">
  // mockup: the Schedule tab of a reminder's panel, in one column: its date, time (or a part of the day), deadline,
  // early alerts and repeat. Each is switched on or off, and shows its options only while it is on.
  //
  // Built from: this folder's SwitchBlock and RepeatOptions; the UI kit's DateField, Segmented and PickSelect; the
  // admin's TimeInput; shadcn-svelte's Button.
  import { X } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import DateField from '$kit/ui/date-field.svelte';
  import TimeInput from '$lib/components/page/TimeInput.svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import SwitchBlock from './SwitchBlock.svelte';
  import RepeatOptions from './RepeatOptions.svelte';
  import {
    DAY_PART_SHORT,
    EARLY,
    blankRepeat,
    dayText,
    earlyText,
    repeatText,
    whenText,
    ymdOf,
    type DayPart,
    type EarlyKey,
    type Reminder
  } from './reminders-model';

  interface Props {
    /** The open reminder's draft, edited in place. */
    r: Reminder;
    now: number;
  }
  let { r, now }: Props = $props();

  const today = $derived(ymdOf(new Date(now)));
  const inDays = (n: number) => ymdOf(new Date(now + n * 86_400_000));
  const DAY_PARTS = (Object.keys(DAY_PART_SHORT) as DayPart[]).map((value) => ({ value, label: DAY_PART_SHORT[value] }));
  const EARLY_OPTS = EARLY.map((e) => ({ value: e.key, label: e.label }));

  function setDate(on: boolean) {
    if (on) r.date = r.date || today;
    else Object.assign(r, { date: '', time: '', dayPart: '' });
  }
  function setTime(on: boolean) {
    if (on) r.time = '09:00';
    else Object.assign(r, { time: '', dayPart: '' });
  }
  function timeKind(kind: 'time' | 'part') {
    if (kind === 'time') Object.assign(r, { time: '09:00', dayPart: '' });
    else Object.assign(r, { time: '', dayPart: 'morning' });
  }
  function addEarly() {
    const next = EARLY.find((e) => !r.early.includes(e.key));
    if (next) r.early = [...r.early, next.key];
  }
</script>

<div class="grid gap-3">
  <SwitchBlock label="Date" summary={r.date ? whenText(r, now) : undefined} on={!!r.date} onswitch={setDate}>
    <DateField value={r.date} onchange={(v) => (r.date = v)} />
  </SwitchBlock>

  <SwitchBlock
    label="Time"
    help="A time, or a part of the day such as the morning. What each part of the day means is set once, in the settings."
    on={!!(r.time || r.dayPart)}
    disabled={!r.date}
    off="Needs a date"
    onswitch={setTime}
  >
    <Segmented
      label="A time or a part of the day"
      size="sm"
      options={[
        { value: 'time', label: 'At a time' },
        { value: 'part', label: 'A part of the day' }
      ]}
      value={r.dayPart ? 'part' : 'time'}
      onchange={timeKind}
    />
    {#if r.dayPart}
      <Segmented label="Part of the day" size="sm" options={DAY_PARTS} value={r.dayPart} onchange={(v: DayPart) => (r.dayPart = v)} />
    {:else}
      <TimeInput value={r.time} onchange={(v) => (r.time = v)} label="Time" />
    {/if}
  </SwitchBlock>

  <SwitchBlock
    label="Deadline"
    help="The day it must be done by, apart from the date it is brought up."
    summary={r.deadline ? `Before ${dayText(r.deadline, now)}` : undefined}
    on={!!r.deadline}
    onswitch={(on) => (r.deadline = on ? r.date || inDays(7) : '')}
  >
    <DateField value={r.deadline} onchange={(v) => (r.deadline = v)} />
  </SwitchBlock>

  <SwitchBlock
    label="Early alerts"
    help="Extra alerts before the date or the deadline, such as the day before and an hour before."
    summary={r.early.length ? earlyText(r.early) : undefined}
    on={r.early.length > 0}
    disabled={!r.date && !r.deadline}
    off="Needs a date or a deadline"
    onswitch={(on) => (r.early = on ? ['1h'] : [])}
  >
    {#each r.early as key, i (key)}
      <div class="flex items-center gap-2">
        <PickSelect
          value={key}
          options={EARLY_OPTS.filter((o) => o.value === key || !r.early.includes(o.value))}
          onchange={(v) => (r.early = r.early.map((k, j) => (j === i ? (v as EarlyKey) : k)))}
          label="Early alert"
          class="h-8 w-48 text-sm"
        />
        <Button size="icon-sm" variant="ghost" title="Remove this alert" aria-label="Remove this alert" onclick={() => (r.early = r.early.filter((k) => k !== key))}>
          <X />
        </Button>
      </div>
    {/each}
    {#if r.early.length < EARLY.length}
      <Button size="sm" variant="outline" class="w-fit" onclick={addEarly}>Add another</Button>
    {/if}
  </SwitchBlock>

  <SwitchBlock
    label="Repeat"
    summary={r.repeat ? repeatText(r.repeat, now) : undefined}
    on={!!r.repeat}
    onswitch={(on) => (r.repeat = on ? blankRepeat() : null)}
  >
    {#if r.repeat}<RepeatOptions repeat={r.repeat} date={r.date} {now} />{/if}
  </SwitchBlock>
</div>
