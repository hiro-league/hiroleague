<script lang="ts">
  // Settings > Reminders and limits > Initiation (Hiro Row 1 - Mind B): how often Hiro wakes for each person to
  // decide whether to start a conversation (`initiation.wake_every_min`, saved with the page's Save), dimmed while
  // the owner has the feature switched off. Under it, a mockup: the owner's toggle, person by person, for whom Hiro
  // can initiate conversation to; its values stay in the page.
  //
  // Built from: the UI kit's Field, Segmented and MockupBadge; shadcn-svelte's Toggle Group and Input.
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import { usePrefField } from '$lib/features/preferences/shared/preferences-field.svelte';
  import * as ToggleGroup from '$kit/components/ui/toggle-group/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import Field from '$kit/ui/field.svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
  import { MOCK_PEOPLE } from '$lib/features/hiro-knows/hiro-knows-mock';

  let { ctrl }: { ctrl: PreferencesController } = $props();

  const every = usePrefField<number>(() => ctrl, () => 'initiation.wake_every_min');
  const off = $derived((ctrl.draft?.features?.off ?? []).includes('initiation'));

  const CUSTOM = 'custom';
  const FREQUENCIES = [
    { value: '30', label: '30 minutes' },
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

  // mockup: whom Hiro may write to first, person by person
  let initiatesTo = $state<string[]>(['karim', 'nadia']);
  const ITEM = 'h-8 px-3 text-sm data-[state=on]:border-primary data-[state=on]:bg-primary/15 data-[state=on]:text-foreground';
</script>

<div class="grid gap-4 font-sans">
  <div class={off ? 'pointer-events-none opacity-50' : ''} inert={off}>
    <Field label="Wake frequency" help={every.hint}>
      <div class="flex flex-wrap items-center gap-3" data-pref-anchor="initiation.wake_every_min">
        <Segmented label="Wake frequency" size="sm" options={FREQUENCIES} value={picked} onchange={pick} />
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
  <Field label="Hiro can initiate conversation to">
    <div class="flex flex-wrap items-center gap-3">
      <ToggleGroup.Root type="multiple" variant="outline" spacing={1.5} aria-label="Hiro can initiate conversation to" bind:value={initiatesTo} class="flex-wrap">
        {#each MOCK_PEOPLE as p (p.id)}
          <ToggleGroup.Item value={p.id} class={ITEM}>{p.name}</ToggleGroup.Item>
        {/each}
      </ToggleGroup.Root>
      <MockupBadge />
    </div>
  </Field>
</div>
