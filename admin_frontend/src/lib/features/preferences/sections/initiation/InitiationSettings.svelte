<script lang="ts">
  // Settings > Reminders and limits > Initiation (Hiro Row 1 - Mind B): how often Hiro wakes for each person to
  // decide whether to start a conversation (`initiation.wake_every_min`, saved with the page's Save); the card dims
  // it while the owner has the feature switched off. Under it, the owner's toggle, person by person, for whom Hiro
  // can initiate conversation to: each person's own setting, saved when it is toggled (`WritesFirst`).
  //
  // Built from: the UI kit's Field, Segmented and Feedback; shadcn-svelte's Toggle Group and Input.
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import { usePrefField } from '$lib/features/preferences/shared/preferences-field.svelte';
  import * as ToggleGroup from '$kit/components/ui/toggle-group/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import Field from '$kit/ui/field.svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import Feedback from '$kit/ui/feedback.svelte';
  import { WritesFirst } from './writes-first.svelte';

  let { ctrl }: { ctrl: PreferencesController } = $props();

  const every = usePrefField<number>(() => ctrl, () => 'initiation.wake_every_min');

  const CUSTOM = 'custom';
  const FREQUENCIES = [
    { value: '30', label: '30 minutes' },
    { value: '55', label: '55 minutes' },
    { value: '60', label: '1 hour' },
    { value: '120', label: '2 hours' },
    { value: '240', label: '4 hours' },
    { value: CUSTOM, label: 'Custom' }
  ];
  const minutes = $derived(every.value ?? 60);
  /** Custom stays picked while its value is typed, even when it equals one of the set ones. */
  let custom = $state(false);
  const picked = $derived(custom || !FREQUENCIES.some((f) => f.value === String(minutes)) ? CUSTOM : String(minutes));
  const pick = (v: string) => {
    custom = v === CUSTOM;
    if (!custom) every.value = Number(v);
  };
  /** The custom frequency, held to what the core takes: 5 minutes to 48 hours. */
  const setCustom = (hours: number, mins: number) => {
    every.value = Math.min(Math.max(Math.round(hours) * 60 + Math.round(mins), 5), 2880);
  };
  const uid = $props.id();

  // Whom Hiro may write to first, person by person
  const writesFirst = new WritesFirst();
  const ITEM = 'h-8 px-3 text-sm data-[state=on]:border-primary data-[state=on]:bg-primary/15 data-[state=on]:text-foreground';
</script>

<div class="grid gap-4 font-sans">
  <div>
    <Field label="Wake frequency" help={every.hint}>
      <div class="flex flex-wrap items-center gap-3" data-pref-anchor="initiation.wake_every_min">
        <Segmented label="Wake frequency" size="sm" class="max-md:flex-wrap" options={FREQUENCIES} value={picked} onchange={pick} />
        {#if picked === CUSTOM}
          <div class="flex items-center gap-1.5 text-sm">
            <span>Every</span>
            <Input
              id="{uid}-hours"
              class="h-8 w-16 tabular-nums"
              type="number"
              min={0}
              max={48}
              step={1}
              value={Math.floor(minutes / 60)}
              onchange={(e) => setCustom(Number(e.currentTarget.value), minutes % 60)}
            />
            <label for="{uid}-hours" class="text-muted-foreground">hours</label>
            <Input
              id="{uid}-minutes"
              class="h-8 w-16 tabular-nums"
              type="number"
              min={0}
              max={59}
              step={5}
              value={minutes % 60}
              onchange={(e) => setCustom(Math.floor(minutes / 60), Number(e.currentTarget.value))}
            />
            <label for="{uid}-minutes" class="text-muted-foreground">minutes</label>
          </div>
        {/if}
      </div>
    </Field>
  </div>
  {#if writesFirst.people.length || writesFirst.error}
    <Field label="Hiro can initiate conversation to">
      <ToggleGroup.Root
        type="multiple"
        variant="outline"
        spacing={1.5}
        aria-label="Hiro can initiate conversation to"
        bind:value={() => writesFirst.on, writesFirst.pick}
        class="flex-wrap"
      >
        {#each writesFirst.people as p (p.person_id)}
          <ToggleGroup.Item value={p.person_id} class={ITEM} disabled={writesFirst.saving.busy(p.person_id)}>
            {p.name}
          </ToggleGroup.Item>
        {/each}
      </ToggleGroup.Root>
      <Feedback error={writesFirst.error} />
    </Field>
  {/if}
</div>
