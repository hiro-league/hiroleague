<script lang="ts">
  // One field of a setup item, drawn by its kind: words, a secret typed hidden, a pick from a list with the
  // recommended one marked (a dropdown even for a few: a list of providers grows). The core's items and every app's are drawn with it, so they
  // read the same wherever they are filled (the welcome wizard now; an app's setup sheet next).
  import { Eye, EyeOff } from '@lucide/svelte';
  import type { FullAutoFill } from 'svelte/elements';
  import * as InputGroup from '$kit/components/ui/input-group/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import Field from '$kit/ui/field.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import type { SetupField, SetupValues } from '$lib/api/setup';
  import { optionsFor, pickOptions, valueOf } from './fields';

  interface Props {
    field: SetupField;
    /** The item's values so far: they say which options apply. */
    values: SetupValues;
    onchange: (value: string) => void;
    /** What is wrong with the value, in the words of whoever checked it. */
    error?: string;
    help?: string;
    autocomplete?: FullAutoFill;
    disabled?: boolean;
  }
  let { field, values, onchange, error, help, autocomplete = 'off', disabled = false }: Props = $props();

  const uid = $props.id();
  const typed = $derived(values[field.key] ?? '');
  let shown = $state(false); // a secret, read back by the person who typed it
  const picked = $derived(valueOf(field, values));
  const pickedLabel = $derived(optionsFor(field, values).find((o) => o.value === picked)?.label);
</script>

<Field label={field.label} for={uid} {error} {help} hint={field.hint || undefined}>
  {#if field.kind === 'secret'}
    <InputGroup.Root>
      <InputGroup.Input
        id={uid}
        type={shown ? 'text' : 'password'}
        value={typed}
        oninput={(e) => onchange(e.currentTarget.value)}
        {autocomplete}
        spellcheck={false}
      placeholder={field.placeholder || undefined}
        aria-invalid={error ? true : undefined}
        {disabled}
      />
      <InputGroup.Addon align="inline-end">
        <InputGroup.Button size="icon-xs" aria-label={shown ? 'Hide it' : 'Show it'} title={shown ? 'Hide it' : 'Show it'} onclick={() => (shown = !shown)}>
          {#if shown}<EyeOff />{:else}<Eye />{/if}
        </InputGroup.Button>
      </InputGroup.Addon>
    </InputGroup.Root>
  {:else if field.kind === 'choice' || field.kind === 'ai'}
    <!-- The list says which one is recommended; the closed box says only what is picked, so a long name fits -->
    <PickSelect id={uid} value={picked} text={pickedLabel} options={pickOptions(field, values)} {onchange} label={field.label} placeholder={field.placeholder || 'Pick one'} class="h-9 w-full text-sm" {disabled} />
  {:else}
    <Input
      id={uid}
      value={typed}
      oninput={(e) => onchange(e.currentTarget.value)}
      {autocomplete}
      spellcheck={false}
      placeholder={field.placeholder || undefined}
      aria-invalid={error ? true : undefined}
      {disabled}
    />
  {/if}
</Field>
