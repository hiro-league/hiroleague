<script lang="ts">
  // Every profile's daily limit (Ground B, phase 5), one field for every profile editor: required, and questioned
  // above $20 a day (daily-limit.ts).
  import { Input } from '$kit/components/ui/input/index.js';
  import Field from '$kit/ui/field.svelte';
  import { dailyLimitProblem, dailyLimitWarning } from './daily-limit';

  interface Props {
    id: string;
    value: number | null | undefined; // USD a day; empty while the person is typing
    hint: string; // what happens past it, for this kind of profile
    note?: string | null; // a plan profile's limit at API prices: shown under the warning too, which hides the hint
  }
  let { id, value = $bindable(), hint, note = null }: Props = $props();

  const problem = $derived(dailyLimitProblem(value));
  const warning = $derived(dailyLimitWarning(value));
</script>

<div class="flex flex-col gap-1">
  <Field label="Daily limit (USD)" for={id} error={problem ?? warning ?? undefined} {hint}>
    <Input {id} type="number" min="0.25" step="0.25" required bind:value />
  </Field>
  {#if note}<p class="text-muted-foreground text-xs">{note}</p>{/if}
</div>
