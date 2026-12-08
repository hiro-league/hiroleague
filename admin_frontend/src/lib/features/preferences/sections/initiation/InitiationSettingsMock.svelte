<script lang="ts">
  // mockup
  // Settings > Reminders and limits > Initiation (Hiro Row 1 - Mind B, phase 1): how often Hiro wakes to decide
  // whether to start a conversation, and the owner's toggle, person by person, for whom Hiro can initiate conversation to.
  // The values stay in the page; nothing is saved.
  //
  // Built from: the UI kit's Field, Segmented and MockupBadge; shadcn-svelte's Toggle Group and Input.
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import * as ToggleGroup from '$kit/components/ui/toggle-group/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import Field from '$kit/ui/field.svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
  import { MOCK_PEOPLE } from '$lib/features/hiro-knows/hiro-knows-mock';

  // The renderer hands every custom field the page's controller; a mockup reads nothing from it
  let { ctrl: _ctrl }: { ctrl: PreferencesController } = $props();

  const FREQUENCIES = [
    { value: '00:30', label: '30 minutes' },
    { value: '01:00', label: '1 hour' },
    { value: '02:00', label: '2 hours' },
    { value: '04:00', label: '4 hours' },
    { value: 'custom', label: 'Custom' }
  ];
  let frequency = $state('01:00');
  let customHours = $state(1);
  let customMinutes = $state(30);
  const uid = $props.id();
  let initiatesTo = $state<string[]>(['karim', 'nadia']);
  const ITEM = 'h-8 px-3 text-sm data-[state=on]:border-primary data-[state=on]:bg-primary/15 data-[state=on]:text-foreground';
</script>

<div class="grid gap-4 font-sans">
  <Field label="Wake frequency" help="How often Hiro wakes for each person to decide whether to start a conversation.">
    <div class="flex flex-wrap items-center gap-3">
      <Segmented label="Wake frequency" size="sm" options={FREQUENCIES} value={frequency} onchange={(v) => (frequency = v)} />
      {#if frequency === 'custom'}
        <div class="flex items-center gap-1.5 text-sm">
          <span>Every</span>
          <Input id="{uid}-hours" class="h-8 w-16 tabular-nums" type="number" min={0} max={48} step={1} bind:value={customHours} />
          <label for="{uid}-hours" class="text-muted-foreground">hours</label>
          <Input id="{uid}-minutes" class="h-8 w-16 tabular-nums" type="number" min={0} max={59} step={5} bind:value={customMinutes} />
          <label for="{uid}-minutes" class="text-muted-foreground">minutes</label>
        </div>
      {/if}
      <MockupBadge />
    </div>
  </Field>
  <Field label="Hiro can initiate conversation to">
    <ToggleGroup.Root type="multiple" variant="outline" spacing={1.5} aria-label="Hiro can initiate conversation to" bind:value={initiatesTo} class="flex-wrap">
      {#each MOCK_PEOPLE as p (p.id)}
        <ToggleGroup.Item value={p.id} class={ITEM}>{p.name}</ToggleGroup.Item>
      {/each}
    </ToggleGroup.Root>
  </Field>
</div>
