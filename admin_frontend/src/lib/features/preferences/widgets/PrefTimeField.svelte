<script lang="ts">
  // A time of the house's day ("HH:MM"), or a span from one time to another (quiet hours), as a preference: one box
  // typed into, the 12-hour clock (TimeInput, from the Reminders and limits mockup). The span's two times are two
  // fields; one reset puts both back.
  import Field from '$kit/ui/field.svelte';
  import TimeInput from '$lib/components/page/TimeInput.svelte';
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import { usePrefField } from '$lib/features/preferences/shared/preferences-field.svelte';
  import { type PreferencePath } from '$lib/features/preferences/shared/preferences-schema';

  type Props = {
    ctrl: PreferencesController;
    path: PreferencePath;
    /** A span's end: a second time field, in the same box. */
    endPath?: PreferencePath;
    /** Optional label override; omit to use the field's backend `title`. */
    label?: string;
  };

  let { ctrl, path, endPath, label }: Props = $props();

  const start = usePrefField<string>(() => ctrl, () => path, { label: () => label });
  const end = usePrefField<string>(() => ctrl, () => endPath ?? path);
  // TimeInput keeps its own value while it is typed into: a reset draws it again with the saved default
  let drawn = $state(0);
  const canReset = $derived(start.canReset || (endPath !== undefined && end.canReset));

  function reset() {
    start.reset();
    if (endPath) end.reset();
    drawn += 1;
  }
</script>

{#if start.visible}
  <Field label={start.label} help={start.hint} anchor={path} onreset={canReset ? reset : undefined}>
    {#key drawn}
      {#if endPath}
        <TimeInput
          value={start.value ?? ''}
          onchange={(v) => (start.value = v)}
          end={end.value ?? ''}
          onendchange={(v) => (end.value = v)}
          label={start.label}
        />
      {:else}
        <TimeInput value={start.value ?? ''} onchange={(v) => (start.value = v)} label={start.label} />
      {/if}
    {/key}
  </Field>
{/if}
