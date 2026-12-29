<script lang="ts">
  /**
   * The switch at the top of a feature's card (Settings → Features), for a feature the owner switches on or off as a
   * whole (the ledger's `owner_switch`). It writes `features.off` (the ids switched off) in the page's draft, saved with
   * the page's Save; a feature switched off hides its pages, Hiro gets none of its tools and its background work stops.
   */
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import { usePrefField } from '$lib/features/preferences/shared/preferences-field.svelte';
  import { switchableFeatures } from '$lib/shell/features';
  import CheckboxField from '$kit/ui/checkbox-field.svelte';

  let { ctrl, feature: id }: { ctrl: PreferencesController; feature: string } = $props();

  const off = usePrefField<string[]>(() => ctrl, () => 'features.off');
  const feature = $derived(switchableFeatures().find((f) => f.id === id));
  const setOn = (on: boolean) => {
    const rest = (off.value ?? []).filter((f) => f !== id);
    off.value = on ? rest : [...rest, id];
  };
</script>

{#if feature}
  <CheckboxField
    label="Enable {feature.label.toLowerCase()}"
    anchor="features.off.{id}"
    help={feature.note}
    bind:checked={() => !(off.value ?? []).includes(id), setOn}
  />
{/if}
