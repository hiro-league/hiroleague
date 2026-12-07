<script lang="ts">
  // A plan tool's plan (Ground B, phase 5): what it costs a month and what it gives a month at API prices. Their ratio
  // turns a plan call's API-price estimate into real dollars, so a plan profile's daily limit reads like any other's;
  // the line under it says what this month's asks were worth.
  import { Button } from '$kit/components/ui/button/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import { Draft } from '$kit/state/draft.svelte';
  import Feedback from '$kit/ui/feedback.svelte';
  import Field from '$kit/ui/field.svelte';
  import { savePlanPrice, type PlanToolStatus } from '$lib/api/ai';
  import { planWorthWords } from './ai-profile-rules';

  interface Props {
    tool: PlanToolStatus;
    onsaved: () => Promise<unknown>; // reloads the plan tools, so the line under the form reads the new price
  }
  let { tool, onsaved }: Props = $props();

  type Price = { price: number | null; worth: number | null };
  const uid = $props.id();
  // The form starts from the price saved when the dialog opens (a new form per tool); a save makes it the saved one
  // svelte-ignore state_referenced_locally
  const form = new Draft<Price>(
    { price: tool.price.price_month, worth: tool.price.worth_month },
    {
      guard: false, // the dialog closes without asking, as its other actions do
      save: async (d) => {
        await savePlanPrice(tool.id, d.price ?? 0, d.worth ?? 0);
        await onsaved();
      },
      done: 'Saved.'
    }
  );

  const valid = $derived((form.value.price ?? 0) > 0 && (form.value.worth ?? 0) > 0);
</script>

<div class="grid gap-2 rounded-md border p-3 text-sm">
  <div class="grid gap-3 sm:grid-cols-2">
    <Field label="Price a month (USD)" for="{uid}-price">
      <Input id="{uid}-price" type="number" min="1" step="1" bind:value={form.value.price} />
    </Field>
    <Field label="Worth a month at API prices (USD)" for="{uid}-worth">
      <Input id="{uid}-worth" type="number" min="1" step="100" bind:value={form.value.worth} />
    </Field>
  </div>
  <p class="text-xs text-muted-foreground">
    Its calls count at this price against its profiles' daily limits. {planWorthWords(tool.price)}
  </p>
  <div class="flex items-center gap-2">
    <Button size="sm" variant="outline" disabled={!form.dirty || !valid || form.action.busy} onclick={() => void form.save()}>
      Save
    </Button>
    <Feedback action={form.action} />
  </div>
</div>
