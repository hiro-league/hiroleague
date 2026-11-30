<script lang="ts">
  // After a core upgrade: a needed item the new version brought, marked New, drawn from its fields as every item is;
  // Check and save fills it as every core item is filled, then the next, or the dashboard.
  import { ArrowRight } from '@lucide/svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import Feedback from '$kit/ui/feedback.svelte';
  import type { SetupItem } from '$lib/api/setup';
  import SetupFieldInput from '$lib/features/setup/SetupFieldInput.svelte';
  import type { WelcomeWizard } from '../state/welcome-wizard.svelte';

  let { wizard, item }: { wizard: WelcomeWizard; item: SetupItem } = $props();
</script>

<form
  class="grid grid-cols-[minmax(0,1fr)] gap-4"
  onsubmit={(e) => {
    e.preventDefault();
    if (!wizard.filling.busy) void wizard.saveNewItem();
  }}
>
  <div class="flex items-center gap-2">
    <h2 class="font-sans text-sm font-semibold">{item.title}</h2>
    <Badge class="bg-primary/15 text-primary hover:bg-primary/15">New</Badge>
  </div>
  {#each item.fields as field (field.key)}
    <SetupFieldInput {field} values={wizard.values} onchange={(v) => wizard.set(field.key, v)} error={wizard.errorOf(field.key)} disabled={wizard.filling.busy} />
  {/each}
  <Feedback action={wizard.filling} />
  <Button type="submit" disabled={wizard.filling.busy}>
    {#if wizard.filling.busy}Checking…{:else}Check and save <ArrowRight size={15} />{/if}
  </Button>
</form>
