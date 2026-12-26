<script lang="ts">
  import type { Snippet } from 'svelte';
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import { usePrefField } from '$lib/features/preferences/shared/preferences-field.svelte';
  import { type PreferencePath } from '$lib/features/preferences/shared/preferences-schema';
  import CheckboxField from '$kit/ui/checkbox-field.svelte';

  type Props = {
    ctrl: PreferencesController;
    path: PreferencePath;
    /** Optional label override; omit to use the field's backend `title` (single source of truth). */
    label?: string;
    /** The setting is kept as its opposite: the box is checked while it is off. */
    inverted?: boolean;
    disabled?: boolean;
    class?: string;
    /** Optional override of the schema description (rare card-local copy). */
    hint?: string;
    /** Custom details body (e.g. toggles with inline code). */
    details?: Snippet;
  };

  let {
    ctrl,
    path,
    label,
    inverted = false,
    disabled = false,
    class: className = '',
    hint: hintOverride,
    details
  }: Props = $props();

  // Checked state owned by `path`; the rune's setter marks dirty on toggle. See
  // preferences-field.svelte.ts.
  const field = usePrefField<boolean>(() => ctrl, () => path, {
    label: () => label,
    hint: () => hintOverride
  });
</script>

{#if field.visible}
  <CheckboxField
    label={field.label}
    anchor={path}
    help={field.hint}
    {details}
    bind:checked={() => (inverted ? !field.value : field.value), (on) => (field.value = inverted ? !on : on)}
    {disabled}
    class={className}
    onreset={field.canReset ? field.reset : undefined}
  />
{/if}
