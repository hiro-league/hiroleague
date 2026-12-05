<script lang="ts">
  // mockup (Hiro Row 1 - Mind A): the Settings page's "Reminders and limits" tab, laid out like the page's other tabs
  // (a card per group, fields in two columns, a label over each control, a tick box tile for an on / off). The limits
  // are the ones Michel asked for: don't start conversations, quiet hours, the gap, the most messages in a day (and the
  // most left unanswered), and the most spent in a day, with his defaults. The parts of the day are in the reminder
  // settings agreed with him. Advanced (the page's "show advanced" toggle): the two the design records as his
  // decisions, wording turned off, and how many open reminders are compared. One set for the house. Mock values kept
  // here only: nothing is read or saved.
  //
  // Built from: the admin's PrefSectionCard (the Settings page's cards) and TimeInput; the UI kit's Field,
  // CheckboxField and MockupBadge; shadcn-svelte's Input.
  import { Input } from '$kit/components/ui/input/index.js';
  import Field from '$kit/ui/field.svelte';
  import CheckboxField from '$kit/ui/checkbox-field.svelte';
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
  import PrefSectionCard from '$lib/features/preferences/widgets/PrefSectionCard.svelte';
  import TimeInput from '$lib/components/page/TimeInput.svelte';

  let { showAdvanced }: { showAdvanced: boolean } = $props();

  const s = $state({
    dontStart: false,
    quietFrom: '23:00',
    quietTo: '07:00',
    gapHours: 4,
    perDay: 8,
    unansweredPerDay: 3,
    spendPerDay: 0.2,
    morning: '06:00',
    afternoon: '12:00',
    evening: '17:00',
    night: '21:00',
    wordDue: true,
    compareMost: 20
  });
  const uid = $props.id();
  const PARTS = [
    { key: 'morning', label: 'Morning starts' },
    { key: 'afternoon', label: 'Afternoon starts' },
    { key: 'evening', label: 'Evening starts' },
    { key: 'night', label: 'Night starts' }
  ] as const;
</script>

<div class="grid gap-4">
  <div><MockupBadge /></div>

  <PrefSectionCard title="Limits on messages Hiro starts" description="What the permission gate holds a reminder check-in to. Your messages and due reminders always pass.">
    <div class="grid gap-4">
      <CheckboxField
        label="Don't start conversations"
        help="Hiro starts nothing: reminder check-ins are not sent. Due reminders still arrive at their time."
        checked={s.dontStart}
        onchange={() => (s.dontStart = !s.dontStart)}
      />
      <div class="grid gap-x-6 gap-y-4 md:grid-cols-2">
        <Field label="Quiet hours" help="A check-in that comes in quiet hours waits until they end. Due reminders still arrive.">
          <TimeInput value={s.quietFrom} onchange={(v) => (s.quietFrom = v)} end={s.quietTo} onendchange={(v) => (s.quietTo = v)} label="Quiet hours" />
        </Field>
        <Field label="Gap between messages Hiro starts, in hours" for="{uid}-gap" help="The least time between two messages Hiro starts. One that comes sooner waits.">
          <Input id="{uid}-gap" type="number" min="0" bind:value={s.gapHours} />
        </Field>
        <Field label="Most messages Hiro starts in a day" for="{uid}-day" help="Counting the ones you answered. Once reached, check-ins wait for the next day.">
          <Input id="{uid}-day" type="number" min="0" bind:value={s.perDay} />
        </Field>
        <Field
          label="Most left unanswered in a day"
          for="{uid}-unanswered"
          help="Messages Hiro started that got no answer from you. Once this many are unanswered, check-ins wait for the next day."
        >
          <Input id="{uid}-unanswered" type="number" min="0" bind:value={s.unansweredPerDay} />
        </Field>
        <Field
          label="Most spent on them in a day, in dollars"
          for="{uid}-spend"
          help="The AI cost of wording the messages Hiro starts. Once reached, check-ins wait for the next day."
        >
          <Input id="{uid}-spend" type="number" min="0" step="0.01" bind:value={s.spendPerDay} />
        </Field>
      </div>
    </div>
  </PrefSectionCard>

  <PrefSectionCard title="Parts of the day" description={'What "in the morning" and the other parts of the day mean for a reminder: each starts at its time and ends when the next starts.'}>
    <div class="grid gap-x-6 gap-y-4 md:grid-cols-2 xl:grid-cols-4">
      {#each PARTS as part (part.key)}
        <Field label={part.label}>
          <TimeInput value={s[part.key]} onchange={(v) => (s[part.key] = v)} label={part.label} />
        </Field>
      {/each}
    </div>
  </PrefSectionCard>

  {#if showAdvanced}
    <PrefSectionCard title="Reminders" description="How the reminder system words a due reminder and spots a reminder you already have.">
      <div class="grid gap-4">
        <CheckboxField
          label="Due reminders in the character's words"
          help="On: the character words each due reminder, one AI call each. Off: it is sent in plain words. A reminder with &quot;Hiro follows up&quot; off is always plain."
          checked={s.wordDue}
          onchange={() => (s.wordDue = !s.wordDue)}
        />
        <div class="grid gap-x-6 gap-y-4 md:grid-cols-2">
          <Field
            label="Open reminders compared"
            for="{uid}-most"
            help="When Hiro keeps a reminder, the reminder agent compares it with this many of your open reminders, the nearest to its date before or after, to find one you already have."
          >
            <Input id="{uid}-most" type="number" min="1" bind:value={s.compareMost} />
          </Field>
        </div>
      </div>
    </PrefSectionCard>
  {/if}
</div>
