<script lang="ts">
  // mockup
  // Settings > Reminders and limits > Initiation (Hiro Row 1 - Mind B, phase 1): how often Hiro wakes to decide
  // whether to start a conversation, and the owner's switch, person by person, for whom Hiro may write to first.
  // The values stay in the page; nothing is saved.
  //
  // Built from: the UI kit's Field, PickSelect, SectionLabel, PanelRow and MockupBadge.
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import Field from '$kit/ui/field.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import PanelRow from '$kit/ui/panel-row.svelte';
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
  import { MOCK_PEOPLE } from '$lib/features/hiro-knows/hiro-knows-mock';

  // The renderer hands every custom field the page's controller; a mockup reads nothing from it
  let { ctrl: _ctrl }: { ctrl: PreferencesController } = $props();

  const FREQUENCIES = [
    { value: '30', label: 'Every 30 minutes' },
    { value: '60', label: 'Every hour' },
    { value: '120', label: 'Every 2 hours' },
    { value: '240', label: 'Every 4 hours' }
  ];
  let frequency = $state('60');
  let writesTo = $state<Record<string, boolean>>({ karim: true, nadia: true, yara: false });
</script>

<div class="grid gap-4 font-sans">
  <div class="flex items-end gap-3">
    <Field label="Wake frequency" help="How often Hiro wakes for each person to decide whether to start a conversation." class="w-56">
      <PickSelect label="Wake frequency" value={frequency} options={FREQUENCIES} onchange={(v) => (frequency = v)} />
    </Field>
    <MockupBadge class="mb-2" />
  </div>
  <div class="grid max-w-md gap-1">
    <SectionLabel level={4}>Hiro may write first to</SectionLabel>
    {#each MOCK_PEOPLE as p (p.id)}
      <PanelRow label={p.name} checked={writesTo[p.id]} onchange={(v) => (writesTo[p.id] = v)} />
    {/each}
  </div>
</div>
