<script lang="ts">
  // mockup (Hiro Row 1 - Mind A): a time of day, or a span from one time to another, in one box you type into, like a
  // text field: "11:00 PM". Click the hour and type it, then the minutes, then "a" or "p"; the arrow keys step a part up
  // or down, and Tab moves on. A span ("11:00 PM – 7:00 AM", quiet hours) is one box with both times. Instead of the
  // kit's TimeField and its three dropdowns. A candidate for the kit if Michel keeps it.
  //
  // Built from: bits-ui's Time Field and Time Range Field (the library shadcn-svelte is built on, already in the admin),
  // styled as shadcn-svelte's Input.
  import { TimeField, TimeRangeField } from 'bits-ui';
  import { Time } from '@internationalized/date';
  import { cn } from '$lib/utils';

  interface Props {
    /** "HH:MM", or '' while none is set. */
    value: string;
    onchange: (v: string) => void;
    /** For a span: its end, "HH:MM", and what a change of it does. */
    end?: string;
    onendchange?: (v: string) => void;
    label: string;
    class?: string;
  }
  let { value, onchange, end, onendchange, label, class: cls }: Props = $props();

  const pad = (n: number) => String(n).padStart(2, '0');
  const toTime = (hm: string | undefined) => {
    if (!hm || !/^\d{1,2}:\d{2}$/.test(hm)) return undefined;
    const [h, m] = hm.split(':').map(Number);
    return new Time(h, m);
  };
  const fromTime = (t: Time) => `${pad(t.hour)}:${pad(t.minute)}`;

  // The field keeps its own value while it is typed into (a value handed back on every key would reset the part being
  // typed); each change is passed on. The props are read once, on purpose.
  // svelte-ignore state_referenced_locally
  let single = $state(toTime(value));
  // svelte-ignore state_referenced_locally
  let range = $state({ start: toTime(value), end: toTime(end) });

  const BOX =
    'flex h-9 w-fit items-center gap-0.5 rounded-md border border-input bg-transparent px-3 text-sm tabular-nums shadow-xs dark:bg-input/30 focus-within:border-ring focus-within:ring-3 focus-within:ring-ring/50';
  const SEGMENT = 'rounded px-0.5 outline-none focus:bg-primary/20 focus:text-foreground data-[segment=literal]:px-0 data-[placeholder]:text-muted-foreground';
</script>

{#if end === undefined}
  <TimeField.Root bind:value={single} onValueChange={(t) => t && onchange(fromTime(t))} hourCycle={12} granularity="minute">
    <TimeField.Input class={cn(BOX, cls)} aria-label={label}>
      {#snippet children({ segments })}
        {#each segments as { part, value: text }, i (i)}
          <TimeField.Segment {part} class={SEGMENT}>{text}</TimeField.Segment>
        {/each}
      {/snippet}
    </TimeField.Input>
  </TimeField.Root>
{:else}
  <TimeRangeField.Root
    bind:value={range}
    onValueChange={(r) => {
      if (r?.start) onchange(fromTime(r.start));
      if (r?.end) onendchange?.(fromTime(r.end));
    }}
    hourCycle={12}
    granularity="minute"
  >
    <div class={cn(BOX, cls)} role="group" aria-label={label}>
      {#each ['start', 'end'] as const as type (type)}
        <TimeRangeField.Input {type}>
          {#snippet children({ segments })}
            {#each segments as { part, value: text }, i (i)}
              <TimeRangeField.Segment {part} class={SEGMENT}>{text}</TimeRangeField.Segment>
            {/each}
          {/snippet}
        </TimeRangeField.Input>
        {#if type === 'start'}<span class="px-1.5 text-muted-foreground" aria-hidden="true">–</span>{/if}
      {/each}
    </div>
  </TimeRangeField.Root>
{/if}
