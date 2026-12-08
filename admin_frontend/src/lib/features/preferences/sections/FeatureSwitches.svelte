<script lang="ts">
  /**
   * Settings → General → Features: one switch for each feature the owner switches on or off as a whole (the ledger's
   * `owner_switch`). A switch writes `features.off` (the ids switched off) in the page's draft, saved with the page's
   * Save; a feature switched off hides its pages, Hiro gets none of its tools and its background work stops.
   */
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import { usePrefField } from '$lib/features/preferences/shared/preferences-field.svelte';
  import { switchableFeatures } from '$lib/shell/features';
  import CheckboxField from '$kit/ui/checkbox-field.svelte';
  // mockup: the `initiation` feature's switch (Hiro Row 1 - Mind B, phase 1); the ledger has no such feature yet
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
  import { initiationMock } from '$lib/shell/initiation-mock.svelte';

  let { ctrl }: { ctrl: PreferencesController } = $props();

  const off = usePrefField<string[]>(() => ctrl, () => 'features.off');
  const isOn = (id: string) => !(off.value ?? []).includes(id);
  const setOn = (id: string, on: boolean) => {
    const rest = (off.value ?? []).filter((f) => f !== id);
    off.value = on ? rest : [...rest, id];
  };
</script>

<div class="grid content-start gap-2 font-sans">
  {#each switchableFeatures() as feature (feature.id)}
    <CheckboxField
      label={feature.label}
      anchor="features.off.{feature.id}"
      help={feature.note}
      bind:checked={() => isOn(feature.id), (v) => setOn(feature.id, v)}
    />
  {/each}
  <!-- mockup -->
  <div class="flex items-center gap-2">
    <CheckboxField
      label="Initiation"
      help="Initiation: Hiro starts a conversation by itself, the wakes that decide it, and their view on the Conversation journeys page."
      class="flex-1"
      bind:checked={initiationMock.on}
    />
    <MockupBadge />
  </div>
</div>
